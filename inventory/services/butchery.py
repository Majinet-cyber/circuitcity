"""
Butchery stock and sales service.

Units: weight products are held in kilograms with 3 decimal places
(1 g precision); unit products ("pcs") are held as whole pieces.
Grams typed at the till are converted exactly: 750 g = 0.750 kg.

Costing (documented policy): ButcheryProduct.cost_price is the moving
weighted-average cost per kg / piece. Every receipt into product stock
(intake allocation, processing output) re-averages it; each sale stores the
cost at that moment (cost_price_snapshot), so later cost changes never alter
historical profit.

Carcass handling: a carcass/bulk intake is NOT product stock. Its weight
moves into product stock only through allocation or processing, and both
consume the intake's remaining weight, so the same kilograms can never be
counted twice. Processing spreads the intake cost over the output cuts, so
trimming / bone loss is absorbed into the cost of the saleable cuts.

Wastage (spoilage, expiry, trimming, weight loss) reduces stock and is
recorded once as a "wastage" expense at cost.
"""
from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

KG = Decimal("0.001")
CENT = Decimal("0.01")


def parse_quantity(value, unit: str = "kg", product=None) -> Decimal:
    """'750' + unit 'g' -> 0.750 kg; '1.5' + 'kg' -> 1.500; pieces must be whole."""
    raw = str(value if value is not None else "").replace(",", "").strip().lower()
    unit = (unit or "kg").strip().lower()
    if raw.endswith("kg"):
        raw, unit = raw[:-2].strip(), "kg"
    elif raw.endswith("g"):
        raw, unit = raw[:-1].strip(), "g"
    try:
        q = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise ValidationError("Enter a valid quantity.")
    if q.is_nan() or q.is_infinite() or q <= 0:
        raise ValidationError("Quantity must be greater than zero.")
    product_unit = getattr(product, "unit", "kg") if product is not None else unit
    if product_unit == "pcs":
        if unit not in ("pcs", "kg") or q != q.to_integral_value():
            raise ValidationError(f"{getattr(product, 'name', 'This product')} is sold in whole pieces.")
        return q.quantize(Decimal("1"))
    if unit == "g":
        q = q / Decimal(1000)
    elif unit != "kg":
        raise ValidationError(f"Unknown unit '{unit}'.")
    q = q.quantize(KG, rounding=ROUND_HALF_UP)
    if q <= 0:
        raise ValidationError("Quantity is below 1 gram.")
    return q


def _money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _weighted(old_qty: Decimal, old_cost: Decimal, add_qty: Decimal, add_cost: Decimal) -> Decimal:
    old_qty = max(Decimal("0"), old_qty or Decimal("0"))
    if old_qty <= 0 or not old_cost:
        return _money(add_cost)
    return _money((old_qty * old_cost + add_qty * add_cost) / (old_qty + add_qty))


def _lock(business, product_id):
    from inventory.models_butchery import ButcheryProduct

    try:
        return ButcheryProduct.objects.select_for_update().get(pk=product_id, business=business)
    except ButcheryProduct.DoesNotExist:
        raise ValidationError("Product not found")


def _receive(product, qty: Decimal, cost_per_unit: Decimal) -> None:
    product.cost_price = _weighted(product.stock_quantity, product.cost_price, qty, cost_per_unit)
    product.stock_quantity = (product.stock_quantity or Decimal("0")) + qty
    product.save(update_fields=["stock_quantity", "cost_price", "updated_at"])


@transaction.atomic
def receive_stock(*, business, product_id, quantity, unit: str = "kg", unit_cost=None, user=None) -> Dict:
    """Bought-in stock (sausages, chicken, mince from a supplier): kg, g or whole pieces, per the product.
    Cost is per kg / piece and re-averaged; a blank cost leaves the known cost alone (unknown is not zero).
    Carcasses still come in through intake + processing."""
    product = _lock(business, product_id)
    qty = parse_quantity(quantity, unit, product)
    if unit_cost not in (None, ""):
        try:
            cost = _money(str(unit_cost).replace(",", ""))
        except (InvalidOperation, ValueError):
            raise ValidationError("Enter a valid cost.")
        if cost < 0:
            raise ValidationError("Cost cannot be negative.")
        _receive(product, qty, cost)
    else:
        product.stock_quantity = (product.stock_quantity or Decimal("0")) + qty
        product.save(update_fields=["stock_quantity", "updated_at"])
    return {"product": product, "added": qty, "unit": getattr(product, "unit", "kg")}


def intake_consumed_kg(intake) -> Decimal:
    from inventory.models_butchery import ButcheryIntakeAllocation, ButcheryProcessingBatch

    allocated = ButcheryIntakeAllocation.objects.filter(intake=intake).aggregate(t=Sum("allocated_kg"))["t"] or 0
    processed = ButcheryProcessingBatch.objects.filter(intake=intake).aggregate(t=Sum("input_kg"))["t"] or 0
    return Decimal(str(allocated)) + Decimal(str(processed))


def intake_remaining_kg(intake) -> Decimal:
    return max(Decimal("0.000"), intake.intake_weight_kg - intake_consumed_kg(intake))


@transaction.atomic
def allocate_intake(*, business, intake_id, allocations: List[Dict], user=None) -> Dict:
    """Move intake weight directly into product stock at the intake's cost/kg."""
    from inventory.models_butchery import ButcheryIntake, ButcheryIntakeAllocation

    intake = ButcheryIntake.objects.select_for_update().get(pk=intake_id, business=business)
    rows = [(a["product_id"], parse_quantity(a["kg"], "kg")) for a in allocations if str(a.get("kg") or "").strip()
            and Decimal(str(a["kg"]).replace(",", "") or "0") > 0]
    total = sum((kg for _, kg in rows), Decimal("0"))
    remaining = intake_remaining_kg(intake)
    if total > remaining:
        raise ValidationError(f"Only {remaining} kg of this intake is left to allocate; you entered {total} kg.")
    cost = intake.cost_per_kg
    for pid, kg in rows:
        product = _lock(business, pid)
        ButcheryIntakeAllocation.objects.create(intake=intake, product=product, allocated_kg=kg)
        _receive(product, kg, cost)
    return {"ok": True, "allocated_kg": total, "remaining_kg": intake_remaining_kg(intake)}


@transaction.atomic
def process_intake(*, business, intake_id=None, input_kg, waste_kg=0, lines: List[Dict], meat_type="beef",
                   batch_date=None, notes="", user=None) -> Dict:
    """
    Cut an intake into products. input_kg is consumed from the intake; the
    intake cost of that weight is spread over the output cuts (waste absorbs
    no separate value). A line may override cost_per_kg.
    """
    from inventory.models_butchery import ButcheryIntake, ButcheryProcessingBatch, ButcheryProcessingLine

    input_kg = parse_quantity(input_kg, "kg")
    waste_kg = Decimal(str(waste_kg or 0).replace(",", "") or "0").quantize(KG)
    if waste_kg < 0:
        raise ValidationError("Waste cannot be negative.")
    intake = None
    if intake_id:
        intake = ButcheryIntake.objects.select_for_update().get(pk=intake_id, business=business)
        remaining = intake_remaining_kg(intake)
        if input_kg > remaining:
            raise ValidationError(f"Only {remaining} kg of this intake is left; you entered {input_kg} kg.")
    out = [(l["product_id"], parse_quantity(l["kg"], "kg"), Decimal(str(l.get("cost_per_kg") or "0").replace(",", "") or "0"))
           for l in lines if str(l.get("kg") or "").strip() and Decimal(str(l["kg"]).replace(",", "") or "0") > 0]
    if not out:
        raise ValidationError("Enter the weight of at least one cut.")
    output_kg = sum((kg for _, kg, _ in out), Decimal("0"))
    if output_kg + waste_kg > input_kg:
        raise ValidationError(f"Cuts ({output_kg} kg) plus waste ({waste_kg} kg) exceed the input ({input_kg} kg).")
    default_cost = Decimal("0")
    if intake is not None and output_kg > 0:
        default_cost = _money(intake.cost_per_kg * input_kg / output_kg)

    batch = ButcheryProcessingBatch.objects.create(
        business=business, batch_date=batch_date or timezone.localdate(), meat_type=meat_type, intake=intake,
        input_kg=input_kg, waste_kg=waste_kg, notes=notes or "", created_by=user,
        status=ButcheryProcessingBatch.STATUS_COMPLETE, completed_at=timezone.now(),
    )
    for pid, kg, cpkg in out:
        product = _lock(business, pid)
        cost = cpkg if cpkg > 0 else default_cost
        ButcheryProcessingLine.objects.create(batch=batch, product=product, output_kg=kg, cost_per_kg=cost)
        _receive(product, kg, cost)
    return {"ok": True, "batch_id": batch.pk, "output_kg": output_kg, "cost_per_kg": default_cost}


@transaction.atomic
def sell(*, business, user, lines: List[Dict], payments: Optional[Dict] = None, payment_method: str = "cash",
         customer_name: str = "", customer_phone: str = "", receipt_ref: str = "", notes: str = "",
         sale_date=None) -> Dict:
    """
    One sale with several cuts. lines: [{"product_id", "quantity", "unit": "kg"|"g"|"pcs", "unit_price"?}]
    Stock can never go negative; the sale is recorded once; payment split via
    wallet.payment_allocation.
    """
    from inventory.models_butchery import ButcherySale
    from wallet import payment_allocation as PA

    receipt_ref = (receipt_ref or "").strip()[:30] or uuid.uuid4().hex[:10].upper()
    existing = ButcherySale.objects.filter(business=business, receipt_ref=receipt_ref, is_rolled_back=False)
    if existing.exists():
        return {"ok": True, "duplicate": True, "receipt_ref": receipt_ref,
                "total": sum((s.total_amount for s in existing), Decimal("0.00"))}
    if not lines:
        raise ValidationError("Add at least one product to the sale.")

    created = []
    for line in lines:
        product = _lock(business, line["product_id"])
        qty = parse_quantity(line.get("quantity"), line.get("unit") or ("pcs" if product.unit == "pcs" else "kg"), product)
        price = line.get("unit_price")
        price = Decimal(str(price).replace(",", "")) if price not in (None, "") else product.selling_price
        if price <= 0:
            raise ValidationError(f"{product.name} has no selling price.")
        if qty > product.stock_quantity:
            raise ValidationError(f"Insufficient stock for {product.name}: {product.stock_quantity} {product.unit} available.")
        product.stock_quantity -= qty
        product.save(update_fields=["stock_quantity", "updated_at"])
        created.append(ButcherySale.objects.create(
            business=business, product=product, sale_date=sale_date or timezone.localdate(), quantity=qty,
            unit_price=price, cost_price_snapshot=product.cost_price, payment_method=payment_method,
            receipt_ref=receipt_ref, customer_name=customer_name, customer_phone=customer_phone,
            notes=notes or "", created_by=user,
        ))
    total = sum((s.total_amount for s in created), Decimal("0.00"))
    alloc = PA.validate(total, payments, customer_name=customer_name, customer_phone=customer_phone) if payments \
        else PA.single(total, "credit" if payment_method == "credit" else payment_method,
                       customer_name=customer_name, customer_phone=customer_phone)
    method = {"cash": "cash", "bank": "bank", "airtel_money": "airtel_money", "mpamba": "tnm_mpamba",
              "credit": "credit"}[alloc.primary_method]
    ButcherySale.objects.filter(pk__in=[s.pk for s in created]).update(payment_method=method)
    PA.record(business, f"butchery:receipt:{receipt_ref}", alloc, created_by=user, category="Butchery sale")
    cogs = sum(((s.quantity * s.cost_price_snapshot).quantize(CENT) for s in created), Decimal("0.00"))
    return {"ok": True, "duplicate": False, "receipt_ref": receipt_ref, "total": total, "cogs": cogs,
            "profit": total - cogs, "received": alloc.received, "credit": alloc.credit}


@transaction.atomic
def reverse_sale(*, business, receipt_ref: str, user=None, reason: str = "", restore_stock: bool = True) -> Dict:
    from inventory.models_butchery import ButcherySale
    from wallet import payment_allocation as PA

    sales = list(ButcherySale.objects.select_for_update().filter(business=business, receipt_ref=receipt_ref,
                                                                 is_rolled_back=False))
    if not sales:
        raise ValidationError("Sale not found or already reversed.")
    for s in sales:
        if restore_stock:
            product = _lock(business, s.product_id)
            product.stock_quantity += s.quantity
            product.save(update_fields=["stock_quantity", "updated_at"])
    ButcherySale.objects.filter(pk__in=[s.pk for s in sales]).update(is_rolled_back=True)
    PA.reverse(business, f"butchery:receipt:{receipt_ref}", created_by=user, reason=reason)
    return {"ok": True, "reversed": len(sales)}


WASTAGE_REASONS = {
    "spoilage": "Spoilage", "expired": "Expired", "trimming": "Trimming loss", "bones": "Bones / processing waste",
    "weight_loss": "Weight loss / discrepancy", "correction": "Stock count correction",
}


@transaction.atomic
def record_wastage(*, business, product_id, quantity, unit="kg", reason="spoilage", user=None, notes="") -> Dict:
    """Remove stock and record its cost once as a wastage expense."""
    from inventory.models_butchery import ButcheryExpense

    if reason not in WASTAGE_REASONS:
        raise ValidationError("Choose a wastage reason.")
    product = _lock(business, product_id)
    qty = parse_quantity(quantity, unit, product)
    if qty > product.stock_quantity:
        raise ValidationError(f"Only {product.stock_quantity} {product.unit} of {product.name} in stock.")
    product.stock_quantity -= qty
    product.save(update_fields=["stock_quantity", "updated_at"])
    value = _money(qty * product.cost_price)
    if value > 0:
        ButcheryExpense.objects.create(
            business=business, category="wastage", amount=value, expense_date=timezone.localdate(),
            description=f"{WASTAGE_REASONS[reason]}: {qty} {product.unit} {product.name}. {notes}".strip()[:255],
            created_by=user,
        )
    return {"ok": True, "quantity": qty, "value": value, "stock": product.stock_quantity}


def stock_value(business) -> Decimal:
    from inventory.models_butchery import ButcheryProduct

    total = Decimal("0.00")
    for p in ButcheryProduct.objects.filter(business=business, is_active=True).only("stock_quantity", "cost_price"):
        total += (p.stock_quantity or 0) * (p.cost_price or 0)
    return _money(total)
