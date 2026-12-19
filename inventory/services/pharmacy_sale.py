# inventory/services/pharmacy_sale.py
"""
Pharmacy Sale Service - centralized business logic for all pharmacy operations.
Ensures all operations are atomic and safe against race conditions.

SIMPLIFICATION RULES:
- NO BARCODE required (barcode is ALWAYS optional)
- Enforce packaging rules (strip/box optional, never forced)
- Use shared conversion helper from pharmacy_config
- Support expiry/batch but NEVER block sales if missing
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Optional
from datetime import date
import logging
import uuid

from django.db import transaction, models
from django.db.models import F
from django.core.exceptions import ValidationError
from django.utils import timezone

from inventory.models import MerchProduct
from inventory.models_pharmacy import PharmacyBatch, PharmacySale
from inventory.business_kinds import BusinessKind
from inventory.pharmacy_config import (
    to_base_units,
    validate_unit_for_category,
    get_default_base_unit,
    PharmacyCategory,
)

logger = logging.getLogger(__name__)


class OutOfStockError(Exception):
    """Raised when there's insufficient stock for a sale"""

    pass


@transaction.atomic
def stock_in_pharmacy(
    *,
    business,
    product_id: Optional[int] = None,
    product_name: Optional[str] = None,
    category: str,
    user,
    quantity: int,
    unit: str,
    cost_price: Decimal,
    selling_price: Decimal,
    batch_number: Optional[str] = None,
    expiry_date: Optional[date] = None,
    barcode: Optional[str] = None,
    supplier: Optional[str] = None,
    location=None,
    notes: Optional[str] = None,
    # Packaging config (optional)
    strip_size: Optional[int] = None,
    box_size: Optional[int] = None,
    tablets_per_box: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Stock in pharmacy products with automatic batch creation.

    CRITICAL RULES:
    - Barcode is ALWAYS optional (no errors if missing)
    - Expiry date is optional (but recommended)
    - Batch number auto-generated if not provided
    - Can create new product OR add to existing
    - Packaging (strip/box) is optional

    Args:
        business: Business instance
        product_id: ID of existing MerchProduct (optional if creating new)
        product_name: Name for new product (required if product_id not provided)
        category: Pharmacy category (tablets_capsules, syrup, etc.)
        user: User performing the stock-in
        quantity: Quantity to add
        unit: Unit type ("tablet", "strip", "box", "bottle", etc.)
        cost_price: Cost per unit
        selling_price: Selling price per unit
        batch_number: Batch/lot number (auto-generated if not provided)
        expiry_date: Expiry date (optional)
        barcode: Product barcode (OPTIONAL - never required)
        supplier: Supplier name (optional)
        location: Location instance (optional)
        notes: Stock-in notes (optional)
        strip_size: Tablets per strip (optional)
        box_size: Strips per box (optional)
        tablets_per_box: Direct tablets per box (optional)

    Returns:
        Dict with:
            - ok: bool
            - message: str
            - product_id: int
            - batch_id: int
            - qty_base_units: int (base units added to stock)
            - error: str (if not ok)

    Raises:
        ValidationError: If validation fails
    """
    # Validate category
    if category not in PharmacyCategory.ALL:
        raise ValidationError(f"Invalid category: {category}")

    # Get or create product
    if product_id:
        # Lock existing product
        try:
            product = MerchProduct.objects.select_for_update().get(
                pk=product_id, business=business, kind=BusinessKind.PHARMACY, is_active=True
            )
        except MerchProduct.DoesNotExist:
            raise ValidationError("Product not found or not available")
    elif product_name and MerchProduct.objects.filter(business=business, name__iexact=product_name.strip()).exists():
        # Restocking a product that already exists by name (the API passes the
        # name only; creating it again hit the unique business+name constraint -> 500)
        product = MerchProduct.objects.select_for_update().filter(
            business=business, name__iexact=product_name.strip()).first()
        if product.kind != BusinessKind.PHARMACY:
            raise ValidationError(f"'{product.name}' already exists as a non-pharmacy product.")
    else:
        # Create new product
        if not product_name:
            raise ValidationError("Product name is required when creating new product")

        base_unit = get_default_base_unit(category)

        # Create product
        product = MerchProduct.objects.create(
            business=business,
            name=product_name,
            kind=BusinessKind.PHARMACY,
            category=category,
            base_unit=base_unit,
            cost_price=cost_price,
            selling_price=selling_price,
            barcode=barcode or "",  # Barcode is optional
            is_active=True,
            track_inventory=True,
            quantity_in_stock=0,
            # Packaging config (optional)
            strip_size=strip_size,
            box_size=box_size,
            tablets_per_box=tablets_per_box,
        )

        logger.info(f"Created new pharmacy product: {product.name} (ID: {product.id})")

    # Auto-generate batch number if not provided
    if not batch_number:
        batch_number = f"BATCH-{uuid.uuid4().hex[:8].upper()}"

    # Validate unit is allowed for this category
    has_strips = bool(strip_size or product.strip_size)
    has_boxes = bool(box_size or tablets_per_box or product.box_size or product.tablets_per_box)
    if (unit or "").strip().lower() in ("", "piece", "pieces", "pcs", "unit", "units", "each", "base"):
        unit = get_default_base_unit(category)  # generic "one of it" = base unit
    validate_unit_for_category(category, unit, has_strips=has_strips, has_boxes=has_boxes)

    # Create a temporary batch object for conversion (with packaging config)
    temp_batch = type(
        "obj",
        (object,),
        {
            "category": category,
            "strip_size": strip_size or getattr(product, "strip_size", None),
            "box_size": box_size or getattr(product, "box_size", None),
            "tablets_per_box": tablets_per_box or getattr(product, "tablets_per_box", None),
        },
    )()

    # Convert to base units
    try:
        qty_base_units = to_base_units(quantity, unit, temp_batch)
    except ValidationError as e:
        raise ValidationError(f"Cannot stock in {product.name}: {str(e)}")

    # Calculate per-unit prices if stocking in by pack
    if unit.lower() in ("strip", "box"):
        # User entered price per strip/box, convert to per-base-unit price
        per_unit = Decimal(qty_base_units) / Decimal(quantity)
        cost_per_base_unit = (Decimal(cost_price) / per_unit).quantize(Decimal("0.0001"))
        selling_per_base_unit = (Decimal(selling_price) / per_unit).quantize(Decimal("0.0001"))
    else:
        # User entered price per base unit
        cost_per_base_unit = cost_price
        selling_per_base_unit = selling_price

    if expiry_date and expiry_date < timezone.localdate():
        raise ValidationError(f"Expiry date {expiry_date} is in the past; expired stock cannot be received.")

    # Create or update batch
    try:
        # Try to find existing batch with same batch_number and expiry_date
        batch = PharmacyBatch.objects.select_for_update().get(
            business=business,
            merch_product=product,
            batch_number=batch_number,
            expiry_date=expiry_date,
            is_archived=False,
        )
        # Update existing batch: cost re-averaged over what is on hand (it was
        # overwritten, changing the value of stock already received)
        on_hand = Decimal(batch.quantity)
        if on_hand > 0 and batch.cost_price:
            batch.cost_price = ((on_hand * batch.cost_price + Decimal(qty_base_units) * Decimal(cost_per_base_unit))
                                / (on_hand + qty_base_units)).quantize(Decimal("0.0001"))
        else:
            batch.cost_price = cost_per_base_unit
        batch.quantity += qty_base_units
        batch.selling_price = selling_per_base_unit  # Update selling price
        batch.save()

        message = f"✅ Added to existing batch: {quantity} {unit}(s) = {qty_base_units} base units — {product.name}"

    except PharmacyBatch.DoesNotExist:
        # Create new batch
        batch = PharmacyBatch.objects.create(
            business=business,
            merch_product=product,
            batch_number=batch_number,
            barcode=barcode or "",  # Batch-specific barcode (optional)
            expiry_date=expiry_date,
            quantity=qty_base_units,
            cost_price=cost_per_base_unit,
            selling_price=selling_per_base_unit,
            supplier=supplier or "",
            received_date=timezone.localdate(),
            is_archived=False,
        )

        message = (
            f"✅ Stocked in: {quantity} {unit}(s) = {qty_base_units} base units — {product.name} (Batch: {batch_number})"
        )

    # Update product total stock (aggregate across all batches)
    total_stock = (
        PharmacyBatch.objects.filter(business=business, merch_product=product, is_archived=False).aggregate(
            total=models.Sum("quantity")
        )["total"]
        or 0
    )

    product.quantity_in_stock = total_stock

    # Update packaging config on product if provided
    if strip_size:
        product.strip_size = strip_size
    if box_size:
        product.box_size = box_size
    if tablets_per_box:
        product.tablets_per_box = tablets_per_box

    product.save()

    return {
        "ok": True,
        "message": message,
        "product_id": product.id,
        "batch_id": batch.id,
        "qty_base_units": qty_base_units,
    }


PHARMACY_METHOD = {"cash": "CASH", "bank": "BANK", "airtel_money": "AIRTEL_MONEY", "mpamba": "TNM_MPAMBA",
                   "credit": "CREDIT"}
_LEGACY_METHOD = {"CASH": "cash", "BANK": "bank", "MOBILE_MONEY": "airtel_money", "AIRTEL_MONEY": "airtel_money",
                  "TNM_MPAMBA": "mpamba", "CREDIT": "credit", "mobile_money": "airtel_money",
                  "tnm_mpamba": "mpamba"}


def _sellable_batches(business, product, today):
    """Non-expired batches with stock, earliest expiry first (no expiry last)."""
    from django.db.models import F as _F

    return list(
        PharmacyBatch.objects.select_for_update()
        .filter(business=business, merch_product=product, is_archived=False, quantity__gt=0)
        .filter(models.Q(expiry_date__isnull=True) | models.Q(expiry_date__gte=today))
        .order_by(_F("expiry_date").asc(nulls_last=True), "batch_number", "pk")
    )


def _requires_prescription(product) -> bool:
    try:
        return bool(product.pharmacy_info.requires_prescription)
    except Exception:
        return False


@transaction.atomic
def checkout(*, business, user, lines, payments=None, payment_method: str = "cash", customer_name: str = "",
             customer_phone: str = "", receipt_ref: str = "", prescription_number: str = "", notes: str = "") -> Dict:
    """
    One pharmacy receipt with any number of lines.

    lines: [{"product_id" | "batch_id" | "barcode", "quantity", "unit", "unit_price"?}]
    - quantity/unit are what the cashier sells (tablet, strip, box, bottle...);
      stock is held and recorded in base units;
    - unit_price, when given, is the price per *entered* unit; otherwise the
      batch price per base unit applies;
    - stock comes from non-expired batches, earliest expiry first, spilling into
      the next batch when one runs out; an explicitly chosen expired batch is refused;
    - products marked "requires prescription" need a prescription reference;
    - payment through wallet.payment_allocation (split / credit aware).
    """
    from inventory.utils_barcodes import normalize_barcode
    from wallet import payment_allocation as PA

    receipt_ref = (receipt_ref or "").strip()[:40] or uuid.uuid4().hex[:10].upper()
    existing = PharmacySale.objects.filter(business=business, receipt_ref=receipt_ref, is_reversed=False)
    if existing.exists():
        return {"ok": True, "duplicate": True, "receipt_ref": receipt_ref,
                "total": sum((s.total_amount for s in existing), Decimal("0.00"))}
    if not lines:
        raise ValidationError("Add at least one item.")
    today = timezone.localdate()
    created = []
    touched_products = set()
    for line in lines:
        batch = product = None
        if line.get("batch_id"):
            batch = PharmacyBatch.objects.select_for_update().filter(
                pk=line["batch_id"], business=business, is_archived=False).first()
            if batch is None:
                raise ValidationError("Batch not found.")
            if batch.expiry_date and batch.expiry_date < today:
                raise ValidationError(f"Batch {batch.batch_number} expired on {batch.expiry_date}; it cannot be sold.")
            product = batch.merch_product
        elif line.get("barcode"):
            code = normalize_barcode(line["barcode"])
            scanned = PharmacyBatch.objects.filter(business=business, barcode=code, is_archived=False)
            usable = scanned.filter(quantity__gt=0).filter(
                models.Q(expiry_date__isnull=True) | models.Q(expiry_date__gte=today))
            if scanned.exists():
                # A batch barcode identifies the product; stock still comes from
                # the earliest-expiring unexpired batches (several batches often
                # carry the manufacturer's barcode).
                product = (usable.first() or scanned.first()).merch_product
            else:
                product = MerchProduct.objects.filter(business=business, kind=BusinessKind.PHARMACY,
                                                      barcode=code, is_active=True).first()
                if product is None:
                    raise ValidationError(f"No product or batch found with barcode {line['barcode']}.")
        elif line.get("product_id"):
            product = MerchProduct.objects.filter(pk=line["product_id"], business=business,
                                                  kind=BusinessKind.PHARMACY).first()
            if product is None:
                raise ValidationError("Product not found.")
        else:
            raise ValidationError("Each item needs a product, batch or barcode.")

        if _requires_prescription(product) and not (prescription_number or "").strip():
            raise ValidationError(f"{product.name} requires a prescription: enter the prescription reference.")
        category = getattr(product, "category", PharmacyCategory.OTHER)
        unit = (line.get("unit") or "").strip().lower()
        if unit in ("", "piece", "pieces", "pcs", "unit", "units", "each", "base"):
            # generic "one of it" = the product's base unit (the cart UI sends
            # "piece" for products without a base-unit label)
            unit = get_default_base_unit(category)
        has_strips = bool(getattr(product, "strip_size", None))
        has_boxes = bool(getattr(product, "box_size", None) or getattr(product, "tablets_per_box", None))
        validate_unit_for_category(category, unit, has_strips=has_strips, has_boxes=has_boxes)
        try:
            qty = int(Decimal(str(line.get("quantity") or "0")))
        except Exception:
            raise ValidationError("Enter a whole quantity.")
        if str(line.get("quantity")).strip() not in (str(qty), f"{qty}.0", f"{qty}.00"):
            raise ValidationError("Enter a whole quantity.")
        base_qty = to_base_units(qty, unit, product)

        batches = [batch] if batch is not None else _sellable_batches(business, product, today)
        available = sum(b.quantity for b in batches)
        if base_qty > available:
            raise OutOfStockError(
                f"Insufficient stock for {product.name}: {available} {get_default_base_unit(category)}(s) "
                f"available in unexpired batches, {base_qty} requested.")
        entered_price = line.get("unit_price")
        line_total = None
        if entered_price not in (None, ""):
            try:
                entered_price = Decimal(str(entered_price).replace(",", ""))
            except Exception:
                raise ValidationError("Enter a valid price.")
            if entered_price <= 0:
                raise ValidationError("Selling price must be greater than zero.")
            line_total = (entered_price * qty).quantize(Decimal("0.01"))

        remaining, allocated = base_qty, Decimal("0.00")
        portions = []
        for b in batches:
            if remaining <= 0:
                break
            take = min(remaining, b.quantity)
            if take <= 0:
                continue
            remaining -= take
            portions.append((b, take))
        for i, (b, take) in enumerate(portions):
            if line_total is not None:
                amount = (line_total - allocated) if i == len(portions) - 1 else \
                    (line_total * take / base_qty).quantize(Decimal("0.01"))
            else:
                amount = (Decimal(take) * b.selling_price).quantize(Decimal("0.01"))
            if amount <= 0:
                raise ValidationError(f"{product.name} has no selling price.")
            allocated += amount
            PharmacyBatch.objects.filter(pk=b.pk).update(quantity=F("quantity") - take)
            created.append(PharmacySale.objects.create(
                business=business, batch=b, receipt_ref=receipt_ref, quantity=take,
                sold_unit=unit, sold_unit_qty=qty if len(portions) == 1 else None,
                unit_price=(amount / take).quantize(Decimal("0.0001")), unit_cost=b.cost_price,
                total_amount=amount, total_cost=(Decimal(take) * b.cost_price).quantize(Decimal("0.01")),
                payment_method="CASH", customer_name=customer_name or "", customer_phone=customer_phone or "",
                prescription_number=(prescription_number or "")[:100], sold_by=user, notes=notes or "",
                sold_at=timezone.now(),
            ))
        touched_products.add(product)

    total = sum((s.total_amount for s in created), Decimal("0.00"))
    customer = dict(customer_name=customer_name, customer_phone=customer_phone)
    if payments:
        alloc = PA.validate(total, payments, **customer)
    else:
        method = _LEGACY_METHOD.get(payment_method, payment_method if payment_method in PHARMACY_METHOD else "cash")
        alloc = PA.single(total, method, **customer)
    PharmacySale.objects.filter(pk__in=[s.pk for s in created]).update(
        payment_method="CREDIT" if alloc.credit > 0 else PHARMACY_METHOD[alloc.primary_method])
    PA.record(business, f"pharmacy:receipt:{receipt_ref}", alloc, created_by=user, category="Pharmacy sale")
    for product in touched_products:
        _sync_product_stock(business, product)
    cogs = sum((s.total_cost for s in created), Decimal("0.00"))
    return {"ok": True, "duplicate": False, "receipt_ref": receipt_ref, "total": total, "cogs": cogs,
            "profit": total - cogs, "received": alloc.received, "credit": alloc.credit,
            "sale_ids": [s.pk for s in created]}


def _sync_product_stock(business, product):
    total = PharmacyBatch.objects.filter(business=business, merch_product=product, is_archived=False).aggregate(
        t=models.Sum("quantity"))["t"] or 0
    MerchProduct.objects.filter(pk=product.pk).update(quantity_in_stock=total)
    PharmacyBatch.objects.filter(business=business, merch_product=product, quantity=0, is_archived=False) \
        .update(is_archived=True)


@transaction.atomic
def reverse_receipt(*, business, receipt_ref: str, user, reason: str = "", sale_ids=None) -> Dict:
    """Undo a receipt (or chosen lines of a cash receipt): base units back to
    their batch, lines marked reversed, money refunded once."""
    from wallet import payment_allocation as PA
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction, SalePayment

    live = PharmacySale.objects.select_for_update().filter(business=business, receipt_ref=receipt_ref,
                                                           is_reversed=False, is_deleted=False)
    lines = list(live.filter(pk__in=sale_ids)) if sale_ids else list(live)
    if not lines:
        raise ValidationError("Nothing to reverse on that receipt.")
    ref = f"pharmacy:receipt:{receipt_ref}"
    payments = SalePayment.objects.filter(business=business, reference=ref, is_reversed=False)
    whole = len(lines) == live.count()
    if payments.filter(method="credit").exists() and not whole:
        raise ValidationError("This receipt was partly on credit: reverse the whole receipt.")
    for s in lines:
        PharmacyBatch.objects.filter(pk=s.batch_id).update(quantity=F("quantity") + s.quantity, is_archived=False)
    PharmacySale.objects.filter(pk__in=[s.pk for s in lines]).update(is_reversed=True)
    value = sum((s.total_amount for s in lines), Decimal("0.00"))
    refunded = Decimal("0.00")
    if payments.exists() and (whole or not payments.filter(method="credit").exists()):
        if whole:
            refunded = sum(PA.reverse(business, ref, created_by=user, reason=reason).values(), Decimal("0.00"))
        else:
            method = payments.order_by("-amount").first().method
            record_cash_bank_transaction(
                business=business, amount=value, direction=CashBankTransaction.Direction.CASH_OUT,
                category="Customer refund", payment_method=method,
                description=f"Return on receipt {receipt_ref}: {reason or 'returned'}"[:255],
                related_sale_reference=f"{ref}:return:{'-'.join(str(s.pk) for s in lines)}", created_by=user)
            refunded = value
    else:
        # Sales from before receipts: refund what the generic signal posted.
        for s in lines:
            base_ref = f"sale:inventory.PharmacySale:{s.pk}"
            for tx in CashBankTransaction.objects.filter(business=business, direction="cash_in",
                                                         related_sale_reference__startswith=base_ref):
                if tx.related_sale_reference != base_ref and not tx.related_sale_reference.startswith(base_ref + ":"):
                    continue
                record_cash_bank_transaction(
                    business=business, amount=tx.amount, direction=CashBankTransaction.Direction.CASH_OUT,
                    category="Customer refund", payment_method=tx.payment_method,
                    description=f"Reversal of sale #{s.pk}: {reason or 'reversed'}"[:255],
                    related_sale_reference=f"{tx.related_sale_reference}:return", created_by=user)
                refunded += tx.amount
    for product_id in {s.batch.merch_product_id for s in lines}:
        _sync_product_stock(business, MerchProduct.objects.get(pk=product_id))
    return {"ok": True, "reversed": len(lines), "value": value, "refunded": refunded}


@transaction.atomic
def sell_pharmacy(
    *,
    business,
    batch_id: Optional[int] = None,
    barcode: Optional[str] = None,
    product_id: Optional[int] = None,
    user,
    quantity: int,
    unit: str,
    unit_price: Optional[Decimal] = None,
    payment_method: str = "CASH",
    customer_name: Optional[str] = None,
    customer_phone: Optional[str] = None,
    notes: Optional[str] = None,
    location=None,
    prescription_number: str = "",
    payments=None,
    receipt_ref: str = "",
) -> Dict[str, Any]:
    """Single-line sale (kept for existing callers); see checkout()."""
    if not (batch_id or barcode or product_id):
        raise ValidationError("Must provide batch_id, product_id, or barcode")
    line = {"batch_id": batch_id, "barcode": barcode, "product_id": product_id, "quantity": quantity,
            "unit": unit, "unit_price": unit_price}
    r = checkout(business=business, user=user, lines=[line], payments=payments, payment_method=payment_method,
                 customer_name=customer_name or "", customer_phone=customer_phone or "", notes=notes or "",
                 prescription_number=prescription_number, receipt_ref=receipt_ref)
    first = PharmacySale.objects.filter(business=business, receipt_ref=r["receipt_ref"]).order_by("pk").first()
    name = first.batch.merch_product.name if first else "item"
    return {**r, "sale_id": first.pk if first else None,
            "message": f"Sold {quantity} {unit}(s) of {name} for MWK {r['total']:,.0f}"}
