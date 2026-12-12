"""
General Store (Mixed Retail) stock and sales service.

One store sells anything: a phone (serial / IMEI), a charger (pieces),
water (packs), sugar by weight (kg) and a shirt — in one cart, one receipt,
one payment split.

Quantities
    Countable units (pcs, pair, pack, box, roll, set, service) must be whole.
    Measured units (kg, g, litre, ml, m, other) allow 3 decimals.

Serial-tracked products
    Each unit is a RetailSerialUnit. Stock = serials in stock. Selling
    requires naming the serials; their own purchase cost is the cost of the
    sale (specific identification), so profit is exact per device.

Quantity products
    cost_price is the moving weighted-average cost; every receipt
    re-averages it and each sale stores the cost at that moment
    (cost_price_snapshot), so later price changes never rewrite history.

Payments
    One allocation per receipt through wallet.payment_allocation: received
    money (cash, bank, Airtel Money, TNM Mpamba) reaches Cash & Bank once;
    credit is a balance owed, not cash. Each line carries its proportional
    amount_paid / balance_due so receivables add up to the receipt.
"""
from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, Iterable, List, Optional

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

CENT = Decimal("0.01")
QTY = Decimal("0.001")
WHOLE_UNITS = {"pcs", "pair", "pack", "box", "roll", "set", "service",
               "sheet", "ream", "carton", "dozen", "bag", "bottle", "tin", "container", "drum"}
METHOD_TO_SALE = {"cash": "cash", "bank": "bank", "airtel_money": "airtel_money", "mpamba": "tnm_mpamba",
                  "credit": "credit"}


def _money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def parse_serials(raw) -> List[str]:
    if isinstance(raw, (list, tuple)):
        items = raw
    else:
        items = str(raw or "").replace(",", "\n").replace(";", "\n").splitlines()
    out, seen = [], set()
    for s in items:
        s = str(s).strip()
        if not s:
            continue
        if s.upper() in seen:
            raise ValidationError(f"Serial {s} is listed twice.")
        seen.add(s.upper())
        out.append(s)
    return out


def parse_quantity(value, product) -> Decimal:
    raw = str(value if value is not None else "").replace(",", "").strip()
    try:
        q = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{product.name}: enter a valid quantity.")
    if q.is_nan() or q.is_infinite() or q <= 0:
        raise ValidationError(f"{product.name}: quantity must be greater than zero.")
    if product.unit in WHOLE_UNITS or product.track_serials:
        if q != q.to_integral_value():
            raise ValidationError(f"{product.name} is sold in whole {product.get_unit_display().lower()}.")
        return q.quantize(Decimal("1"))
    q = q.quantize(QTY, rounding=ROUND_HALF_UP)
    if q <= 0:
        raise ValidationError(f"{product.name}: quantity is too small.")
    return q


def _lock(business, product_id):
    from inventory.models_mixed_retail import RetailProduct

    try:
        return RetailProduct.objects.select_for_update().get(pk=product_id, business=business)
    except (RetailProduct.DoesNotExist, ValueError, TypeError):
        raise ValidationError("Product not found.")


def _sync_serial_stock(product) -> None:
    from inventory.models_mixed_retail import RetailSerialUnit

    product.stock_quantity = Decimal(RetailSerialUnit.objects.filter(
        product=product, status=RetailSerialUnit.IN_STOCK).count())


# --------------------------------------------------------------------- stock in
@transaction.atomic
def receive_stock(*, business, product_id, quantity=None, unit_cost=None, serials=None, user=None) -> Dict:
    """Restock. Quantity products re-average cost; serial products add one unit per serial."""
    from inventory.models_mixed_retail import RetailSerialUnit

    product = _lock(business, product_id)
    cost = None
    if unit_cost not in (None, ""):
        try:
            cost = _money(str(unit_cost).replace(",", ""))
        except (InvalidOperation, ValueError):
            raise ValidationError("Enter a valid cost price.")
        if cost < 0:
            raise ValidationError("Cost price cannot be negative.")
    if product.track_serials:
        serial_list = parse_serials(serials)
        if not serial_list:
            raise ValidationError(f"{product.name} tracks serials: enter one serial / IMEI per unit.")
        clash = list(RetailSerialUnit.objects.filter(business=business, serial__in=serial_list)
                     .values_list("serial", flat=True))
        if clash:
            raise ValidationError(f"Already recorded: {', '.join(clash[:5])}.")
        unit_cost = cost if cost is not None else product.cost_price
        try:
            with transaction.atomic():
                RetailSerialUnit.objects.bulk_create([
                    RetailSerialUnit(business=business, product=product, serial=s, cost_price=unit_cost)
                    for s in serial_list])
        except IntegrityError:
            raise ValidationError("One of those serials was just recorded by someone else.")
        qty = Decimal(len(serial_list))
        old_qty = product.stock_quantity
        product.cost_price = _weighted(old_qty, product.cost_price, qty, unit_cost)
        _sync_serial_stock(product)
    else:
        qty = parse_quantity(quantity, product)
        if cost is not None:
            product.cost_price = _weighted(product.stock_quantity, product.cost_price, qty, cost)
        product.stock_quantity += qty
    product.save(update_fields=["stock_quantity", "cost_price", "updated_at"])
    return {"product": product, "added": qty, "stock": product.stock_quantity, "cost_price": product.cost_price}


def _weighted(old_qty, old_cost, add_qty, add_cost) -> Decimal:
    old_qty = max(Decimal("0"), Decimal(old_qty or 0))
    if old_qty <= 0 or not old_cost:
        return _money(add_cost)
    return _money((old_qty * Decimal(old_cost) + Decimal(add_qty) * Decimal(add_cost)) / (old_qty + Decimal(add_qty)))


# ------------------------------------------------------------------------ sell
@transaction.atomic
def sell(*, business, user, lines: List[Dict], payments: Optional[Dict] = None, payment_method: str = "cash",
         customer_name: str = "", customer_phone: str = "", receipt_ref: str = "", notes: str = "",
         credit_due_date=None) -> Dict:
    """
    lines: [{"product_id", "quantity"?, "unit_price"?, "serials"?}] — a serial
    product's quantity is the number of serials given.
    """
    from inventory.models_mixed_retail import RetailSale, RetailSerialUnit
    from wallet import payment_allocation as PA

    receipt_ref = (receipt_ref or "").strip()[:50] or uuid.uuid4().hex[:10].upper()
    existing = RetailSale.objects.filter(business=business, receipt_ref=receipt_ref, is_rolled_back=False)
    if existing.exists():
        return {"ok": True, "duplicate": True, "receipt_ref": receipt_ref,
                "total": sum((s.total_amount for s in existing), Decimal("0.00"))}
    if not lines:
        raise ValidationError("Add at least one product to the sale.")

    method_for_lines = "credit" if payment_method == "credit" else METHOD_TO_SALE.get(payment_method, "cash")
    created = []
    for line in lines:
        product = _lock(business, line.get("product_id"))
        if not product.is_active:
            raise ValidationError(f"{product.name} is inactive.")
        units = []
        if product.track_serials:
            serial_list = parse_serials(line.get("serials"))
            if not serial_list:
                raise ValidationError(f"Choose the serial / IMEI of each {product.name} sold.")
            units = list(RetailSerialUnit.objects.select_for_update().filter(
                business=business, product=product, serial__in=serial_list, status=RetailSerialUnit.IN_STOCK))
            found = {u.serial.upper() for u in units}
            missing = [s for s in serial_list if s.upper() not in found]
            if missing:
                raise ValidationError(f"{product.name}: {', '.join(missing)} not in stock.")
            qty = Decimal(len(units))
            cost = _money(sum((u.cost_price for u in units), Decimal("0")) / qty)
        else:
            qty = parse_quantity(line.get("quantity"), product)
            if qty > product.stock_quantity:
                raise ValidationError(
                    f"Insufficient stock for {product.name}: {product.stock_quantity.normalize():f} "
                    f"{product.get_unit_display().lower()} available.")
            cost = product.cost_price
        price = line.get("unit_price")
        try:
            price = _money(str(price).replace(",", "")) if price not in (None, "") else product.selling_price
        except (InvalidOperation, ValueError):
            raise ValidationError(f"{product.name}: enter a valid price.")
        if price <= 0:
            raise ValidationError(f"{product.name} has no selling price.")

        sale = RetailSale.objects.create(
            business=business, product=product, quantity=qty, unit_price=price, cost_price_snapshot=cost,
            payment_method=method_for_lines, receipt_ref=receipt_ref, customer_name=customer_name,
            customer_phone=customer_phone, notes=notes or "", created_by=user,
            serials=", ".join(u.serial for u in units), credit_due_date=credit_due_date,
        )
        if units:
            now = timezone.now()
            RetailSerialUnit.objects.filter(pk__in=[u.pk for u in units]).update(
                status=RetailSerialUnit.SOLD, sale=sale, sold_at=now)
            _sync_serial_stock(product)
        else:
            product.stock_quantity -= qty
        product.save(update_fields=["stock_quantity", "updated_at"])
        created.append(sale)

    total = sum((s.total_amount for s in created), Decimal("0.00"))
    customer = dict(customer_name=customer_name, customer_phone=customer_phone)
    if payments and str(payments.get("credit", "")).strip().lower() == "rest":
        # "deposit now, rest on credit": credit is whatever the other methods leave
        paid = Decimal("0")
        for m, v in payments.items():
            if m != "credit" and str(v or "").strip():
                try:
                    paid += Decimal(str(v).replace(",", ""))
                except (InvalidOperation, ValueError):
                    raise ValidationError("Enter valid payment amounts.")
        if paid > total:
            raise ValidationError(f"Amount paid (MWK {paid:,.0f}) is more than the sale total (MWK {total:,.0f}).")
        payments = {**payments, "credit": str(total - paid)}
    alloc = PA.validate(total, payments, **customer) if payments else PA.single(
        total, "credit" if payment_method == "credit" else ("mpamba" if payment_method == "tnm_mpamba" else
                                                            payment_method if payment_method in METHOD_TO_SALE else "cash"),
        **customer)

    # Spread what was received across the lines; credit becomes balance_due.
    received_left = alloc.received
    for i, s in enumerate(created):
        paid = received_left if i == len(created) - 1 else min(received_left, _money(s.total_amount * alloc.received / total))
        received_left -= paid
        s.payment_method = METHOD_TO_SALE[alloc.primary_method] if alloc.credit == 0 else "credit"
        s.amount_paid = paid if alloc.credit > 0 else None
        s.balance_due = (s.total_amount - paid) if alloc.credit > 0 else None
        RetailSale.objects.filter(pk=s.pk).update(payment_method=s.payment_method, amount_paid=s.amount_paid,
                                                  balance_due=s.balance_due)
    PA.record(business, f"retail:receipt:{receipt_ref}", alloc, created_by=user, category="Store sale")
    cogs = sum((_money(s.quantity * s.cost_price_snapshot) for s in created), Decimal("0.00"))
    return {"ok": True, "duplicate": False, "receipt_ref": receipt_ref, "total": total, "cogs": cogs,
            "profit": total - cogs, "received": alloc.received, "credit": alloc.credit,
            "lines": len(created)}


@transaction.atomic
def reverse_sale(*, business, receipt_ref: str, user=None, reason: str = "") -> Dict:
    """Reverse a whole receipt: stock (and serials) back, money reversed once."""
    from inventory.models_mixed_retail import RetailSale, RetailSerialUnit
    from wallet import payment_allocation as PA

    sales = list(RetailSale.objects.select_for_update().filter(business=business, receipt_ref=receipt_ref,
                                                               is_rolled_back=False))
    if not sales:
        raise ValidationError("Sale not found or already reversed.")
    now = timezone.now()
    for s in sales:
        product = _lock(business, s.product_id)
        units = RetailSerialUnit.objects.filter(business=business, sale=s, status=RetailSerialUnit.SOLD)
        if product.track_serials and units.exists():
            units.update(status=RetailSerialUnit.IN_STOCK, sold_at=None)
            _sync_serial_stock(product)
        else:
            product.stock_quantity += s.quantity
        product.save(update_fields=["stock_quantity", "updated_at"])
    RetailSale.objects.filter(pk__in=[s.pk for s in sales]).update(
        is_rolled_back=True, rolled_back_at=now, rollback_reason=(reason or "Reversed")[:255])
    PA.reverse(business, f"retail:receipt:{receipt_ref}", created_by=user, reason=reason)
    return {"ok": True, "reversed": len(sales)}


def available_serials(business, product_ids: Iterable[int]) -> Dict[int, List[str]]:
    from inventory.models_mixed_retail import RetailSerialUnit

    out: Dict[int, List[str]] = {}
    for pid, serial in RetailSerialUnit.objects.filter(
            business=business, product_id__in=list(product_ids), status=RetailSerialUnit.IN_STOCK
    ).values_list("product_id", "serial"):
        out.setdefault(pid, []).append(serial)
    return out
