"""Stock receiving: one engine for every inventory vertical (owner brief 2026-12-18).

    receive_batch(business, user, vertical="clothing", items=[...], supplier_name=..., invoice_ref=...,
                  received_on=..., extra_costs=..., location_id=..., notes=..., client_key=...)

The engine owns what every delivery shares: the receipt (supplier, date, invoice ref, store, employee,
notes, extra procurement costs), validation of those fields, all-or-nothing saving and duplicate
protection (`client_key`). Each vertical plugs in an *adapter* that knows its own quantities and applies
the stock through that vertical's existing, tested stock-in service — so liquor keeps crates and
bottles, phones keep IMEIs, pharmacy keeps batches, and no rule is copied. An adapter returns the lines
it received; the engine writes them on the receipt.

Stock purchases are not cost of goods sold: the receipt records what was paid for stock; COGS is
recorded only when items sell. A line with no cost stays "cost unknown" (never 0).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

MAX_ITEMS = 200

# vertical -> {"label", "apply": fn(business, user, item, receipt) -> [line dicts], "kinds": {...}}
ADAPTERS: Dict[str, Dict[str, Any]] = {}


def adapter(name: str, *, label: str, kinds: tuple):
    """Register a vertical's way of applying received stock."""
    def wrap(fn: Callable):
        ADAPTERS[name] = {"label": label, "apply": fn, "kinds": set(kinds)}
        return fn
    return wrap


def adapter_for(business) -> Optional[str]:
    kind = getattr(business, "kind", None) or getattr(business, "business_kind", None)
    for name, spec in ADAPTERS.items():
        if kind in spec["kinds"]:
            return name
    return None


def _money(value, label: str, *, allow_blank=True) -> Optional[Decimal]:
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
    return amount.quantize(Decimal("0.01"))


def _received_on(value) -> date:
    if not value:
        return timezone.localdate()
    if isinstance(value, date):
        day = value
    else:
        try:
            day = date.fromisoformat(str(value)[:10])
        except ValueError:
            raise ValidationError("Enter a valid receiving date.")
    if day > timezone.localdate():
        raise ValidationError("The receiving date cannot be in the future.")
    return day


@transaction.atomic
def receive_batch(business, user, *, items: List[Dict[str, Any]], vertical: Optional[str] = None,
                  supplier_name: str = "", supplier_phone: str = "", invoice_ref: str = "", received_on=None,
                  extra_costs=None, location_id=None, notes: str = "", client_key: str = ""):
    """Receive a whole delivery in one all-or-nothing save. Returns the StockReceipt."""
    from inventory.models import Location
    from inventory.models_receiving import StockReceipt, StockReceiptLine

    vertical = vertical or adapter_for(business)
    spec = ADAPTERS.get(vertical or "")
    if spec is None:
        raise ValidationError("Bulk stock-in is not available for this business yet.")
    kind = getattr(business, "kind", None) or getattr(business, "business_kind", None)
    if kind not in spec["kinds"]:
        raise ValidationError("That stock-in does not belong to this business.")
    items = [i for i in (items or []) if isinstance(i, dict)]
    if not items:
        raise ValidationError("Add at least one product.")
    if len(items) > MAX_ITEMS:
        raise ValidationError(f"Receive at most {MAX_ITEMS} products at a time.")

    location = None
    if location_id not in (None, ""):
        location = Location.objects.filter(pk=location_id, business=business).first()
        if location is None:
            raise ValidationError("That store / location was not found.")

    client_key = str(client_key or "")[:64]
    if client_key and StockReceipt.objects.filter(business=business, client_key=client_key).exists():
        raise ValidationError("This delivery was already saved (the button was pressed twice). Nothing was added again.")

    try:
        with transaction.atomic():
            receipt = StockReceipt.objects.create(
                business=business, location=location, vertical=vertical,
                supplier_name=" ".join(str(supplier_name or "").split())[:150],
                supplier_phone=" ".join(str(supplier_phone or "").split())[:30],
                invoice_ref=" ".join(str(invoice_ref or "").split())[:80],
                received_on=_received_on(received_on), notes=str(notes or "").strip()[:2000],
                extra_costs=_money(extra_costs, "extra costs (transport, duty…)") or Decimal("0"),
                client_key=client_key, received_by=user if getattr(user, "pk", None) else None)
    except IntegrityError:
        # The same delivery was saved at the same moment by another tap / device.
        raise ValidationError("This delivery was already saved (the button was pressed twice). Nothing was added again.")

    lines: List[Dict[str, Any]] = []
    for n, item in enumerate(items, start=1):
        try:
            lines.extend(spec["apply"](business, user, item, receipt) or [])
        except ValidationError as exc:
            name = str(item.get("label") or item.get("name") or f"Product {n}")[:60]
            raise ValidationError(f"{name}: {' '.join(exc.messages)}")
    lines = [l for l in lines if l.get("quantity")]
    if not lines:
        raise ValidationError("Add at least one item.")

    goods, uncosted, units = Decimal("0"), 0, Decimal("0")
    StockReceiptLine.objects.bulk_create([
        StockReceiptLine(receipt=receipt, position=i, product_label=str(l["product_label"])[:200],
                         product_ref=str(l.get("product_ref") or "")[:60],
                         variant_label=str(l.get("variant_label") or "")[:120],
                         quantity=Decimal(l["quantity"]), unit=str(l.get("unit") or "unit")[:20],
                         unit_cost=l.get("unit_cost"), barcode=str(l.get("barcode") or "")[:64])
        for i, l in enumerate(lines)])
    for l in lines:
        units += Decimal(l["quantity"])
        if l.get("unit_cost") is None:
            uncosted += 1
        else:
            goods += (Decimal(l["quantity"]) * Decimal(l["unit_cost"])).quantize(Decimal("0.01"))
    receipt.goods_cost, receipt.uncosted_lines, receipt.total_units = goods, uncosted, units
    receipt.save(update_fields=["goods_cost", "uncosted_lines", "total_units"])
    return receipt


# ============================================================================ adapters


@adapter("clothing", label="Clothing & footwear", kinds=("clothing",))
def _clothing(business, user, item, receipt):
    """item: {product_id? | category, style, brand} + selling_price, cost_price, rows[{color,size,qty,price,cost,barcode}]."""
    from inventory.services.clothing_service import stock_in_variants

    pid = str(item.get("product_id") or "")
    result = stock_in_variants(
        business, user, rows=item.get("rows") or [], product_id=int(pid) if pid.isdigit() else None,
        category=item.get("category") or "", style=item.get("style") or "", brand=item.get("brand") or "",
        selling_price=item.get("selling_price"), cost_price=item.get("cost_price"), location=receipt.location)
    product = result["product"]
    shared_cost = _money(item.get("cost_price"), "cost price")
    out = []
    for row, line in zip(result["clean_rows"], result["lines"]):
        if not row["qty"]:
            continue
        cost = row["cost"] if row["cost"] is not None else shared_cost
        for code in row["barcodes"] or [row["barcode"]]:
            out.append({"product_label": product.name, "product_ref": f"merch:{product.pk}",
                        "variant_label": line["label"] if (row["color"] or row["size"]) else "",
                        "quantity": 1 if row["barcodes"] else row["qty"], "unit": "pcs", "unit_cost": cost, "barcode": code})
    return out


@adapter("general_store", label="General Store", kinds=("mixed_retail",))
def _general_store(business, user, item, receipt):
    """item: {product_id, quantity, unit_cost?, selling_price?, serials?} — existing products only.
    Units (pcs, packs, kg, litres…) and serial tracking come from the product itself."""
    from inventory.models_mixed_retail import RetailProduct
    from inventory.services import mixed_retail

    pid = str(item.get("product_id") or "")
    if not pid.isdigit():
        raise ValidationError("Choose a product.")
    sell = _money(item.get("selling_price"), "selling price")
    res = mixed_retail.receive_stock(business=business, product_id=int(pid), quantity=item.get("quantity"),
                                     unit_cost=item.get("unit_cost"), serials=item.get("serials"), user=user)
    product: RetailProduct = res["product"]
    if sell is not None and sell > 0 and sell != product.selling_price:
        RetailProduct.objects.filter(pk=product.pk).update(selling_price=sell)
    return [{"product_label": product.name, "product_ref": f"retail:{product.pk}", "quantity": res["added"],
             "unit": product.unit, "unit_cost": _money(item.get("unit_cost"), "cost price"),
             "barcode": getattr(product, "barcode", "") or ""}]
