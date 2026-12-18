"""Renewable energy stock-in: one locked, logged receive for panels, batteries, inverters, kits."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

CENT = Decimal("0.01")


def _money(value, label, *, allow_blank=True):
    text = str(value if value is not None else "").replace(",", "").strip()
    if not text:
        if allow_blank:
            return None
        raise ValidationError(f"Enter the {label}.")
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        raise ValidationError(f"Enter a valid {label}.")
    if not amount.is_finite() or amount < 0:
        raise ValidationError(f"Enter a valid {label}.")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


@transaction.atomic
def receive(business, user, *, product_id=None, new_product_name: str = "", category: str = "other",
            unit: str = "unit", quantity, cost_price=None, selling_price=None, supplier: str = "",
            notes: str = "", received_date=None):
    """Add received stock. Cost is re-averaged over what is already on the shelf; a blank cost leaves the
    product's known cost alone (unknown is not zero). Two stock-ins at once both count (row lock)."""
    from inventory.models_energy import EnergyProduct, EnergyStockIn

    try:
        qty = int(str(quantity).strip())
    except (TypeError, ValueError):
        raise ValidationError("Enter a valid quantity.")
    if qty <= 0:
        raise ValidationError("Quantity must be at least 1.")
    cost = _money(cost_price, "cost price")
    sell = _money(selling_price, "selling price")
    if isinstance(received_date, str) and received_date:
        try:
            received_date = date.fromisoformat(received_date[:10])
        except ValueError:
            raise ValidationError("Enter a valid date.")
    received_date = received_date or timezone.localdate()
    if received_date > timezone.localdate():
        raise ValidationError("The date received cannot be in the future.")

    if product_id not in (None, ""):
        product = EnergyProduct.objects.select_for_update().filter(pk=product_id, business=business).first()
        if product is None:
            raise ValidationError("Selected product not found.")
    elif (new_product_name or "").strip():
        name = " ".join(new_product_name.split())[:200]
        product = EnergyProduct.objects.select_for_update().filter(business=business, name__iexact=name).first()
        if product is None:
            product = EnergyProduct.objects.create(business=business, name=name, category=category or "other",
                                                   unit=(unit or "unit")[:20], selling_price=sell or Decimal("0"))
            product = EnergyProduct.objects.select_for_update().get(pk=product.pk)
    else:
        raise ValidationError("Select an existing product or enter a new product name.")

    if cost is not None:
        held = Decimal(product.quantity_in_stock or 0)
        old = Decimal(product.cost_price or 0)
        product.cost_price = cost if held <= 0 or not old else ((held * old + qty * cost) / (held + qty)).quantize(
            CENT, rounding=ROUND_HALF_UP)
    if sell:
        product.selling_price = sell
    product.quantity_in_stock += qty
    product.save()
    EnergyStockIn.objects.create(
        business=business, product=product, quantity=qty,
        # the row needs a number: a blank cost is recorded as 0 and said so in the notes
        cost_price=cost if cost is not None else Decimal("0"),
        supplier=str(supplier or "")[:200],
        notes=(str(notes or "") + ("" if cost is not None else " [cost not entered]")).strip(),
        received_date=received_date, recorded_by=user if getattr(user, "pk", None) else None)
    return {"product": product, "quantity": qty, "unit_cost": cost}
