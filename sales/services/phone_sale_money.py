"""Keep a phone sale's money records in step when its price or payment method is corrected.

A correction never deletes or rewrites a cash entry. It posts correcting entries
(money in or out, with a unique ``sale:Sale:<id>:adj<n>`` reference) so the Cash &
Bank book always tells the full story: what was first recorded, what changed and
when. A sale paid through a payment allocation keeps its original allocation row
(marked reversed) next to the corrected one.

Split payments and credit sales are refused: the right share of a price change
between methods (or a customer's balance) cannot be known, so the owner uses
Rollback Sale and sells again instead of a guess being written to the books.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone


class SaleMoneyError(Exception):
    """The sale's money cannot be corrected automatically (message is customer-safe)."""


SPLIT_OR_CREDIT = ("This sale was paid with more than one method or on credit, so its money cannot be "
                   "corrected here. Use Rollback Sale, then sell it again with the right details.")


def sale_reference(sale) -> str:
    return f"sale:Sale:{sale.pk}"


def _sale_cash_entries(business, ref: str):
    from wallet.models import CashBankTransaction

    return CashBankTransaction.objects.filter(business=business).filter(
        Q(related_sale_reference=ref) | Q(related_sale_reference__startswith=f"{ref}:"))


def net_received_by_method(business, sale) -> dict[str, Decimal]:
    """Money in minus money out on the Cash & Bank book for this sale, per method."""
    net: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for tx in _sale_cash_entries(business, sale_reference(sale)):
        sign = 1 if tx.direction == "cash_in" else -1
        net[tx.payment_method] += sign * tx.amount
    return {m: v for m, v in net.items() if v != 0}


def _next_adjust_ref(business, ref: str) -> str:
    n = _sale_cash_entries(business, ref).filter(related_sale_reference__startswith=f"{ref}:adj").count()
    return f"{ref}:adj{n + 1}"


def rebook_phone_sale_money(*, sale, business, user, new_price: Decimal, new_method: str | None = None,
                            reason: str = "Data correction") -> dict[str, Decimal]:
    """Bring the money records of ``sale`` in line with ``new_price`` / ``new_method``.

    Call inside the transaction that changes the sale. Returns the change posted per
    method (positive = money in). Raises SaleMoneyError for split or credit sales.
    """
    from wallet.business_memory import payment_method_for_cash_bank, record_cash_bank_transaction
    from wallet.models import CashBankTransaction, SalePayment

    ref = sale_reference(sale)
    new_price = Decimal(str(new_price))
    rows = list(SalePayment.objects.select_for_update()
                .filter(business=business, reference=ref, is_reversed=False))
    if len(rows) > 1 or any(r.method == "credit" for r in rows):
        raise SaleMoneyError(SPLIT_OR_CREDIT)

    net = net_received_by_method(business, sale)
    if not rows and not net:
        return {}  # nothing was received (unpaid or not yet posted): no money to move
    if len([v for v in net.values() if v > 0]) > 1:
        raise SaleMoneyError(SPLIT_OR_CREDIT)

    current_method = rows[0].method if rows else next(m for m, v in net.items() if v > 0)
    method = payment_method_for_cash_bank(new_method) if new_method else current_method

    if rows:  # keep the allocation in step: original row kept (reversed) beside the corrected one
        row = rows[0]
        if row.amount != new_price or row.method != method:
            SalePayment.objects.filter(pk=row.pk).update(is_reversed=True, reversed_at=timezone.now())
            if new_price > 0:
                SalePayment.objects.create(business=business, reference=ref, method=method, amount=new_price,
                                           created_by=user if getattr(user, "is_authenticated", False) else None)

    target = {method: new_price} if new_price > 0 else {}
    posted: dict[str, Decimal] = {}
    for m in set(net) | set(target):
        diff = target.get(m, Decimal("0")) - net.get(m, Decimal("0"))
        if diff == 0:
            continue
        record_cash_bank_transaction(
            business=business, amount=abs(diff),
            direction=CashBankTransaction.Direction.CASH_IN if diff > 0 else CashBankTransaction.Direction.CASH_OUT,
            category="Sale correction", payment_method=m,
            description=f"Correction of phone sale #{sale.pk}: {reason}"[:255],
            related_sale_reference=_next_adjust_ref(business, ref),
            created_by=user if getattr(user, "is_authenticated", False) else None,
        )
        posted[m] = diff
    return posted
