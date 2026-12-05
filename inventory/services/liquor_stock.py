"""
Liquor stock service: the only code that changes liquor stock.

All functions must run inside a database transaction (they lock rows with
select_for_update). Public entry points are decorated with
transaction.atomic; the private helpers assume the caller holds the locks.

Costing: product.cost_per_bottle holds the moving weighted-average cost of
one full container (beer/cider bottle, spirits/wine bottle or cask). Each
receipt re-averages it with the received cost; each sale records the cost of
what it consumed at the average current at that moment, so later price or
cost changes never alter historical sales. Pouring cost is pro-rata by
volume: cost_of(ml) = avg_container_cost * ml / container_volume_ml.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from inventory import liquor_rules as R

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")


class InsufficientStockError(ValidationError):
    """Requested quantity is larger than the available stock."""


def _money(v) -> Decimal:
    return Decimal(v or 0).quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------
# locations and balances
# --------------------------------------------------------------------------
def resolve_location(business, location=None):
    """The given location (validated to belong to the business) or the
    business's default location (falls back to the first one)."""
    from inventory.models import Location

    if location is not None:
        loc_id = getattr(location, "pk", location)
        loc = Location.objects.filter(pk=loc_id, business=business).first()
        if loc is None:
            raise ValidationError("Location does not belong to this business.")
        return loc
    qs = Location.objects.filter(business=business)
    return qs.filter(is_default=True).order_by("id").first() or qs.order_by("id").first()


def ensure_ready(product) -> None:
    """
    Adopt a product created outside this service (legacy screens, admin,
    fixtures): normalise the category, fill missing volume settings from the
    legacy shots/glasses-per-bottle fields, and convert the legacy
    quantity_in_stock into a balance row. Same mapping as migration 1088;
    the number of sellable units is unchanged. No-op once a balance exists.
    """
    from inventory.models import LiquorStockBalance, LiquorStockMovement, MerchProduct

    if LiquorStockBalance.objects.filter(product=product).exists():
        return
    cat = R.normalize_category(product.category)
    updates = {}
    if product.category != cat:
        updates["category"] = cat
    if cat in (R.SPIRITS, R.WHISKY) and not (product.container_volume_ml and product.serving_size_ml):
        per = int(product.shots_per_bottle or 24)
        updates.update(serving_size_ml=product.serving_size_ml or 30)
        updates.update(container_volume_ml=product.container_volume_ml or per * updates["serving_size_ml"],
                       has_shots=True, shots_per_bottle=per)
    if cat == R.WINE and not (product.container_volume_ml and product.serving_size_ml):
        per = int(product.glasses_per_bottle or 5) if product.has_glasses else 5
        serving = product.serving_size_ml or 150
        updates.update(serving_size_ml=serving, container_volume_ml=product.container_volume_ml or per * serving,
                       has_glasses=True, glasses_per_bottle=per,
                       liquor_packaging=product.liquor_packaging or R.PACKAGING_BOTTLE)
        if not product.has_glasses:
            legacy_bottles_only = True
        else:
            legacy_bottles_only = False
    else:
        legacy_bottles_only = cat == R.WINE and not product.has_glasses
    if cat == R.CIDER and product.bottles_per_crate != R.SIX_PACK_SIZE:
        updates["bottles_per_crate"] = R.SIX_PACK_SIZE
    if updates:
        MerchProduct.objects.filter(pk=product.pk).update(**updates)
        for k, v in updates.items():
            setattr(product, k, v)

    qty = int(product.quantity_in_stock or 0)
    units, open_ml = qty, 0
    if R.is_poured(product) and not legacy_bottles_only:
        cfg = R.poured_config(product)
        units, rem = divmod(qty, cfg.servings_per_container)
        open_ml = rem * cfg.serving_ml
    location = resolve_location(product.business)
    LiquorStockBalance.objects.create(
        business_id=product.business_id, product=product, location=location, units=units, open_ml=open_ml
    )
    if units or open_ml:
        LiquorStockMovement.objects.create(
            business_id=product.business_id, product=product, location=location,
            movement_type=LiquorStockMovement.OPENING_BALANCE, units_delta=units, ml_delta=open_ml,
            value=_value(product, units, open_ml if R.is_poured(product) else 0),
            notes=f"Adopted legacy quantity_in_stock={qty}",
        )
    _sync_quantity(product)


def _lock_balance(product, location):
    from inventory.models import LiquorStockBalance

    ensure_ready(product)
    bal, _ = LiquorStockBalance.objects.get_or_create(
        product=product, location=location, defaults={"business_id": product.business_id}
    )
    return LiquorStockBalance.objects.select_for_update().get(pk=bal.pk)


def _lock_product(business, product_id):
    from inventory.business_kinds import BusinessKind
    from inventory.models import MerchProduct

    try:
        return MerchProduct.objects.select_for_update().get(
            pk=getattr(product_id, "pk", product_id), business=business, kind=BusinessKind.LIQUOR
        )
    except MerchProduct.DoesNotExist:
        raise ValidationError("Product not found")


def sellable_units_total(product) -> int:
    """Legacy-compatible stock figure: bottles (counted) or servings (poured)."""
    from inventory.models import LiquorStockBalance

    agg = LiquorStockBalance.objects.filter(product=product).aggregate(u=Sum("units"), ml=Sum("open_ml"))
    units, ml = agg["u"] or 0, agg["ml"] or 0
    if not R.is_poured(product):
        return units
    try:
        cfg = R.poured_config(product)
    except ValidationError:
        return 0
    return units * cfg.servings_per_container + ml // cfg.serving_ml


def _sync_quantity(product) -> None:
    from inventory.models import MerchProduct

    qty = sellable_units_total(product)
    MerchProduct.objects.filter(pk=product.pk).update(quantity_in_stock=qty)
    product.quantity_in_stock = qty


# --------------------------------------------------------------------------
# costs
# --------------------------------------------------------------------------
def _container_cost(product) -> Decimal:
    return Decimal(product.cost_per_bottle or 0)


def _value(product, units: int, ml: int) -> Decimal:
    """Cost value of `units` bottles/containers plus `ml` of poured liquid."""
    cost = _container_cost(product) * Decimal(units)
    if ml:
        cfg = R.poured_config(product)
        cost += _container_cost(product) * Decimal(ml) / Decimal(cfg.container_ml)
    return _money(cost)


def _total_equivalent_containers(product) -> Decimal:
    from inventory.models import LiquorStockBalance

    agg = LiquorStockBalance.objects.filter(product=product).aggregate(u=Sum("units"), ml=Sum("open_ml"))
    units, ml = Decimal(agg["u"] or 0), Decimal(agg["ml"] or 0)
    if R.is_poured(product) and ml:
        units += ml / Decimal(R.poured_config(product).container_ml)
    return units


def _set_derived_costs(product) -> List[str]:
    fields = ["cost_per_bottle"]
    if R.is_poured(product):
        cfg = R.poured_config(product)
        serving_cost = _money(_container_cost(product) * cfg.serving_ml / cfg.container_ml)
        if R.serving_unit(product) == R.SHOT:
            product.cost_per_shot = serving_cost
            fields.append("cost_per_shot")
        else:
            product.cost_per_glass = serving_cost
            fields.append("cost_per_glass")
    return fields


# --------------------------------------------------------------------------
# stock description
# --------------------------------------------------------------------------
def describe_stock(product, location=None) -> Dict:
    """Human-readable stock, e.g. '9 full bottles + 18 shots in an opened bottle'."""
    from inventory.models import LiquorStockBalance

    qs = LiquorStockBalance.objects.filter(product=product)
    if location is not None:
        qs = qs.filter(location=location)
    agg = qs.aggregate(u=Sum("units"), ml=Sum("open_ml"))
    units, ml = agg["u"] or 0, agg["ml"] or 0
    cat = R.normalize_category(product.category)
    info = {"category": cat, "units": units, "open_ml": ml}

    if not R.is_poured(product):
        info["bottles"] = units
        text = f"{units} {R.unit_label(R.BOTTLE, units).lower()}"
        if cat == R.BEER and (product.bottles_per_crate or 0) > 0 and units:
            crates, loose = divmod(units, product.bottles_per_crate)
            text += f" ({crates} {R.unit_label(R.CRATE, crates).lower()} + {loose} loose)"
        elif cat == R.CIDER and units:
            packs, loose = divmod(units, R.SIX_PACK_SIZE)
            text += f" ({packs} {R.unit_label(R.SIX_PACK, packs).lower()} + {loose} loose)"
        info.update(text=text, sellable={u: units // R.bottles_per_stock_unit(product, u) for u in R.sale_units(product)})
        return info

    try:
        cfg = R.poured_config(product)
    except ValidationError:
        info.update(text="Not configured", sellable={})
        return info
    container = R.container_unit(product)
    serving = R.serving_unit(product)
    servings_open, residual = divmod(ml, cfg.serving_ml)
    parts = [f"{units} full {R.unit_label(container, units).lower()}"]
    if ml:
        parts.append(
            f"{servings_open} {R.unit_label(serving, servings_open).lower()} remaining in an opened "
            f"{R.unit_label(container).lower()}"
        )
    text = " + ".join(parts)
    if residual:
        text += f" ({residual} ml below one {R.unit_label(serving).lower()})"
    info.update(
        sealed=units,
        servings_open=servings_open,
        residual_ml=residual,
        servings_total=units * cfg.servings_per_container + servings_open,
        text=text,
        sellable={serving: (units * cfg.container_ml + ml) // cfg.serving_ml, container: units},
    )
    return info


# --------------------------------------------------------------------------
# core take/return
# --------------------------------------------------------------------------
@dataclass
class Take:
    units: int = 0          # bottles or sealed containers removed from `units`
    ml: int = 0             # ml poured from the open pool
    opened: int = 0         # sealed containers opened to serve this take
    cost: Decimal = Decimal("0.00")
    open_movement_id: Optional[int] = None


def _take(product, balance, unit: str, quantity: int, *, user=None, sale=None) -> Take:
    """Remove `quantity` x `unit` from the locked balance. Opens sealed
    containers when the open pool cannot cover the servings."""
    from inventory.models import LiquorStockMovement

    if quantity <= 0:
        raise ValidationError("Quantity must be at least 1.")
    t = Take()

    if not R.is_poured(product):
        need = quantity * R.bottles_per_stock_unit(product, unit)
        if balance.units < need:
            raise InsufficientStockError(
                f"Insufficient stock for {product.name}: {balance.units} bottle(s) available, {need} needed."
            )
        balance.units -= need
        t.units = need
        t.cost = _value(product, need, 0)
        return t

    cfg = R.poured_config(product)
    if unit == R.container_unit(product):
        if balance.units < quantity:
            raise InsufficientStockError(
                f"Insufficient stock: not enough unopened {R.unit_label(unit, 2).lower()} of {product.name}: "
                f"{balance.units} available, {quantity} requested. Liquid in opened containers "
                f"can only be sold as {R.unit_label(R.serving_unit(product), 2).lower()}."
            )
        balance.units -= quantity
        t.units = quantity
        t.cost = _value(product, quantity, 0)
        return t

    # serving (shot / glass)
    need_ml = quantity * cfg.serving_ml
    if balance.open_ml + balance.units * cfg.container_ml < need_ml:
        available = (balance.open_ml + balance.units * cfg.container_ml) // cfg.serving_ml
        raise InsufficientStockError(
            f"Insufficient stock for {product.name}: {available} {R.unit_label(unit, available).lower()} available, "
            f"{quantity} requested."
        )
    while balance.open_ml < need_ml:
        balance.units -= 1
        balance.open_ml += cfg.container_ml
        t.opened += 1
    balance.open_ml -= need_ml
    t.ml = need_ml
    t.cost = _value(product, 0, need_ml)
    if t.opened:
        t.open_movement_id = LiquorStockMovement.objects.create(
            business_id=product.business_id, product=product, location=balance.location,
            movement_type=LiquorStockMovement.OPEN_CONTAINER, unit=R.container_unit(product),
            quantity=t.opened, units_delta=-t.opened, ml_delta=t.opened * cfg.container_ml,
            value=Decimal("0.00"), sale=sale, created_by=user,
            notes=f"Opened {t.opened} {R.unit_label(R.container_unit(product), t.opened).lower()} to serve sale",
        ).pk
    return t


# --------------------------------------------------------------------------
# public API
# --------------------------------------------------------------------------
@transaction.atomic
def configure_product(product, *, save=True) -> None:
    """Validate a liquor product's settings and fill compatibility fields."""
    R.apply_derived_fields(product)
    R.validate_product_config(product)
    if save:
        product.save()


@transaction.atomic
def receive_stock(
    *, business, product_id, unit: str, quantity: int, cost_per_unit, user=None, location=None,
    date_received=None, notes: str = "", selling_price=None, delivery_ref: str = "",
) -> Dict:
    """Receive stock (crates of beer, six-packs/bottles of cider, bottles of
    spirits, bottles or casks of wine). `cost_per_unit` is the cost of one
    received unit (e.g. one crate)."""
    from inventory.models import LiquorStockMovement
    from inventory.models_verticals import LiquorStockInTransaction

    product = _lock_product(business, product_id)
    ensure_ready(product)
    R.validate_product_config(product)
    unit = R.validate_stock_in_unit(product, unit)
    quantity = int(quantity)
    if quantity <= 0:
        raise ValidationError("Quantity received must be at least 1.")
    cost_per_unit = Decimal(str(cost_per_unit or 0))
    if cost_per_unit <= 0:
        raise ValidationError("Enter the purchase cost.")
    location = resolve_location(business, location)

    if R.is_poured(product):
        containers = quantity
        cfg = R.poured_config(product)
        units_added = quantity
        base_units_added = quantity * cfg.servings_per_container
    else:
        containers = quantity * R.bottles_per_stock_unit(product, unit)  # bottles
        units_added = containers
        base_units_added = containers
    total_cost = _money(cost_per_unit * quantity)

    # moving weighted-average cost per container (bottle / cask)
    existing = _total_equivalent_containers(product)
    old_avg = _container_cost(product)
    if existing > 0 and old_avg > 0:
        new_avg = (existing * old_avg + total_cost) / (existing + containers)
    else:
        new_avg = total_cost / containers
    product.cost_per_bottle = _money(new_avg)
    fields = _set_derived_costs(product)
    if selling_price:
        product.price_per_bottle = Decimal(str(selling_price))
        fields.append("price_per_bottle")
    product.save(update_fields=fields)

    balance = _lock_balance(product, location)
    balance.units += units_added
    balance.save(update_fields=["units", "updated_at"])

    LiquorStockMovement.objects.create(
        business=business, product=product, location=location, movement_type=LiquorStockMovement.RECEIPT,
        unit=unit, quantity=quantity, units_delta=units_added, value=total_cost, created_by=user,
        notes=(notes or "")[:255], delivery_ref=(delivery_ref or "")[:32],
    )
    txn = dict(
        business=business, location=location, product=product, quantity_added=base_units_added,
        unit_cost=_money(total_cost / base_units_added), total_cost=total_cost, notes=notes or "",
        created_by=user, selling_price_at_time=selling_price or None,
    )
    if date_received:
        txn["date_received"] = date_received
    LiquorStockInTransaction.objects.create(**txn)
    _sync_quantity(product)
    return {
        "ok": True,
        "product_id": product.pk,
        "units_added": units_added,
        "total_cost": total_cost,
        "average_container_cost": product.cost_per_bottle,
        "stock": describe_stock(product),
        "message": f"Received {quantity} {R.unit_label(unit, quantity).lower()} of {product.name}.",
    }


def take_for_sale(product, unit: str, quantity: int, location, *, user=None) -> Take:
    """Lock the balance and remove stock for a sale (caller holds product lock)."""
    balance = _lock_balance(product, location)
    t = _take(product, balance, unit, quantity, user=user)
    balance.save(update_fields=["units", "open_ml", "updated_at"])
    return t


def record_sale_movement(product, location, sale, t: Take, unit: str, quantity: int, user=None) -> None:
    from inventory.models import LiquorStockMovement

    if t.open_movement_id:
        LiquorStockMovement.objects.filter(pk=t.open_movement_id).update(sale=sale)
    LiquorStockMovement.objects.create(
        business_id=product.business_id, product=product, location=location,
        movement_type=LiquorStockMovement.SALE, unit=unit, quantity=quantity,
        units_delta=-t.units, ml_delta=-t.ml, value=-t.cost, sale=sale, created_by=user,
    )
    _sync_quantity(product)


def restore_for_sale(sale, *, user=None, reason: str = "") -> int:
    """Return to stock exactly what `sale` consumed. Returns base units restored
    (bottles for counted products, servings for poured)."""
    from inventory.models import LiquorStockMovement, MerchProduct

    product = MerchProduct.objects.select_for_update().get(pk=sale.product_id)
    location = sale.location or resolve_location(product.business)
    units, ml = sale.stock_units_moved, sale.stock_ml_moved
    ensure_ready(product)
    if not units and not ml:
        # Sale recorded before the volume model: derive what it consumed.
        unit = sale.unit
        if R.is_poured(product):
            cfg = R.poured_config(product)
            if unit == R.serving_unit(product) or unit in (R.SHOT, R.GLASS):
                ml = sale.quantity * cfg.serving_ml
            else:
                units = sale.quantity
        else:
            units = sale.quantity * R.bottles_per_stock_unit(product, unit if unit in (R.SIX_PACK, R.CRATE) else R.BOTTLE)
    balance = _lock_balance(product, location)
    balance.units += units
    balance.open_ml += ml
    balance.save(update_fields=["units", "open_ml", "updated_at"])
    LiquorStockMovement.objects.create(
        business_id=product.business_id, product=product, location=location,
        movement_type=LiquorStockMovement.SALE_REVERSAL, unit=sale.unit, quantity=sale.quantity,
        units_delta=units, ml_delta=ml, value=Decimal(sale.total_cost or 0), sale=sale, created_by=user,
        notes=(reason or "")[:255],
    )
    _sync_quantity(product)
    if R.is_poured(product):
        cfg = R.poured_config(product)
        return units * cfg.servings_per_container + ml // cfg.serving_ml
    return units


ADJUSTMENT_REASONS = {
    "SPILLAGE": "Spillage",
    "BARMAN_SHOTS": "Staff consumption",
    "BREAKAGE": "Breakage",
    "EXPIRED": "Expired",
    "THEFT": "Theft / missing",
    "CORRECTION": "Stock count correction",
    "RESIDUAL": "Residual liquid written off",
}


@transaction.atomic
def adjust_stock(
    *, business, product_id, reason: str, user=None, location=None, units: int = 0, servings: int = 0,
    ml: int = 0, notes: str = "",
) -> Dict:
    """
    Record a non-sale stock change.

    units    - bottles (beer/cider) or sealed containers (spirits/wine);
               negative removes (breakage, theft), positive adds (count
               correction only).
    servings - shots/glasses lost from the opened container (spillage, staff).
    ml       - millilitres lost from the opened container (residual write-off).
    Stock can never go negative.
    """
    from inventory.models import LiquorStockMovement
    from inventory.models_verticals import LiquorStockAdjustment

    reason = (reason or "").upper()
    if reason not in ADJUSTMENT_REASONS:
        raise ValidationError(f"Unknown adjustment reason '{reason}'.")
    product = _lock_product(business, product_id)
    location = resolve_location(business, location)
    balance = _lock_balance(product, location)

    units, servings, ml = int(units or 0), int(servings or 0), int(ml or 0)
    if units > 0 and reason != "CORRECTION":
        raise ValidationError("Only a stock count correction can add stock. Use stock-in for deliveries.")
    if servings < 0 or ml < 0:
        raise ValidationError("Enter the amount lost as a positive number.")
    if (servings or ml) and not R.is_poured(product):
        raise ValidationError(f"{product.name} is counted in bottles; record breakage in bottles.")
    ml_delta = 0
    if servings or ml:
        cfg = R.poured_config(product)
        ml_delta = -(servings * cfg.serving_ml + ml)
    if units == 0 and ml_delta == 0:
        raise ValidationError("Enter the quantity to adjust.")
    if balance.units + units < 0:
        raise InsufficientStockError(f"Only {balance.units} available to remove.")
    if balance.open_ml + ml_delta < 0:
        raise InsufficientStockError(
            f"Only {balance.open_ml} ml left in the opened container. Open a new container first if needed."
        )
    balance.units += units
    balance.open_ml += ml_delta
    balance.save(update_fields=["units", "open_ml", "updated_at"])

    value = _value(product, abs(units), abs(ml_delta)) * (1 if units > 0 else -1)
    LiquorStockMovement.objects.create(
        business=business, product=product, location=location, movement_type=LiquorStockMovement.ADJUSTMENT,
        reason=reason, unit=R.container_unit(product) if units else (R.serving_unit(product) or ""),
        quantity=units or servings, units_delta=units, ml_delta=ml_delta, value=value, created_by=user,
        notes=(notes or "")[:255],
    )
    before = product.quantity_in_stock or 0
    _sync_quantity(product)
    LiquorStockAdjustment.objects.create(
        business=business, product=product, location=location, quantity_change=product.quantity_in_stock - before,
        reason=reason if reason in dict(LiquorStockAdjustment._meta.get_field("reason").choices) else "OTHER",
        notes=notes or ADJUSTMENT_REASONS[reason], adjusted_by=user,
    )
    return {"ok": True, "value": value, "stock": describe_stock(product, location)}


@transaction.atomic
def open_container(*, business, product_id, user=None, location=None) -> Dict:
    """Manually open a sealed bottle/cask (e.g. at the start of a shift)."""
    from inventory.models import LiquorStockMovement

    product = _lock_product(business, product_id)
    if not R.is_poured(product):
        raise ValidationError("Only spirits, whisky and wine have containers to open.")
    cfg = R.poured_config(product)
    location = resolve_location(business, location)
    balance = _lock_balance(product, location)
    if balance.units < 1:
        raise InsufficientStockError("No unopened containers left.")
    balance.units -= 1
    balance.open_ml += cfg.container_ml
    balance.save(update_fields=["units", "open_ml", "updated_at"])
    LiquorStockMovement.objects.create(
        business=business, product=product, location=location, movement_type=LiquorStockMovement.OPEN_CONTAINER,
        unit=R.container_unit(product), quantity=1, units_delta=-1, ml_delta=cfg.container_ml, created_by=user,
    )
    _sync_quantity(product)
    return {"ok": True, "stock": describe_stock(product, location)}


@transaction.atomic
def transfer_units(*, business, product_id, units: int, direction: str, user=None, location=None, notes="") -> None:
    """Move whole bottles/containers out to (or back from) a staff assignment."""
    from inventory.models import LiquorStockMovement

    product = _lock_product(business, product_id)
    location = resolve_location(business, location)
    balance = _lock_balance(product, location)
    units = int(units)
    if units <= 0:
        raise ValidationError("Quantity must be positive.")
    if direction == "out":
        if balance.units < units:
            raise InsufficientStockError(f"Insufficient stock. Available: {balance.units}, requested: {units}.")
        balance.units -= units
        mtype, delta = LiquorStockMovement.TRANSFER_OUT, -units
    else:
        balance.units += units
        mtype, delta = LiquorStockMovement.TRANSFER_IN, units
    balance.save(update_fields=["units", "updated_at"])
    LiquorStockMovement.objects.create(
        business=business, product=product, location=location, movement_type=mtype,
        unit=R.container_unit(product), quantity=units, units_delta=delta,
        value=_value(product, units, 0) * (1 if delta > 0 else -1), created_by=user, notes=(notes or "")[:255],
    )
    _sync_quantity(product)


def stock_valuation(business, location=None) -> Dict:
    """Cost value of liquor stock on hand (weighted-average cost)."""
    from inventory.models import LiquorStockBalance

    qs = LiquorStockBalance.objects.filter(business=business).select_related("product")
    if location is not None:
        qs = qs.filter(location=location)
    total = Decimal("0.00")
    for b in qs:
        try:
            total += _value(b.product, b.units, b.open_ml if R.is_poured(b.product) else 0)
        except ValidationError:
            continue
    return {"value": _money(total)}


UNDO_DELIVERY_REASON = "UNDO_DELIVERY"


def delivery_undo_marker(movement_id: int) -> str:
    return f"[undo:{movement_id}]"


def receipt_is_undone(movement) -> bool:
    from inventory.models import LiquorStockMovement

    return LiquorStockMovement.objects.filter(
        business_id=movement.business_id, reason=UNDO_DELIVERY_REASON,
        notes__startswith=delivery_undo_marker(movement.pk),
    ).exists()


@transaction.atomic
def undo_receipt(*, business, movement_id: int, user=None, reason: str = "") -> Dict:
    """
    Undo a stock delivery entered by mistake.

    Nothing is deleted: an offsetting adjustment removes the units, a
    negative stock-in record offsets the purchase, and the average cost goes
    back to what it was. Refused if some of the delivered bottles are no
    longer on the shelf (sold or moved) - count the stock instead.
    """
    from inventory.models import LiquorStockMovement
    from inventory.models_verticals import LiquorStockInTransaction

    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Say why this delivery is being undone.")
    mv = (LiquorStockMovement.objects.select_for_update()
          .filter(business=business, pk=movement_id, movement_type=LiquorStockMovement.RECEIPT).first())
    if mv is None:
        raise ValidationError("Delivery not found.")
    if receipt_is_undone(mv):
        raise ValidationError("This delivery has already been undone.")
    product = _lock_product(business, mv.product_id)
    balance = _lock_balance(product, mv.location)
    units = int(mv.units_delta or 0)
    if units <= 0:
        raise ValidationError("This delivery added no stock.")
    if balance.units < units:
        raise InsufficientStockError(
            f"Only {balance.units} of the {units} delivered are still in stock, so the delivery cannot be "
            "undone automatically. Do a stock count correction instead."
        )

    # Average cost back to what it was before this delivery.
    containers = _total_equivalent_containers(product)
    avg = _container_cost(product)
    remaining = containers - units
    if remaining > 0 and avg > 0:
        prev = (containers * avg - mv.value) / remaining
        if prev > 0:
            product.cost_per_bottle = _money(prev)
            product.save(update_fields=_set_derived_costs(product))

    balance.units -= units
    balance.save(update_fields=["units", "updated_at"])
    LiquorStockMovement.objects.create(
        business=business, product=product, location=mv.location, movement_type=LiquorStockMovement.ADJUSTMENT,
        reason=UNDO_DELIVERY_REASON, unit=mv.unit, quantity=-mv.quantity, units_delta=-units,
        value=-mv.value, created_by=user, notes=f"{delivery_undo_marker(mv.pk)} {reason}"[:255],
    )
    LiquorStockInTransaction.objects.create(
        business=business, location=mv.location, product=product,
        quantity_added=-(units * (R.poured_config(product).servings_per_container if R.is_poured(product) else 1)),
        unit_cost=Decimal("0.00"), total_cost=-mv.value, created_by=user,
        notes=f"Undo of delivery #{mv.pk}: {reason}"[:500],
    )
    _sync_quantity(product)
    return {"ok": True, "product": product.name, "units_removed": units, "value": mv.value}
