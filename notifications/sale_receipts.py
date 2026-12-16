"""Owner sale receipts. Resolve the final, committed sale data, never a pending cart.

Most tills store one row per item. Where a receipt key exists, read the whole
business-scoped receipt. Older phone and grocery tills only have row IDs, so
their checkout explicitly groups those IDs for the duration of one basket.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from decimal import Decimal

from django.db import models, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

# SalePayment reference prefixes already used by wallet.payment_allocation.
RECEIPTS = {
    "LiquorSale": ("cart_ref", "liquor:cart"),
    "RetailSale": ("receipt_ref", "retail:receipt"),
    "ClothingSale": ("receipt_ref", "clothing:receipt"),
    "ButcherySale": ("receipt_ref", "butchery:receipt"),
    "PharmacySale": ("receipt_ref", "pharmacy:receipt"),
}
# These records become sales *after* they are created.
COMPLETION = {
    "ElectronicsStockItem": ("status", {"SOLD"}),
    "LaptopSerial": ("status", {"SOLD"}),
    "CarDealerVehicle": ("status", {"sold"}),
    "Trip": ("status", {"completed"}),
    "WeldingJob": ("status", {"delivered"}),
    "WeldingInvoice": ("status", {"paid", "partial"}),
    "MarketplaceOrder": ("payment_status", {"paid"}),
    "LiquorSale": ("sale_type", {"sale", "credit"}),
}
SALE_MODELS = (
    *RECEIPTS,
    "CementSale",
    "GrocerySale",
    "EnergyItemSale",
    "GymPayment",
    "FarmLedgerEntry",
    "FarmLivestockEvent",
    "FarmCropSale",
    "FarmCashbook",
    "ConsultancyPayment",
    "WeldingRevenue",
    "CarHireRevenue",
    "MobileMoneyTransaction",
    "AccessoryStockLog",
    "ElectronicsStockItem",
    "LaptopSerial",
    "CarDealerVehicle",
    "Trip",
    "WeldingJob",
    "WeldingInvoice",
    "MarketplaceOrder",
)
_basket = ContextVar("sale_email_basket", default=None)


@contextmanager
def sale_basket():
    """Inside transaction.atomic, group only the sales from this checkout."""
    entries = []
    token = _basket.set(entries)
    try:
        yield
    finally:
        _basket.reset(token)
    if entries:
        transaction.on_commit(lambda: _committed(entries))


def queue_sale(sender, pk, using=None):
    entry = (sender, pk, using)
    basket = _basket.get()
    if basket is not None:
        basket.append(entry)
    else:
        transaction.on_commit(lambda: _committed([entry]), using=using)


def _committed(entries):
    # No mail or lookups until commit. Receipt delivery must never turn a
    # successful checkout into a failed request, even without a worker.
    try:
        from notifications.services import notify_sale_completion

        rows = []
        for model, pk, using in entries:
            row = model._base_manager.using(using).filter(pk=pk).first()
            if row is not None and eligible(row):
                rows.append(row)
        if rows:
            notify_sale_completion(rows[0], basket=rows if len(rows) > 1 else None)
    except Exception:
        logger.exception("Could not prepare sale email for %s #%s", entries[0][0].__name__, entries[0][1])


def eligible(row):
    kind = type(row).__name__
    if any(
        getattr(row, flag, False)
        for flag in (
            "is_void",
            "is_voided",
            "is_deleted",
            "is_rolled_back",
            "is_reversed",
            "reversal_of_id",
            "is_free",
        )
    ):
        return False
    if kind in COMPLETION:
        field, states = COMPLETION[kind]
        if getattr(row, field) not in states:
            return False
    if kind == "FarmLivestockEvent":
        return row.event_type == "sale"
    if kind == "GymPayment":
        return row.is_active
    if kind == "CarHireRevenue":
        return row.category in ("trip", "extra_charges")
    if kind == "WeldingRevenue":
        return row.category in ("consultation", "repair", "custom_job")
    if kind == "GrocerySale":
        return row.sale_type != "correction"
    if kind == "FarmLedgerEntry":
        return row.entry_type == "sale"
    if kind == "FarmCropSale":
        return not row.ledger_entry_id  # the ledger already represents the sale
    if kind == "FarmCashbook":
        return row.category.startswith("sales_") and row.amount > 0
    if kind == "AccessoryStockLog":
        return row.action == "SALE"
    if kind == "MobileMoneyTransaction":
        return row.tx_type == "airtime"  # deposits, withdrawals and transfers aren't sales
    if kind == "WeldingInvoice":
        return row.amount_paid > 0
    return True


def business_for(row):
    kind = type(row).__name__
    if kind == "FarmLivestockEvent":
        return row.batch.business
    if kind == "GymPayment":
        return row.member.business
    if kind == "MarketplaceOrder":
        return row.seller_business
    if kind == "Sale":
        if row.location.business_id != row.item.business_id:
            return None
        return row.location.business
    if not isinstance(row, models.Model) and getattr(row, "location", None):
        return row.location.business
    return getattr(row, "business", None)


def _number(n):
    return format(n.normalize(), "f") if isinstance(n, Decimal) else str(n)


def _with_unit(quantity, unit=""):
    if unit == "pcs" and quantity == 1:
        unit = "pc"
    elif unit in ("pack", "bag", "bottle", "box", "tin") and quantity != 1:
        unit += "es" if unit == "box" else "s"
    return f"{_number(quantity)} {unit}".strip()


def _method(row):
    method = getattr(row, "payment_method", None)
    if not method:
        return ""
    display = getattr(row, "get_payment_method_display", None)
    return display() if display else str(method).replace("_", " ").title()


def _stock_left(row, business):
    """Freeze the post-checkout balance in the event, before delayed delivery.

    A service has no shelf balance. Never replace an unknown balance with zero.
    """
    kind = type(row).__name__
    if kind == "LiquorSale":
        from inventory.services.liquor_stock import describe_stock

        if not row.product.track_inventory:
            return "Not tracked"
        return describe_stock(row.product, row.location)["text"]
    if kind in ("RetailSale", "ButcherySale"):
        return _with_unit(row.product.stock_quantity, row.product.unit)
    if kind == "ClothingSale":
        if row.variant_id:
            if row.variant.product_id != row.product_id:
                raise ValueError("Clothing variant does not belong to the product")
            return str(row.variant.quantity_in_stock)
        if row.barcode_unit_id:
            if row.barcode_unit.business_id != business.pk:
                raise ValueError("Barcode unit does not belong to the business")
            if not row.product_id:
                return "0 for this barcode"
            return str(
                type(row.barcode_unit)
                .objects.filter(
                    business=business,
                    product_id=row.product_id,
                    size=row.barcode_unit.size,
                    color=row.barcode_unit.color,
                    status="IN_STOCK",
                    is_active=True,
                )
                .count()
            )
        return str(row.product.quantity_in_stock)
    if kind in ("GrocerySale", "CementSale", "EnergyItemSale"):
        unit = getattr(row.product, "base_unit", "") or getattr(row.product, "unit", "")
        return _with_unit(row.product.quantity_in_stock, unit)
    if kind == "PharmacySale":
        from inventory.models_pharmacy import PharmacyBatch

        qty = (
            PharmacyBatch.objects.filter(
                models.Q(expiry_date__isnull=True) | models.Q(expiry_date__gte=timezone.localdate()),
                business=business,
                merch_product=row.batch.merch_product,
                is_archived=False,
                quantity__gt=0,
            ).aggregate(total=models.Sum("quantity"))["total"]
            or 0
        )
        return f"{qty} base units"
    if kind == "AccessoryStockLog":
        return str(row.product.total_stock)
    if kind == "Sale":
        from inventory.models import InventoryItem

        available = InventoryItem.objects.filter(
            business=business,
            current_location=row.location,
            product_id=row.item.product_id,
            is_active=True,
            status="IN_STOCK",
            sold_at__isnull=True,
        ).exclude(pk=row.item_id)
        return f"{available.count()} at this location"
    if kind in ("ElectronicsStockItem", "LaptopSerial"):
        scope = (
            {"catalog_product_id": row.catalog_product_id, "current_location": row.current_location}
            if kind == "ElectronicsStockItem"
            else {"product_id": row.product_id, "location": row.location}
        )
        count = type(row).objects.filter(business=business, is_active=True, status="IN_STOCK", **scope).count()
        return f"{count} at this location"
    if kind == "CarDealerVehicle":
        return "0 for this vehicle"
    if kind == "FarmLivestockEvent":
        return str(row.batch.count_current)
    if kind == "FarmLedgerEntry" and row.livestock_batch_id:
        if row.livestock_batch.business_id != business.pk:
            raise ValueError("Batch outside the farm")
        return str(row.livestock_batch.count_current)
    if kind in ("FarmLedgerEntry", "FarmCropSale"):
        sale = row if kind == "FarmCropSale" else getattr(row, "crop_sale", None)
        if sale and sale.business_id == business.pk and sale.crop.business_id == business.pk:
            return _with_unit(sale.crop.quantity_available, sale.crop.unit)

    return None


def _line(row, business):
    """Use the amounts at checkout. Never infer missing cost from today's inventory."""
    kind = type(row).__name__
    name, unit, identifier = "", "", ""
    qty = getattr(row, "quantity", 1)
    cost, amount = None, None
    method = _method(row)
    if kind in RECEIPTS or kind in ("GrocerySale", "CementSale", "EnergyItemSale"):
        product = row.batch.merch_product if kind == "PharmacySale" else row.product
        if getattr(product, "business_id", None) not in (None, business.pk):
            raise ValueError("Product outside the receipt business")
        name = product.name if product else ""
        if kind == "PharmacySale" and row.batch.business_id != business.pk:
            raise ValueError("Pharmacy batch outside the receipt business")
        amount = getattr(row, "total_amount", None)
        if amount is None:
            amount = row.total_price
        cost = getattr(row, "total_cost", None)
        if kind in ("RetailSale", "ButcherySale", "EnergyItemSale"):
            snapshot = row.unit_cost if kind == "EnergyItemSale" else row.cost_price_snapshot
            if snapshot is not None:
                cost = (qty * snapshot).quantize(Decimal("0.01"))
        if kind == "LiquorSale":
            from inventory import liquor_rules

            unit = liquor_rules.unit_label(row.unit, qty).lower()
            if row.is_credit:
                method = "Credit"
        elif kind == "PharmacySale":
            if row.sold_unit_qty:
                qty, unit = row.sold_unit_qty, row.sold_unit
            else:
                unit = "base units"
        elif kind == "ClothingSale" and (row.variant_id or row.barcode_unit_id):
            from inventory.services.clothing_sales import _label

            name = _label(product, row.variant, row.barcode_unit)
            if row.barcode_unit_id:
                identifier = row.barcode_unit.barcode
                if not product:
                    name = (
                        " ".join(
                            filter(
                                None,
                                (
                                    row.barcode_unit.brand,
                                    row.barcode_unit.category,
                                    row.barcode_unit.size,
                                    row.barcode_unit.color,
                                ),
                            )
                        )
                        or identifier
                    )
        else:
            unit = getattr(product, "unit", "") or getattr(product, "base_unit", "") or ""
        if kind == "RetailSale" and row.serials:
            identifier = ", ".join(row.serials) if isinstance(row.serials, list) else str(row.serials)
    elif kind == "AccessoryStockLog":
        from wallet.models import CashBankTransaction

        posting = CashBankTransaction.objects.filter(
            business=business,
            related_sale_reference__startswith=f"phones:accessory:{row.pk}:",
            direction="cash_in",
        ).first()
        if not posting:
            return None
        if row.product.business_id != business.pk:
            raise ValueError("Accessory outside the business")
        qty, name = abs(row.quantity), row.product.name
        amount, method = posting.amount, _method(posting)
        cost = row.unit_cost * qty if row.unit_cost is not None else None
    elif kind == "ElectronicsStockItem":
        if row.catalog_product.business_id not in (None, business.pk):
            raise ValueError("Computer outside the business")
        name, amount, cost = row.catalog_product.display_name, row.selling_price, row.order_price
        identifier = row.serial_number
    elif kind == "LaptopSerial":
        if row.product.business_id != business.pk:
            raise ValueError("Laptop outside the business")
        name, amount, cost = row.product.display_name, row.selling_price, row.order_price
        identifier = row.serial
    elif kind == "GymPayment":
        if row.plan_id and row.plan.business_id != business.pk:
            raise ValueError("Gym plan outside the business")
        name = row.plan.name if row.plan_id else "Gym membership"
        name += f" · {row.start_date:%d %b %Y} – {row.end_date:%d %b %Y}"
        amount = row.amount
    elif kind == "FarmLivestockEvent":
        name, qty = row.batch.name, row.count
        amount = row.revenue_impact_mwk or (row.unit_price_mwk * qty if row.unit_price_mwk else None)
    elif kind == "FarmLedgerEntry":
        name, amount, unit = row.description or "Farm sale", row.amount_mwk, row.unit
    elif kind == "FarmCropSale":
        if row.crop.business_id != business.pk:
            raise ValueError("Crop outside the farm")
        name, amount, unit = row.crop.name, row.total_mwk, row.crop.unit
    elif kind in ("FarmCashbook", "WeldingRevenue", "CarHireRevenue"):
        name, amount = row.description or row.get_category_display(), row.amount
    elif kind == "CarDealerVehicle":
        name, amount, cost = row.display_name, row.sale_price, row.landed_cost
    elif kind == "Trip":
        if row.vehicle.business_id != business.pk:
            raise ValueError("Hire vehicle outside the business")
        name, amount = f"Vehicle hire · {row.vehicle.name}", row.price_total
    elif kind == "WeldingJob":
        name, amount = row.product_description or row.job_number, row.final_price
    elif kind == "WeldingInvoice":
        name, amount = f"Invoice {row.invoice_number}", row.total
        method = "Part paid" if row.amount_paid < row.total else "Paid"
    elif kind == "ConsultancyPayment":
        if row.invoice.business_id != business.pk or row.invoice.is_void:
            return None
        name, amount = row.invoice.title or f"Service payment · invoice #{row.invoice_id}", row.amount
    elif kind == "MarketplaceOrder":
        if row.listing.business_id != business.pk:
            raise ValueError("Listing outside the seller business")
        name, amount = row.listing.title, row.total_amount
        method = "Online payment"
    elif kind == "MobileMoneyTransaction":
        # The top-up principal is not merchant revenue.
        name, amount = f"{row.get_network_display()} airtime commission", row.commission
    else:
        # The original phone / hardware sale, also used by the older task API.
        item = getattr(row, "item", None)
        if item:
            name = str(item.product)
            identifier = item.imei or item.sku or ""
            cost = item.order_price
        elif getattr(row, "batch", None):
            name = row.batch.merch_product.name
            cost = row.unit_cost * qty
        amount = getattr(row, "price", None) if item else getattr(row, "total_amount", None)
    if not isinstance(amount, (Decimal, int, float)):
        amount = None
    unit_price = getattr(row, "unit_price", None)
    if not isinstance(unit_price, (Decimal, int)) or not qty or unit_price * qty != amount:
        unit_price = None
    line_profit = amount - cost if cost is not None and cost > 0 and amount is not None else None
    return dict(
        stock_left=_stock_left(row, business),
        profit=line_profit,
        name=str(name or "Product"),
        quantity=_number(qty) if qty is not None else "",
        unit_price=unit_price,
        is_imei=kind == "Sale" and bool(row.item.imei),
        unit=unit or "",
        quantity_label=_with_unit(qty, unit) if qty is not None else "",
        amount=amount,
        cost=cost,
        method=method,
        identifier=identifier,
    )


def _payments(rows, business, total):
    from wallet.models import SalePayment

    refs = set()
    for row in rows:
        kind = type(row).__name__
        if kind in RECEIPTS:
            field, prefix = RECEIPTS[kind]
            if getattr(row, field):
                refs.add(f"{prefix}:{getattr(row, field)}")
        elif kind == "GymPayment" and row.receipt_ref:
            refs.add(f"gym:receipt:{row.receipt_ref}")
        elif kind in ("Sale", "ElectronicsStockItem"):
            refs.add(f"sale:{kind}:{row.pk}")

    parts = defaultdict(Decimal)
    for part in SalePayment.objects.filter(business=business, reference__in=refs, is_reversed=False):
        parts[part.get_method_display()] += part.amount
    if parts and sum(parts.values()) == total:
        return [{"label": label, "amount": str(amount)} for label, amount in parts.items()]
    if type(rows[0]).__name__ == "LiquorSale" and not rows[0].is_credit and not refs:
        row = rows[0]
        paid = (("Cash", row.cash_amount), ("Bank", row.bank_amount), ("Mobile money", row.mobile_money_amount))
        if sum(value or 0 for _, value in paid) == total:
            return [{"label": label, "amount": str(value)} for label, value in paid if value]
    return []


def receipt(row, business, basket=None):
    """Return one event key and payload, or None for a non-sale or secondary row."""
    kind = type(row).__name__
    rows = basket or [row]
    ref = ""
    if isinstance(row, models.Model) and not eligible(row):
        return None
    if kind in RECEIPTS:
        field, _ = RECEIPTS[kind]
        ref = getattr(row, field)
        if ref:
            qs = type(row)._default_manager.filter(business=business, **{field: ref}).order_by("pk")
            # An earlier voided line cannot own the receipt.
            fields = {field.name for field in type(row)._meta.fields}
            for flag in ("is_void", "is_voided", "is_deleted", "is_rolled_back", "is_reversed", "is_free"):
                if flag in fields:
                    qs = qs.filter(**{flag: False})
            if kind == "LiquorSale":
                qs = qs.filter(sale_type__in=COMPLETION[kind][1])
            if qs.filter(pk__lt=row.pk).exists():
                return None
            relation = "batch__merch_product" if kind == "PharmacySale" else "product"
            rows = [line for line in qs.select_related(relation) if eligible(line)]
    if not rows or (basket and any(business_for(r) != business for r in rows)):
        return None

    lines = [_line(r, business) for r in rows]
    if not all(lines):
        return None
    known_total = all(line["amount"] is not None for line in lines)
    total = sum((line["amount"] for line in lines), Decimal(0)) if known_total else None
    if total is not None and total <= 0:
        return None
    cost = profit = margin = None
    if all(line["cost"] is not None and line["cost"] > 0 for line in lines):
        cost = sum(line["cost"] for line in lines)
        if total:
            profit = total - cost
            margin = (100 * profit / total).quantize(Decimal("0.01"))

    payments = _payments(rows, business, total)
    method = " + ".join(p["label"] for p in payments) or lines[0]["method"] or "Not recorded"
    seller = next(
        (
            getattr(row, field, None)
            for field in ("sold_by", "agent", "created_by", "paid_by", "by_user")
            if getattr(row, field, None)
        ),
        None,
    )
    agent = (seller.get_full_name() or seller.username) if seller else "Not recorded"
    location = getattr(row, "location", None) or getattr(row, "current_location", None)
    when = next(
        (
            getattr(row, f)
            for f in ("sold_at", "paid_at", "delivered_at", "created_at")
            if isinstance(getattr(row, f, None), datetime)
        ),
        timezone.now(),
    )
    if timezone.is_aware(when):
        when = timezone.localtime(when)

    key = f"SALE:{business.pk}:{kind}:{row.id}"
    if kind in ("ElectronicsStockItem", "CarDealerVehicle") and row.sold_at:
        key += f":{row.sold_at.isoformat()}"
    if kind == "WeldingInvoice" and row.job_id:
        key = f"SALE:{business.pk}:WeldingJob:{row.job_id}"
    first = lines[0]
    title = first["name"] + (f" + {len(lines) - 1} more" if len(lines) > 1 else "")
    if len(lines) > 1 and all(
        line["name"] == first["name"] and line["unit"] == first["unit"] and line["quantity"] for line in lines
    ):
        title = first["name"]
        quantity = _number(sum(Decimal(line["quantity"]) for line in lines))
    else:
        quantity = first["quantity"]
    return key, {
        "sale_ref": ref or f"#{row.id}",
        "business_name": business.name,
        "vertical": business.get_business_kind_display(),
        "currency": business.currency or "MWK",
        "product_name": title,
        "items_summary": title,
        "lines": lines,
        "imei": first["identifier"] if kind == "Sale" else "",
        "sku": first["identifier"],
        "quantity": quantity,
        "payment_method": method,
        "payments": payments,
        "total": str(total) if total is not None else None,
        "revenue": str(total) if total is not None else None,
        "cost": str(cost) if cost is not None else None,
        "profit": str(profit) if profit is not None else None,
        "profit_margin": str(margin) if margin is not None else None,
        "time": when,
        "time_label": when.strftime("%d %b %Y · %H:%M"),
        "agent_name": agent,
        "cashier_name": agent,
        "location_name": location.name if location else "",
        "sale_url": None,
    }
