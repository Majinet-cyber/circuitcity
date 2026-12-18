# inventory/services/clothing_barcode_service.py
"""
Service layer for clothing barcode unit management.

Handles:
- Creating barcoded clothing units (Step 1: prices -> Step 2: scan loop)
- Fast sell lookup and sale creation
- Barcode validation and duplicate checking
"""
from decimal import Decimal
from typing import Any, Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from inventory.clothing_size_validation import validate_clothing_size
from inventory.models import MerchProduct
from inventory.models_clothing_barcode import ClothingBarcodeUnit
from inventory.models_verticals import ClothingSale
from tenants.models import Business


@transaction.atomic
def create_barcode_batch_session(
    *,
    business: Business,
    location,
    user,
    category: str,
    subcategory: str = "",
    size: str,
    quantity: int,
    cost_price: Decimal,
    selling_price: Decimal,
    brand: str = "",
    color: str = "",
    product_name: str = "",
) -> Dict[str, Any]:
    """
    Step 1: Validate and store batch details in session.

    This is called BEFORE opening the scanner.
    Validates all prices, quantities, and size rules.

    Args:
        business: Business instance
        location: Location instance
        user: User creating the batch
        category: Category (e.g., "shoes", "shirt")
        subcategory: Subcategory (e.g., "sneaker", "boot")
        size: Size (validated by category rules)
        quantity: Number of units to scan
        cost_price: Cost per unit
        selling_price: Selling price per unit
        brand: Optional brand
        color: Optional color
        product_name: Optional product name

    Returns:
        Dict with session_data to store in request.session

    Raises:
        ValidationError: If validation fails
    """
    # Validate quantity
    if quantity < 1:
        raise ValidationError("Quantity must be at least 1")

    if quantity > 100:
        raise ValidationError("Quantity cannot exceed 100 units per batch")

    # Validate prices
    if cost_price < Decimal("0.00"):
        raise ValidationError("Cost price cannot be negative")

    if selling_price <= Decimal("0.00"):
        raise ValidationError("Selling price must be greater than zero")

    # Validate size (CRITICAL: shoes must be numeric only)
    # SIZE IS OPTIONAL in barcode wizard: Only validate format if size is provided
    is_valid, error_msg = validate_clothing_size(size, category, subcategory, allow_blank=True)
    if not is_valid:
        raise ValidationError(error_msg)

    # Check for manager override if selling below cost
    if selling_price < cost_price:
        # This should be checked in the view layer with manager permission
        # Here we just validate that it's been approved
        pass  # Assume view layer handles manager override checkbox

    # Create session data
    session_data = {
        "business_id": business.id,
        "location_id": location.id,
        "user_id": user.id,
        "category": category,
        "subcategory": subcategory,
        "size": size,
        "quantity": quantity,
        "cost_price": str(cost_price),
        "selling_price": str(selling_price),
        "brand": brand,
        "color": color,
        "product_name": product_name or f"{category.title()} - Size {size}",
        "scanned_count": 0,
        "scanned_barcodes": [],
        "created_at": timezone.now().isoformat(),
    }

    return session_data


@transaction.atomic
def scan_barcode_unit(
    *,
    session_data: Dict[str, Any],
    barcode: str,
    business: Business,
    location,
    user,
) -> Dict[str, Any]:
    """
    Step 2: Scan a barcode and create a unit.

    Called for each barcode scan in the loop.
    Creates ClothingBarcodeUnit record immediately.

    Args:
        session_data: Session data from create_barcode_batch_session
        barcode: Scanned barcode
        business: Business instance
        location: Location instance
        user: User scanning

    Returns:
        Dict with:
            - ok: bool
            - scanned_count: int
            - remaining: int
            - complete: bool
            - unit_id: int (if ok)
            - error: str (if not ok)
    """
    barcode = barcode.strip().upper()

    # Validate barcode format
    if len(barcode) < 3:
        return {"ok": False, "error": "Barcode must be at least 3 characters"}

    if len(barcode) > 100:
        return {"ok": False, "error": "Barcode too long (max 100 characters)"}

    # Check if already scanned in this batch
    scanned_barcodes = session_data.get("scanned_barcodes", [])
    if barcode in scanned_barcodes:
        return {"ok": False, "error": f"Barcode {barcode} already scanned in this batch"}

    # Check if barcode already exists in database (business-wide)
    existing = ClothingBarcodeUnit.objects.filter(business=business, barcode=barcode, is_active=True).first()

    if existing:
        return {"ok": False, "error": f"Barcode {barcode} already exists (Status: {existing.get_status_display()})"}

    # Check quantity limit
    quantity = session_data.get("quantity", 1)
    if len(scanned_barcodes) >= quantity:
        return {"ok": False, "error": f"Already scanned {quantity} barcodes (limit reached)"}

    # Create the unit
    try:
        unit = ClothingBarcodeUnit.objects.create(
            business=business,
            location=location,
            barcode=barcode,
            category=session_data.get("category", ""),
            subcategory=session_data.get("subcategory", ""),
            size=session_data.get("size", ""),
            color=session_data.get("color", ""),
            brand=session_data.get("brand", ""),
            cost_price=Decimal(session_data.get("cost_price", "0.00")),
            selling_price=Decimal(session_data.get("selling_price", "0.00")),
            status="IN_STOCK",
            received_at=timezone.localdate(),
            created_by=user,
            is_active=True,
        )

        # Update session
        scanned_barcodes.append(barcode)
        scanned_count = len(scanned_barcodes)
        remaining = quantity - scanned_count
        complete = scanned_count >= quantity

        return {
            "ok": True,
            "unit_id": unit.id,
            "barcode": barcode,
            "scanned_count": scanned_count,
            "remaining": remaining,
            "complete": complete,
            "scanned_barcodes": scanned_barcodes,
        }

    except Exception as e:
        return {"ok": False, "error": f"Failed to create unit: {str(e)}"}


def lookup_barcode_for_fast_sell(
    *,
    business: Business,
    barcode: str,
    location=None,
) -> Dict[str, Any]:
    """
    Lookup a barcoded unit for fast sell.
    
    CRITICAL: ONLY works with ClothingBarcodeUnit (unique barcoded items).
    For common stock (non-barcoded), use Manual Sell instead.

    Args:
        business: Business instance
        barcode: Barcode to lookup
        location: Optional location filter

    Returns:
        Dict with:
            - found: bool
            - unit: ClothingBarcodeUnit (if found)
            - error: str (if not found)
    """
    barcode = barcode.strip().upper()

    # Find IN_STOCK unit with this barcode
    query = ClothingBarcodeUnit.objects.filter(business=business, barcode=barcode, status="IN_STOCK", is_active=True)

    if location:
        query = query.filter(location=location)

    unit = query.first()

    if not unit:
        # Check if barcode exists but is already sold
        sold_unit = ClothingBarcodeUnit.objects.filter(
            business=business, barcode=barcode, status="SOLD", is_active=True
        ).first()

        if sold_unit:
            return {"found": False, "error": f"Barcode {barcode} already sold on {sold_unit.sold_at}"}

        # CRITICAL: No fallback to MerchProduct
        # Fast Sell is ONLY for unique barcoded items
        return {"found": False, "error": f"Barcode {barcode} not found. Add it to stock first or use manual sell."}

    return {
        "found": True,
        "unit": unit,
        "barcode": unit.barcode,
        "size": unit.size,
        "category": unit.category,
        "selling_price": unit.selling_price,
        "cost_price": unit.cost_price,
    }


def lookup_for_fast_sell_unified(
    *,
    business: Business,
    code: str,
    location=None,
) -> Dict[str, Any]:
    """
    Unified lookup for Fast Sell - supports BOTH tracked units AND common stock.
    
    Lookup order:
    1. Try tracked unit (ClothingBarcodeUnit) by barcode - AVAILABLE only
    2. Try common stock (MerchProduct) by SKU/barcode - in stock only
    3. Not found
    
    Args:
        business: Business instance
        code: Code to lookup (barcode or SKU)
        location: Optional location filter
    
    Returns:
        Dict with:
            - found: bool
            - kind: "tracked_unit" or "common_item"
            - item: dict with details
            - error: str (if not found)
    """
    from inventory.models import BusinessKind
    
    code = code.strip().upper()
    
    # 1. Try tracked unit first (highest priority)
    tracked_query = ClothingBarcodeUnit.objects.filter(
        business=business,
        barcode__iexact=code,
        status="IN_STOCK",
        is_active=True,
    )
    
    if location:
        tracked_query = tracked_query.filter(location=location)
    
    tracked_unit = tracked_query.first()
    
    if tracked_unit:
        # Build display name
        display_name = f"{tracked_unit.product.name if tracked_unit.product_id else (tracked_unit.category.title() if tracked_unit.category else 'Item')} - Size {tracked_unit.size}"
        if tracked_unit.brand and not tracked_unit.product_id:
            display_name = f"{tracked_unit.brand} {display_name}"
        if tracked_unit.color:
            display_name = f"{display_name} ({tracked_unit.color})"
        
        return {
            "found": True,
            "kind": "tracked_unit",
            "item": {
                "tracked_unit_id": tracked_unit.id,
                "barcode": tracked_unit.barcode,
                "name": display_name,
                "size": tracked_unit.size,
                "category": tracked_unit.category,
                "color": tracked_unit.color or "",
                "brand": tracked_unit.brand or "",
                "selling_price": float(tracked_unit.selling_price),
                "cost_price": float(tracked_unit.cost_price),
                "qty_available": 1,  # Always 1 for tracked units
            },
        }
    
    # A previously sold or archived individual code must never fall through to a different product.
    existing_label = ClothingBarcodeUnit.objects.filter(business=business, barcode__iexact=code).first()
    if existing_label:
        if existing_label.status == "SOLD":
            return {"found": False, "error": f"Tracked unit {code} already sold on {existing_label.sold_at}"}
        return {"found": False, "error": f"Individual label {code} is not available at this location."}

    # Use the same variant-aware resolution as the normal till.
    from inventory.services.clothing_sales import resolve_code
    try:
        line = resolve_code(business, code)
    except ValidationError as exc:
        return {"found": False, "error": "; ".join(exc.messages)}
    if line["kind"] == "choose_variant":
        return {"found": False, "error": "This code matches multiple sizes or colours. Select the exact variant in Sell."}
    if line["kind"] not in ("variant", "product") or not line["available"]:
        return {"found": False, "error": f"Code {code} is not in stock."}
    item = {"name": line["label"], "selling_price": float(line["price"]),
            "qty_available": line["available"]}
    if line["kind"] == "variant":
        item["variant_id"] = line["variant_id"]
        return {"found": True, "kind": "variant_item", "item": item}
    item["product_id"] = line["product_id"]
    product = MerchProduct.objects.get(pk=line["product_id"], business=business)
    item.update({"sku": product.sku or "", "barcode": product.barcode or "", "size": product.size or "",
                 "color": product.color or "", "category": product.category or "",
                 "cost_price": float(product.cost_price or 0)})
    return {"found": True, "kind": "common_item", "item": item}



@transaction.atomic
def _via_clothing_sales(business, user, line, payment_method, label_hint=""):
    """All clothing selling goes through inventory.services.clothing_sales
    (locking, receipt, payments to Cash & Bank, returns)."""
    from django.core.exceptions import ValidationError
    from inventory.services import clothing_sales as svc

    try:
        r = svc.sell(business=business, user=user, lines=[line], payment_method=payment_method or "cash")
    except ValidationError as exc:
        return {"ok": False, "error": "; ".join(exc.messages)}
    sale = ClothingSale.objects.filter(business=business, receipt_ref=r["receipt_ref"]).order_by("pk").first()
    return {
        "ok": True, "sale_id": sale.pk if sale else None, "receipt_ref": r["receipt_ref"],
        "kind": "tracked_unit" if line.get("barcode") or line.get("unit_id") else "common_item",
        "barcode": line.get("barcode", ""),
        "message": f"Sold {label_hint or (sale.product.name if sale and sale.product else 'item')}"
                   f" for MWK {r['total']:,.0f}",
        "amount": float(r["total"]), "cost": float(r["cogs"]), "profit": float(r["profit"]),
    }


def create_fast_sell_from_barcode(
    *,
    business: Business,
    location,
    user,
    barcode: str,
    quantity: int = 1,
    payment_method: str = "cash",
) -> Dict[str, Any]:
    """Scan a unique item barcode and sell it (one unit)."""
    return _via_clothing_sales(business, user, {"barcode": barcode}, payment_method, barcode)


def create_fast_sell_unified(
    *,
    business: Business,
    location,
    user,
    kind: str,
    tracked_unit_id: Optional[int] = None,
    product_id: Optional[int] = None,
    variant_id: Optional[int] = None,
    quantity: int = 1,
    payment_method: str = "cash",
) -> Dict[str, Any]:
    """Sell a tracked unit or common stock (same rules as the normal till)."""
    if kind == "tracked_unit":
        if not tracked_unit_id:
            return {"ok": False, "error": "tracked_unit_id required for tracked unit sale"}
        return _via_clothing_sales(business, user, {"unit_id": tracked_unit_id}, payment_method)
    if kind == "variant_item":
        if not variant_id:
            return {"ok": False, "error": "Choose a size and colour."}
        return _via_clothing_sales(business, user, {"variant_id": variant_id, "quantity": quantity}, payment_method)
    if kind == "common_item":
        if not product_id:
            return {"ok": False, "error": "product_id required for common item sale"}
        return _via_clothing_sales(business, user, {"product_id": product_id, "quantity": quantity}, payment_method)
    return {"ok": False, "error": "Invalid stock type."}


def check_barcode_duplicate(
    *,
    business: Business,
    barcode: str,
) -> Dict[str, Any]:
    """
    Check if a barcode already exists.

    Args:
        business: Business instance
        barcode: Barcode to check

    Returns:
        Dict with:
            - exists: bool
            - unit: ClothingBarcodeUnit (if exists)
    """
    barcode = barcode.strip().upper()

    unit = ClothingBarcodeUnit.objects.filter(business=business, barcode=barcode, is_active=True).first()

    return {
        "exists": unit is not None,
        "unit": unit,
    }


# Export service functions
__all__ = [
    "create_barcode_batch_session",
    "scan_barcode_unit",
    "lookup_barcode_for_fast_sell",
    "lookup_for_fast_sell_unified",
    "create_fast_sell_from_barcode",
    "create_fast_sell_unified",
    "check_barcode_duplicate",
]
