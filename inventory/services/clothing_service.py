# inventory/services/clothing_service.py
"""
Service layer for CLOTHING vertical operations.
Enforces:
- Atomic transactions with select_for_update
- Multi-tenant scoping (business + location)
- Vertical gating
- Concurrency safety
- Clear validation errors
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional, Dict, Any, List
from django.db import models, transaction
from django.core.exceptions import ValidationError
from django.utils import timezone

from inventory.models import MerchProduct
from inventory.models_verticals import (
    ClothingSale,
    ClothingProductLog,
    ClothingProductAction,
    PaymentMethod,
    ClothingVariant,
)
from inventory.business_kinds import BusinessKind
from inventory.clothing_config import (
    CLOTHING_CATEGORIES,
    generate_internal_sku,
    generate_variant_sku,
    get_item_type_for_category,
)


# ============================================================================
# STOCK-IN SERVICE
# ============================================================================


@transaction.atomic
def stock_in_clothing(
    business,
    user,
    *,
    category: str,
    name: str,
    quantity: int,
    cost_price: Decimal,
    selling_price: Optional[Decimal] = None,
    brand: Optional[str] = None,
    size: Optional[str] = None,
    color: Optional[str] = None,
    barcode: Optional[str] = None,
    location=None,
    has_sizes: bool = False,
    has_colors: bool = False,
) -> Dict[str, Any]:
    """
    Stock in clothing product with atomic transaction and concurrency safety.

    Args:
        business: Business instance
        user: User performing the action
        category: Category value (e.g., "sneaker")
        name: Product name
        quantity: Quantity to add
        cost_price: Cost price per unit
        selling_price: Selling price per unit (optional)
        brand: Brand name (optional)
        size: Size (optional, for simple products without variants)
        color: Color (optional, for simple products without variants)
        barcode: Barcode (optional)
        location: Location instance (optional)
        has_sizes: Enable size variants
        has_colors: Enable color variants

    Returns:
        Dict with {ok: True, product: MerchProduct, created: bool, message: str}

    Raises:
        ValidationError: On validation failures
    """
    # Validate business kind
    if not hasattr(business, "kind") or business.kind != BusinessKind.CLOTHING:
        raise ValidationError("This business is not a clothing business")

    # Validate inputs
    if quantity < 0:
        raise ValidationError("Quantity cannot be negative")

    if cost_price < Decimal("0"):
        raise ValidationError("Cost price cannot be negative")

    if selling_price and selling_price < Decimal("0"):
        raise ValidationError("Selling price cannot be negative")

    # Determine item type from category
    item_type = get_item_type_for_category(category)

    # Build product name (include brand if provided)
    if brand:
        full_name = f"{brand} {name}".strip()
    else:
        full_name = name.strip()

    # If using variants, don't include size/color in name
    # If not using variants, include size/color in name for uniqueness
    if not has_sizes and not has_colors:
        name_parts = [full_name]
        if size:
            name_parts.append(f"Size {size}")
        if color:
            name_parts.append(color)
        full_name = " - ".join(name_parts)

    # Use select_for_update to prevent race conditions
    try:
        product = MerchProduct.objects.select_for_update().get(
            business=business,
            name=full_name,
            kind=BusinessKind.CLOTHING,
        )
        created = False

        # Re-average cost over what is on hand (was overwritten)
        on_hand = (product.quantity_in_stock or 0) + (ClothingVariant.objects.filter(product=product).aggregate(
            t=models.Sum("quantity_in_stock"))["t"] or 0)
        if cost_price is not None:
            old_cost = Decimal(product.cost_price or 0)
            product.cost_price = Decimal(cost_price) if on_hand <= 0 or not old_cost else (
                (on_hand * old_cost + quantity * Decimal(cost_price)) / (on_hand + quantity)).quantize(Decimal("0.01"))

        # Update existing product
        if not has_sizes and not has_colors:
            # Simple product: update stock directly
            product.quantity_in_stock += quantity

        # Update prices
        if selling_price:
            product.selling_price = selling_price

        # Update barcode if provided
        if barcode:
            product.barcode = barcode

        product.save(update_fields=["quantity_in_stock", "cost_price", "selling_price", "barcode"])

    except MerchProduct.DoesNotExist:
        # Create new product
        created = True

        # Generate internal SKU
        # Get next sequence number for this business + category
        existing_count = MerchProduct.objects.filter(
            business=business, kind=BusinessKind.CLOTHING, category=category
        ).count()

        internal_sku = generate_internal_sku(
            business_id=business.id, category=category, brand=brand, sequence=existing_count + 1
        )

        product = MerchProduct.objects.create(
            business=business,
            name=full_name,
            kind=BusinessKind.CLOTHING,
            category=category,
            item_type=item_type,
            brand=brand or "",
            internal_sku=internal_sku,
            barcode=barcode or "",
            size=size or "" if not has_sizes else "",
            color=color or "" if not has_colors else "",
            quantity_in_stock=quantity if not (has_sizes or has_colors) else 0,
            cost_price=cost_price,
            selling_price=selling_price,
            has_sizes=has_sizes,
            has_colors=has_colors,
            is_active=True,
            track_inventory=True,
        )

    # If using variants, create/update variant
    if has_sizes or has_colors:
        variant_size = size or ""
        variant_color = color or ""

        try:
            variant = ClothingVariant.objects.select_for_update().get(
                product=product,
                size=variant_size,
                color=variant_color,
            )
            variant.quantity_in_stock += quantity
            variant.save(update_fields=["quantity_in_stock"])
            variant_created = False

        except ClothingVariant.DoesNotExist:
            # Generate variant SKU
            variant_sku = generate_variant_sku(base_sku=product.internal_sku, size=variant_size, color=variant_color)

            variant = ClothingVariant.objects.create(
                product=product,
                size=variant_size,
                color=variant_color,
                variant_sku=variant_sku,
                quantity_in_stock=quantity,
                is_active=True,
            )
            variant_created = True

    # Log the action
    ClothingProductLog.objects.create(
        product=product,
        action=ClothingProductAction.STOCK_IN,
        changes={
            "quantity_added": quantity,
            "cost_price": str(cost_price),
            "selling_price": str(selling_price) if selling_price else None,
            "new_stock": product.quantity_in_stock if not (has_sizes or has_colors) else None,
            "variant_size": size if (has_sizes or has_colors) else None,
            "variant_color": color if (has_sizes or has_colors) else None,
        },
        performed_by=user,
    )

    message = f"✅ Stock added: {quantity} × {full_name}"
    if has_sizes or has_colors:
        variant_desc = []
        if size:
            variant_desc.append(f"Size {size}")
        if color:
            variant_desc.append(color)
        message += f" ({', '.join(variant_desc)})"

    return {
        "ok": True,
        "product": product,
        "created": created,
        "message": message,
    }


# ============================================================================
# SELL SERVICE
# ============================================================================


@transaction.atomic
def sell_clothing(
    business,
    user,
    *,
    product_id: int,
    quantity: int,
    selling_price: Optional[Decimal] = None,
    payment_method: str = PaymentMethod.CASH,
    notes: str = "",
    location=None,
    variant_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Sell a product or one of its sizes/colours (delegates to the shared
    clothing sales service: locking, receipt, payments, returns)."""
    from inventory.services import clothing_sales

    line = {"variant_id": variant_id} if variant_id else {"product_id": product_id}
    line.update({"quantity": quantity, "unit_price": selling_price})
    r = clothing_sales.sell(business=business, user=user, lines=[line], payment_method=payment_method or "cash",
                            notes=notes)
    sale = ClothingSale.objects.filter(business=business, receipt_ref=r["receipt_ref"]).first()
    return {"ok": True, "sale": sale, "receipt_ref": r["receipt_ref"],
            "message": f"Sold {quantity} x {sale.product.name if sale and sale.product else 'item'} "
                       f"for MWK {r['total']:,.0f}",
            "remaining_stock": sale.product.quantity_in_stock if sale and sale.product and not variant_id else None}


def get_top_sellers(business, location=None, days: int = 7, limit: int = 10) -> List[Dict]:
    """
    Get top selling products for the period.

    Returns:
        List of dicts with {product, total_sold, revenue}
    """
    from django.db.models import Sum, Count
    from datetime import timedelta

    since = timezone.now() - timedelta(days=days)

    sales_qs = ClothingSale.objects.filter(
        business=business,
        sold_at__gte=since,
    )

    # Location scoping (if ClothingSale has location field)
    if location and hasattr(ClothingSale, "location"):
        sales_qs = sales_qs.filter(location=location)

    top_products = (
        sales_qs.values("product")
        .annotate(
            total_sold=Sum("quantity"),
            revenue=Sum("total_price"),
            sales_count=Count("id"),
        )
        .order_by("-total_sold")[:limit]
    )

    # Enrich with product details
    result = []
    for item in top_products:
        try:
            product = MerchProduct.objects.get(id=item["product"])
            result.append(
                {
                    "product": product,
                    "total_sold": item["total_sold"],
                    "revenue": item["revenue"],
                    "sales_count": item["sales_count"],
                }
            )
        except MerchProduct.DoesNotExist:
            continue

    return result


def get_slow_movers(business, location=None, days: int = 30, limit: int = 10) -> List[MerchProduct]:
    """
    Get products with stock but no sales in the period.

    Returns:
        List of MerchProduct instances
    """
    from datetime import timedelta

    since = timezone.now() - timedelta(days=days)

    # Products with stock
    products_with_stock = MerchProduct.objects.filter(
        business=business,
        kind=BusinessKind.CLOTHING,
        is_active=True,
        is_archived=False,
        quantity_in_stock__gt=0,
    )

    # Products that have been sold in the period
    sold_product_ids = (
        ClothingSale.objects.filter(
            business=business,
            sold_at__gte=since,
        )
        .values_list("product_id", flat=True)
        .distinct()
    )

    # Slow movers = products with stock but not in sold list
    slow_movers = products_with_stock.exclude(id__in=sold_product_ids).order_by("-quantity_in_stock")[:limit]

    return list(slow_movers)


def get_low_stock_products(business, location=None, threshold: int = 3, limit: int = 20) -> List[MerchProduct]:
    """
    Get products with stock below threshold.

    Returns:
        List of MerchProduct instances
    """
    products = MerchProduct.objects.filter(
        business=business,
        kind=BusinessKind.CLOTHING,
        is_active=True,
        is_archived=False,
        quantity_in_stock__gt=0,
        quantity_in_stock__lte=threshold,
    ).order_by("quantity_in_stock")[:limit]

    return list(products)


__all__ = [
    "stock_in_clothing",
    "sell_clothing",
    "get_top_sellers",
    "get_slow_movers",
    "get_low_stock_products",
]


# ============================================================================
# STEP-BY-STEP STOCK-IN (pick item -> style + sizes -> price)
# ============================================================================


@transaction.atomic
def stock_in_style(
    business,
    user,
    *,
    category: str,
    style: str,
    sizes: Dict[str, Any],
    selling_price,
    cost_price=None,
    brand: str = "",
    color: str = "",
) -> Dict[str, Any]:
    """Save one style in several sizes at once, e.g. 3 x 30 and 5 x 32 Skinny Jeans.

    Sizes become size variants of one product named "<brand> <style>". Every
    quantity goes through clothing_sales.receive (row lock, cost re-averaged, stock
    movement logged). A blank cost stays unknown (never saved as 0). An existing
    product sold without sizes is never converted: the merchant is told to restock it.
    `sizes` maps size -> quantity; the key "" means one size / no size.
    """
    from inventory.clothing_config import get_category_display
    from inventory.services import clothing_sales

    if not hasattr(business, "kind") or business.kind != BusinessKind.CLOTHING:
        raise ValidationError("This business is not a clothing business")
    if category not in {c[0] for c in CLOTHING_CATEGORIES}:
        raise ValidationError("Choose what you are stocking.")

    style = " ".join((style or "").split())[:80] or get_category_display(category)
    brand = " ".join((brand or "").split())[:60]
    color = " ".join((color or "").split())[:50]

    counts: Dict[str, int] = {}
    for size, raw in (sizes or {}).items():
        raw = str(raw or "").strip()
        if raw in ("", "0"):
            continue
        counts[str(size).strip()[:20]] = clothing_sales._qty(raw, f"Size {size}" if size else style)
    if not counts:
        raise ValidationError("Add at least one item: tap + on a size.")

    def money(value, label, required):
        text = str(value if value is not None else "").replace(",", "").strip()
        if not text:
            if required:
                raise ValidationError(f"Enter the {label}.")
            return None
        try:
            amount = Decimal(text)
        except Exception:
            raise ValidationError(f"Enter a valid {label}.")
        if not amount.is_finite() or amount < 0 or (required and amount == 0):
            raise ValidationError(f"Enter a valid {label}.")
        return amount.quantize(Decimal("0.01"))

    selling = money(selling_price, "selling price", True)
    cost = money(cost_price, "cost price", False)

    name = f"{brand} {style}".strip() if brand and not style.lower().startswith(brand.lower()) else style
    name = name[:160]
    sized = any(counts) or bool(color)

    product = MerchProduct.objects.select_for_update().filter(
        business=business, name__iexact=name, kind=BusinessKind.CLOTHING).first()
    created = product is None
    if product is not None:
        has_variants = ClothingVariant.objects.filter(product=product, is_active=True).exists()
        if sized and not has_variants and (product.quantity_in_stock or 0) > 0:
            raise ValidationError(
                f"{product.name} is already in stock without sizes. Restock it on the Stock In page, "
                "or add a brand so these are saved separately.")
        if product.is_archived:
            raise ValidationError(f"{product.name} is archived. Restore it before adding stock.")
    else:
        existing = MerchProduct.objects.filter(business=business, kind=BusinessKind.CLOTHING,
                                               category=category).count()
        product = MerchProduct.objects.create(
            business=business, name=name, kind=BusinessKind.CLOTHING, category=category,
            item_type=get_item_type_for_category(category), brand=brand,
            internal_sku=generate_internal_sku(business_id=business.id, category=category, brand=brand or None,
                                               sequence=existing + 1),
            has_sizes=any(counts), has_colors=bool(color), quantity_in_stock=0,
            cost_price=None, selling_price=selling, is_active=True, track_inventory=True,
        )
        has_variants = False

    use_variants = sized and (has_variants or created or not (product.quantity_in_stock or 0))
    added = 0
    for size, qty in counts.items():
        if use_variants:
            variant, _ = ClothingVariant.objects.get_or_create(
                product=product, size=size, color=color,
                defaults={"variant_sku": generate_variant_sku(product.internal_sku, size or None, color or None),
                          "is_active": True})
            if not variant.is_active:
                variant.is_active = True
                variant.save(update_fields=["is_active", "updated_at"])
            res = clothing_sales.receive(business=business, variant_id=variant.pk, quantity=qty,
                                         unit_cost=cost, user=user)
        else:
            res = clothing_sales.receive(business=business, product_id=product.pk, quantity=qty,
                                         unit_cost=cost, user=user)
        added += res["added"]

    updates = {"selling_price": selling}
    if use_variants and not (product.has_sizes or product.has_colors):
        updates.update(has_sizes=any(counts), has_colors=bool(color))
    MerchProduct.objects.filter(pk=product.pk).update(**updates)
    product.refresh_from_db()
    return {"ok": True, "product": product, "created": created, "added": added,
            "sizes": counts, "message": f"Added {added} × {product.name}."}


# ============================================================================
# CREATE ONCE, STOCK MANY VARIANTS (owner brief 2026-12-18, scanner + variants)
# ============================================================================


def _clean_code(raw) -> str:
    """A barcode / SKU as typed or scanned: kept as text so leading zeros survive."""
    return "".join(str(raw or "").split())[:64]


@transaction.atomic
def stock_in_variants(
    business,
    user,
    *,
    rows: List[Dict[str, Any]],
    selling_price=None,
    cost_price=None,
    product_id=None,
    category: str = "",
    style: str = "",
    brand: str = "",
    batch_id: str = "",
    location=None,
) -> Dict[str, Any]:
    """Stock one product in many colour / size rows in a single all-or-nothing save.

    rows: [{"color", "size", "qty", "price"?, "cost"?, "barcode"?, "barcodes"?}] — price/cost override the shared
    ones for that row only. Restock: pass product_id (the existing parent); new colours and sizes are
    added to it, existing variants get more stock. Everything goes through clothing_sales.receive (row
    lock, cost re-averaged, movement logged). `batch_id` makes a double-tap / retry save nothing twice.
    """
    from inventory.clothing_config import get_category_display
    from inventory.services import clothing_sales
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models import Location
    from tenants.models import Business
    from django.db import IntegrityError

    if not hasattr(business, "kind") or business.kind != BusinessKind.CLOTHING:
        raise ValidationError("This business is not a clothing business")

    # Serialize guided barcode assignments for this business, not across merchants.
    Business.objects.select_for_update().get(pk=business.pk)
    batch_id = str(batch_id or "")[:64]
    if batch_id and ClothingProductLog.objects.filter(
            product__business=business, changes__batch_id=batch_id).exists():
        raise ValidationError("This stock was already saved (the button was pressed twice). Nothing was added again.")

    def money(value, label, required=False):
        text = str(value if value is not None else "").replace(",", "").strip()
        if not text:
            if required:
                raise ValidationError(f"Enter the {label}.")
            return None
        try:
            amount = Decimal(text)
        except Exception:
            raise ValidationError(f"Enter a valid {label}.")
        if not amount.is_finite() or amount < 0 or (label.startswith("selling") and amount == 0):
            raise ValidationError(f"Enter a valid {label}.")
        return amount.quantize(Decimal("0.01"))

    shared_sell = money(selling_price, "selling price")
    shared_cost = money(cost_price, "cost price")

    # ---- validate every row before writing anything
    clean, seen, seen_codes = [], set(), set()
    for i, row in enumerate(rows or [], start=1):
        color = " ".join(str(row.get("color") or "").split())[:50]
        size = " ".join(str(row.get("size") or "").split())[:20]
        raw_qty = str(row.get("qty") or "").strip()
        if raw_qty in ("", "0") and not (color or size):
            continue
        label = " ".join(x for x in (color, f"size {size}" if size else "") if x) or f"Row {i}"
        qty = clothing_sales._qty(raw_qty or "0", label) if raw_qty not in ("", "0") else 0
        key = (size.lower(), color.lower())
        if key in seen:
            raise ValidationError(f"{label} is listed twice. Put it on one row.")
        seen.add(key)
        price = money(row.get("price"), f"selling price for {label}")
        cost = money(row.get("cost"), f"cost for {label}")
        if price is None and shared_sell is None:
            raise ValidationError(f"Enter a selling price (for all, or for {label}).")
        raw_codes = row.get("barcodes") or []
        if not isinstance(raw_codes, list) or len(raw_codes) > 100:
            raise ValidationError("Scan at most 100 individual barcodes at a time.")
        if any(not isinstance(code, str) or not 3 <= len(code.strip()) <= 64 for code in raw_codes):
            raise ValidationError(f"Enter valid barcodes for {label} (3–64 characters).")
        codes = [_clean_code(code).upper() for code in raw_codes]
        code = _clean_code(row.get("barcode"))
        if codes and code:
            raise ValidationError(f"Use either individual labels or one product barcode for {label}.")
        for value in codes or ([code] if code else []):
            if value.casefold() in seen_codes:
                raise ValidationError(f"Barcode {value} is already in this delivery. Scan each label only once.")
            seen_codes.add(value.casefold())
        clean.append({"color": color, "size": size, "qty": qty, "price": price, "cost": cost,
                      "barcode": code, "barcodes": codes, "label": label})
    if not any(r["qty"] for r in clean):
        raise ValidationError("Add at least one item.")

    # ---- the parent product: found once, never duplicated
    if product_id:
        product = MerchProduct.objects.select_for_update().filter(
            pk=product_id, business=business, kind=BusinessKind.CLOTHING).first()
        if product is None:
            raise ValidationError("That product was not found.")
        if product.is_archived:
            raise ValidationError(f"{product.name} is archived. Restore it before adding stock.")
        created = False
        if (product.quantity_in_stock or 0) > 0 and not ClothingVariant.objects.filter(product=product).exists() \
                and any(r["color"] or r["size"] for r in clean):
            raise ValidationError(f"{product.name} has {product.quantity_in_stock} in stock without sizes or colours. "
                                  "Restock it as one item, or sell those first.")
    else:
        if category not in {c[0] for c in CLOTHING_CATEGORIES}:
            raise ValidationError("Choose what you are stocking.")
        style = " ".join((style or "").split())[:80] or get_category_display(category)
        brand = " ".join((brand or "").split())[:60]
        name = (f"{brand} {style}".strip() if brand and not style.lower().startswith(brand.lower()) else style)[:160]
        product = MerchProduct.objects.select_for_update().filter(
            business=business, kind=BusinessKind.CLOTHING, name__iexact=name).first()
        created = product is None
        if product is not None:
            # Same name = same product: restock it (never a second "Leather boots").
            return stock_in_variants(business, user, rows=rows, selling_price=selling_price, cost_price=cost_price,
                                     product_id=product.pk, batch_id=batch_id, location=location)
        existing = MerchProduct.objects.filter(business=business, kind=BusinessKind.CLOTHING,
                                               category=category).count()
        product = MerchProduct.objects.create(
            business=business, name=name, kind=BusinessKind.CLOTHING, category=category,
            item_type=get_item_type_for_category(category), brand=brand,
            internal_sku=generate_internal_sku(business_id=business.id, category=category, brand=brand or None,
                                               sequence=existing + 1),
            has_sizes=any(r["size"] for r in clean), has_colors=any(r["color"] for r in clean),
            quantity_in_stock=0, cost_price=None, selling_price=shared_sell, is_active=True, track_inventory=True,
        )

    # Jerseys with labels are individually tracked. A legacy one-code request
    # is accepted only for one physical piece; a barcode never represents four jerseys.
    for r in clean:
        if product.category == "jersey" and r["barcode"]:
            r["barcodes"] = [r["barcode"].upper()]
            r["barcode"] = ""
        if r["barcodes"]:
            if product.category != "jersey":
                raise ValidationError("Individual labels in this form are supported for jerseys.")
            if len(r["barcodes"]) != r["qty"]:
                raise ValidationError(f"{r['label']}: scan {r['qty']} distinct labels, one per jersey.")
            if any(len(code) < 3 for code in r["barcodes"]):
                raise ValidationError("Each jersey barcode must contain at least 3 characters.")
            if r["cost"] is None and shared_cost is None:
                raise ValidationError("Enter the purchase cost for individually labelled jerseys.")
            if location is None:
                location = (Location.objects.filter(business=business, is_default=True).first()
                            or Location.objects.filter(business=business).first())
            if location is None or location.business_id != business.pk:
                raise ValidationError("Select a store location before scanning individual labels.")
            if (product.quantity_in_stock or 0) > 0:
                raise ValidationError("Sell or allocate the existing unlabelled stock to sizes before adding individually tagged jerseys.")
            for code in r["barcodes"]:
                if (ClothingBarcodeUnit.objects.filter(business=business, barcode__iexact=code).exists()
                    or ClothingVariant.objects.filter(product__business=business).filter(
                        models.Q(barcode__iexact=code) | models.Q(variant_sku__iexact=code)).exists()
                    or MerchProduct.objects.filter(business=business, kind=BusinessKind.CLOTHING).filter(
                        models.Q(barcode__iexact=code) | models.Q(sku__iexact=code) | models.Q(internal_sku__iexact=code)).exists()):
                    raise ValidationError(f"Barcode {code} already belongs to an item in this business.")
        elif r["barcode"]:
            code = r["barcode"]
            other_variants = ClothingVariant.objects.filter(product__business=business, barcode__iexact=code).exclude(
                product=product, size__iexact=r["size"], color__iexact=r["color"])
            if (other_variants.exists() or ClothingBarcodeUnit.objects.filter(business=business, barcode__iexact=code).exists()
                or MerchProduct.objects.filter(business=business, kind=BusinessKind.CLOTHING, barcode__iexact=code).exclude(pk=product.pk).exists()):
                raise ValidationError(f"Barcode {code} already belongs to another item or variant.")

    if shared_sell is not None:
        product.selling_price = shared_sell
    flags = {"has_sizes": product.has_sizes or any(r["size"] for r in clean),
             "has_colors": product.has_colors or any(r["color"] for r in clean)}
    MerchProduct.objects.filter(pk=product.pk).update(selling_price=product.selling_price, **flags)

    use_variants = any(r["color"] or r["size"] for r in clean) or \
        ClothingVariant.objects.filter(product=product, is_active=True).exists()
    added, lines = 0, []
    for r in clean:
        unit_cost = r["cost"] if r["cost"] is not None else shared_cost
        if r["barcodes"]:
            # The existing tracked-unit sale path consumes these one at a time;
            # don't also add them to common-stock / variant quantities.
            try:
                with transaction.atomic():
                    for code in r["barcodes"]:
                        ClothingBarcodeUnit.objects.create(
                            business=business, location=location, product=product, barcode=code,
                            category=product.category, subcategory=product.name[:50],
                            size=r["size"], color=r["color"], brand=product.brand or "",
                            cost_price=unit_cost, selling_price=r["price"] if r["price"] is not None else shared_sell,
                            status="IN_STOCK", created_by=user if getattr(user, "pk", None) else None,
                        )
            except IntegrityError:
                raise ValidationError("One of the jersey barcodes was already saved. Nothing was added.")
        elif use_variants:
            variant = ClothingVariant.objects.select_for_update().filter(
                product=product, size__iexact=r["size"], color__iexact=r["color"]).first()
            if variant is None:
                variant = ClothingVariant.objects.create(
                    product=product, size=r["size"], color=r["color"], is_active=True,
                    variant_sku=generate_variant_sku(product.internal_sku, r["size"] or None, r["color"] or None))
            changed = []
            if not variant.is_active:
                variant.is_active = True
                changed.append("is_active")
            if r["price"] is not None and r["price"] != product.selling_price:
                variant.selling_price_override = r["price"]
                changed.append("selling_price_override")
            elif r["price"] is not None and variant.selling_price_override is not None:
                variant.selling_price_override = None  # back to the shared price
                changed.append("selling_price_override")
            if r["cost"] is not None and r["qty"]:
                # A row's own cost is that variant's cost (averaged with what it already holds).
                old = variant.cost_price_override if variant.cost_price_override is not None else r["cost"]
                held = variant.quantity_in_stock or 0
                variant.cost_price_override = ((held * old + r["qty"] * r["cost"]) / (held + r["qty"])).quantize(
                    Decimal("0.01"))
                changed.append("cost_price_override")
            if r["barcode"]:
                variant.barcode = r["barcode"]
                changed.append("barcode")
            if changed:
                variant.save(update_fields=changed + ["updated_at"])
            if r["qty"]:
                clothing_sales.receive(business=business, variant_id=variant.pk, quantity=r["qty"],
                                       unit_cost=unit_cost, user=user)
        else:
            if r["barcode"] and not product.barcode:
                MerchProduct.objects.filter(pk=product.pk).update(barcode=r["barcode"])
            if r["qty"]:
                clothing_sales.receive(business=business, product_id=product.pk, quantity=r["qty"],
                                       unit_cost=unit_cost, user=user)
        added += r["qty"]
        lines.append({"label": r["label"], "qty": r["qty"], "barcodes": r["barcodes"]})

    ClothingProductLog.objects.create(
        product=product, action=ClothingProductAction.STOCK_IN,
        changes={"batch_id": batch_id or None, "rows": lines, "added": added, "created": created},
        performed_by=user if getattr(user, "pk", None) else None)
    product.refresh_from_db()
    return {"ok": True, "product": product, "created": created, "added": added, "lines": lines, "clean_rows": clean,
            "message": f"Added {added} × {product.name}" + (f" in {len(lines)} variants." if len(lines) > 1 else ".")}


def product_variants_snapshot(business, product_id) -> Dict[str, Any]:
    """An existing product and its variants with current stock, for restocking."""
    product = MerchProduct.objects.filter(pk=product_id, business=business, kind=BusinessKind.CLOTHING,
                                          is_archived=False).first()
    if product is None:
        raise ValidationError("That product was not found.")
    variants = list(ClothingVariant.objects.filter(product=product, is_active=True).order_by("color", "size"))
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    tracked_count = ClothingBarcodeUnit.objects.filter(product=product, business=business, status="IN_STOCK", is_active=True).count()
    return {
        "id": product.pk, "name": product.name, "category": product.category, "brand": product.brand or "",
        "selling_price": str(product.selling_price or ""), "cost_price": str(product.cost_price or ""),
        "barcode": product.barcode or "", "in_stock": int(product.quantity_in_stock or 0) + sum(
            v.quantity_in_stock for v in variants) + tracked_count,
        "variants": [{"id": v.pk, "color": v.color, "size": v.size, "in_stock": v.quantity_in_stock,
                      "price": str(v.selling_price_override) if v.selling_price_override is not None else "",
                      "barcode": getattr(v, "barcode", "") or "", "sku": v.variant_sku} for v in variants],
    }
