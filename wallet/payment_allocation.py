"""
Payment allocation shared by every vertical.

A sale is recorded ONCE (stock, revenue, COGS by the vertical's own service);
this module records HOW it was paid:

    validate(total, {"cash": 200000, "bank": 150000, "airtel_money": 100000,
                     "credit": 150000}, customer_name="...")
    record(business, reference, allocation, created_by)   # SalePayment rows +
                                                           # Cash & Bank entries
    reverse(business, reference)                           # undo both

Rules:
- every amount is a non-negative Decimal with at most 2 decimal places;
- the allocations must add up exactly to the sale total;
- a credit portion requires a customer name;
- only received methods (cash, bank, Airtel Money, TNM Mpamba) create Cash &
  Bank entries; credit is a receivable and never counts as cash.
- cash tendered above the cash portion is change, not revenue (see
  `change_due`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

CENT = Decimal("0.01")
RECEIVED_METHODS = ("cash", "bank", "airtel_money", "mpamba")
ALL_METHODS = RECEIVED_METHODS + ("credit",)
ALIASES = {
    "mobile_money": "airtel_money", "airtel": "airtel_money", "tnm": "mpamba", "tnm_mpamba": "mpamba",
    "bank_transfer": "bank", "transfer": "bank",
}
LABELS = {"cash": "Cash", "bank": "Bank transfer", "airtel_money": "Airtel Money", "mpamba": "TNM Mpamba",
          "credit": "Credit"}


def _money(value, method: str) -> Decimal:
    if value in (None, ""):
        return Decimal("0.00")
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{LABELS.get(method, method)}: enter a valid amount.")
    if d.is_nan() or d.is_infinite():
        raise ValidationError(f"{LABELS.get(method, method)}: enter a valid amount.")
    if d < 0:
        raise ValidationError(f"{LABELS.get(method, method)}: amount cannot be negative.")
    if d != d.quantize(CENT):
        raise ValidationError(f"{LABELS.get(method, method)}: use at most 2 decimal places.")
    return d.quantize(CENT)


@dataclass
class Allocation:
    total: Decimal
    parts: Dict[str, Decimal] = field(default_factory=dict)
    customer_name: str = ""
    customer_phone: str = ""

    @property
    def received(self) -> Decimal:
        return sum((self.parts.get(m, Decimal("0")) for m in RECEIVED_METHODS), Decimal("0.00"))

    @property
    def credit(self) -> Decimal:
        return self.parts.get("credit", Decimal("0.00"))

    @property
    def primary_method(self) -> str:
        """Largest received method (or credit if nothing received)."""
        received = {m: a for m, a in self.parts.items() if m in RECEIVED_METHODS and a > 0}
        if not received:
            return "credit"
        return max(received, key=lambda m: received[m])

    def breakdown(self):
        return [(LABELS[m], self.parts[m]) for m in ALL_METHODS if self.parts.get(m, 0) > 0]


def validate(total, amounts: Dict[str, object], *, customer_name: str = "", customer_phone: str = "") -> Allocation:
    total = Decimal(str(total)).quantize(CENT, rounding=ROUND_HALF_UP)
    if total <= 0:
        raise ValidationError("Sale total must be greater than zero.")
    parts: Dict[str, Decimal] = {}
    for raw_method, raw_amount in (amounts or {}).items():
        method = ALIASES.get(str(raw_method).strip().lower(), str(raw_method).strip().lower())
        if method not in ALL_METHODS:
            raise ValidationError(f"Unknown payment method '{raw_method}'.")
        amount = _money(raw_amount, method)
        if amount > 0:
            parts[method] = parts.get(method, Decimal("0.00")) + amount
    if not parts:
        raise ValidationError("Enter how the sale was paid.")
    allocated = sum(parts.values(), Decimal("0.00"))
    if allocated != total:
        diff = total - allocated
        if diff > 0:
            raise ValidationError(f"Payments are MK {diff:,.2f} short of the sale total (MK {total:,.2f}).")
        raise ValidationError(f"Payments exceed the sale total by MK {-diff:,.2f}.")
    customer_name = (customer_name or "").strip()
    if parts.get("credit", 0) > 0 and not customer_name:
        raise ValidationError("A customer name is required for the credit portion.")
    return Allocation(total=total, parts=parts, customer_name=customer_name,
                      customer_phone=(customer_phone or "").strip())


def single(total, method: str = "cash", **customer) -> Allocation:
    """Allocation for a sale paid entirely with one method."""
    return validate(total, {method or "cash": total}, **customer)


def change_due(cash_portion, tendered) -> Decimal:
    """Change to hand back when the customer gives more cash than the cash portion."""
    cash_portion = _money(cash_portion, "cash")
    tendered = _money(tendered, "cash")
    if tendered < cash_portion:
        raise ValidationError(f"Cash tendered is MK {cash_portion - tendered:,.2f} short.")
    return tendered - cash_portion


@transaction.atomic
def record(business, reference: str, allocation: Allocation, *, created_by=None, category: str = "Sale payment",
           tx_date=None):
    """Store the allocation and post received amounts to Cash & Bank (idempotent per reference)."""
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction, SalePayment

    if SalePayment.objects.filter(business=business, reference=reference, is_reversed=False).exists():
        return list(SalePayment.objects.filter(business=business, reference=reference, is_reversed=False))
    rows = []
    for method, amount in allocation.parts.items():
        rows.append(SalePayment.objects.create(
            business=business, reference=reference, method=method, amount=amount,
            customer_name=allocation.customer_name if method == "credit" else "", created_by=created_by,
        ))
        if method in RECEIVED_METHODS:
            record_cash_bank_transaction(
                business=business, amount=amount, direction=CashBankTransaction.Direction.CASH_IN,
                category=category, payment_method=method, tx_date=tx_date,
                description=f"{LABELS[method]} for {reference}",
                related_sale_reference=f"{reference}:{method}"[:80], created_by=created_by,
            )
    return rows


@transaction.atomic
def reverse(business, reference: str, *, created_by=None, reason: str = "") -> Dict[str, Decimal]:
    """Undo an allocation: cash-out entries for money received, rows marked reversed."""
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction, SalePayment

    out: Dict[str, Decimal] = {}
    rows = SalePayment.objects.select_for_update().filter(business=business, reference=reference, is_reversed=False)
    for row in rows:
        if row.method in RECEIVED_METHODS:
            record_cash_bank_transaction(
                business=business, amount=row.amount, direction=CashBankTransaction.Direction.CASH_OUT,
                category="Sale reversal refund", payment_method=row.method,
                description=f"Refund ({LABELS[row.method]}) for {reference}. {reason}".strip()[:255],
                related_sale_reference=f"{reference}:{row.method}:reversal"[:80], created_by=created_by,
            )
        out[row.method] = row.amount
    rows.update(is_reversed=True, reversed_at=timezone.now())
    return out


def breakdown_for(business, reference: str):
    from wallet.models import SalePayment

    return [(LABELS.get(p.method, p.method), p.amount)
            for p in SalePayment.objects.filter(business=business, reference=reference, is_reversed=False)]
