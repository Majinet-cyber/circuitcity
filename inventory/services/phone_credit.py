"""
Phones dealer credit: give phones to a dealer now, collect the money later.

- give_on_credit(): every phone becomes a normal Sale (stock leaves, IMEI history,
  profit) paid by "credit". Nothing reaches Cash & Bank yet.
- record_payment(): money the dealer brings in is posted to Cash & Bank.
- reverse_payment(): undo a payment entered by mistake (cash-out entry).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Dict, Iterable, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from notifications.sale_receipts import sale_basket

from inventory.models import InventoryItem
from inventory.models_phone_credit import PhoneCredit, PhoneCreditLine, PhoneCreditPayment

PAY_METHODS = dict(PhoneCreditPayment.METHODS)


def _money(raw, label="Amount") -> Decimal:
    try:
        value = Decimal(str(raw).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"{label}: enter a number.")
    if value <= 0:
        raise ValidationError(f"{label} must be more than zero.")
    return value.quantize(Decimal("0.01"))


def _sale_location(user, business, item):
    try:
        from tenants.models import Membership

        m = Membership.objects.filter(user=user, business=business, status="ACTIVE").select_related("location").first()
        if m and m.location_id:
            return m.location
    except Exception:
        pass
    return item.current_location


def in_stock_phones(business, query: str = "", limit: int = 60):
    qs = InventoryItem.objects.filter(
        business=business, is_active=True, status="IN_STOCK", sold_at__isnull=True
    ).select_related("product")
    q = (query or "").strip()
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        cond = Q(product__brand__icontains=q) | Q(product__model__icontains=q)
        if len(digits) >= 4:
            cond |= Q(imei__contains=digits) | Q(imei2__contains=digits)
        qs = qs.filter(cond)
    return qs.order_by("product__brand", "product__model", "pk")[:limit]


def phone_label(item) -> str:
    p = getattr(item, "product", None)
    parts = [getattr(p, "brand", "") or "", getattr(p, "model", "") or "", getattr(p, "variant", "") or ""]
    name = " ".join(x for x in parts if x).strip()
    return name or "Phone"


@transaction.atomic
@sale_basket()
def give_on_credit(*, business, user, dealer_name: str, dealer_phone: str = "", dealer_shop: str = "",
                   lines: Iterable[Dict], due_date: Optional[date] = None, notes: str = "") -> PhoneCredit:
    from inventory.utils_pricing import validate_phone_selling_price
    from sales.models import Sale

    dealer_name = (dealer_name or "").strip()
    if not dealer_name:
        raise ValidationError("Who is taking the phones? Enter the dealer's name.")
    lines = list(lines or [])
    if not lines:
        raise ValidationError("Add at least one phone.")
    ids = []
    for ln in lines:
        try:
            ids.append(int(ln.get("item_id")))
        except (TypeError, ValueError):
            raise ValidationError("One of the phones is not valid. Remove it and add it again.")
    if len(set(ids)) != len(ids):
        raise ValidationError("The same phone is in the list twice.")

    credit = PhoneCredit.objects.create(
        business=business, dealer_name=dealer_name[:120], dealer_phone=(dealer_phone or "").strip()[:30],
        dealer_shop=(dealer_shop or "").strip()[:120], due_date=due_date, notes=(notes or "").strip(),
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )

    for ln, item_id in zip(lines, ids):
        price = _money(ln.get("price"), "Price")
        ok, msg, _ = validate_phone_selling_price(price, is_blocking=True)
        if not ok:
            raise ValidationError(msg)
        try:
            item = InventoryItem.objects.select_for_update().select_related("product", "current_location").get(
                pk=item_id, business=business
            )
        except InventoryItem.DoesNotExist:
            raise ValidationError("A phone in the list was not found in this shop.")
        label = f"{phone_label(item)} ({item.imei or 'no IMEI'})"
        if not item.is_active or str(item.status).upper() != "IN_STOCK" or item.sold_at is not None:
            raise ValidationError(f"{label} is no longer in stock.")
        location = _sale_location(user, business, item)
        if location is None:
            raise ValidationError(f"{label} has no shop location. Set one first.")

        sale = Sale.objects.create(
            item=item, agent=user if getattr(user, "is_authenticated", False) else None,
            location=location, sold_at=timezone.localdate(), price=price, commission_pct=0,
            payment_method="CASH",  # method of record; the money itself is a receivable below
        )
        item.status = "SOLD"
        item.sold_at = timezone.now()
        item.selling_price = price
        if getattr(user, "is_authenticated", False):
            item.sold_by = user
        item.save(update_fields=["status", "sold_at", "selling_price", "sold_by"])

        # Receivable, not cash: one "credit" payment row per sale.
        try:
            from wallet import payment_allocation as PA

            alloc = PA.validate(price, {"credit": price}, customer_name=dealer_name)
            PA.record(business, f"sale:Sale:{sale.pk}", alloc,
                      created_by=user if getattr(user, "is_authenticated", False) else None,
                      category="Phone sale (dealer credit)")
        except ValidationError:
            raise
        except Exception:
            pass

        PhoneCreditLine.objects.create(credit=credit, sale=sale, item=item, price=price)

    return credit


@transaction.atomic
def record_payment(*, credit: PhoneCredit, user, amount, method: str = "cash", reference: str = "") -> PhoneCreditPayment:
    credit = PhoneCredit.objects.select_for_update().get(pk=credit.pk)
    amount = _money(amount)
    if method not in PAY_METHODS:
        raise ValidationError("Choose how the dealer paid.")
    balance = credit.balance
    if balance <= 0:
        raise ValidationError("This dealer has nothing left to pay on this credit.")
    if amount > balance:
        raise ValidationError(f"That is more than what is owed (MK {balance:,.0f}).")

    pay = PhoneCreditPayment.objects.create(
        credit=credit, amount=amount, method=method, reference=(reference or "").strip()[:100],
        received_by=user if getattr(user, "is_authenticated", False) else None,
    )
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction

    record_cash_bank_transaction(
        business=credit.business, amount=amount, direction=CashBankTransaction.Direction.CASH_IN,
        category="Credit repayment", payment_method=method,
        description=f"Payment from {credit.dealer_name} (phones credit #{credit.pk})",
        related_sale_reference=f"phones:credit_payment:{pay.pk}",
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    return pay


@transaction.atomic
def reverse_payment(*, payment: PhoneCreditPayment, user) -> PhoneCreditPayment:
    pay = PhoneCreditPayment.objects.select_for_update().select_related("credit").get(pk=payment.pk)
    if pay.is_reversed:
        raise ValidationError("This payment was already undone.")
    pay.is_reversed = True
    pay.reversed_at = timezone.now()
    pay.save(update_fields=["is_reversed", "reversed_at"])
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction

    record_cash_bank_transaction(
        business=pay.credit.business, amount=pay.amount, direction=CashBankTransaction.Direction.CASH_OUT,
        category="Credit repayment reversed", payment_method=pay.method,
        description=f"Undo payment from {pay.credit.dealer_name} (phones credit #{pay.credit_id})",
        related_sale_reference=f"phones:credit_payment:{pay.pk}:reversal",
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    return pay


def summary(business) -> Dict:
    credits = list(PhoneCredit.objects.filter(business=business).prefetch_related("lines", "payments"))
    open_ = [c for c in credits if c.balance > 0]
    owed = sum((c.balance for c in open_), Decimal("0.00"))
    overdue = [c for c in open_ if c.is_overdue]
    dealers: Dict[str, Dict] = {}
    for c in open_:
        d = dealers.setdefault(c.dealer_name.strip().lower(), {"name": c.dealer_name, "owed": Decimal("0.00"), "count": 0,
                                                              "phone": c.dealer_phone, "overdue": False})
        d["owed"] += c.balance
        d["count"] += 1
        d["overdue"] = d["overdue"] or c.is_overdue
    return {
        "credits": credits,
        "open": open_,
        "owed": owed,
        "overdue_count": len(overdue),
        "overdue_owed": sum((c.balance for c in overdue), Decimal("0.00")),
        "dealers": sorted(dealers.values(), key=lambda d: d["owed"], reverse=True),
    }


def known_dealers(business) -> List[Dict]:
    seen, out = set(), []
    for c in PhoneCredit.objects.filter(business=business).order_by("-created_at")[:200]:
        key = c.dealer_name.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": c.dealer_name, "phone": c.dealer_phone, "shop": c.dealer_shop})
    return out[:30]
