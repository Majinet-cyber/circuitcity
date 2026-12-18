"""
Clothing & footwear: one sales path for the normal till and barcode scanning.

Stock lives in three places and each line names exactly one:
  * barcoded unit  (ClothingBarcodeUnit, status IN_STOCK)     -> {"barcode": "..."} or {"unit_id": n}
  * size/colour variant (ClothingVariant.quantity_in_stock)   -> {"variant_id": n, "quantity": q}
  * common stock of a product without variants
    (MerchProduct.quantity_in_stock)                          -> {"product_id": n, "quantity": q}
A scanned code is resolved to one of these by resolve_code(); the till's
search produces the same line shapes, so both workflows share all money and
stock rules below.

Rules
  * rows are locked; stock can never go negative; a unit is sold once;
  * price defaults to the catalogue price; a lower price is a discount and is
    recorded (list_price, discount_amount); cost is snapshotted per line;
  * one receipt (receipt_ref) per checkout, idempotent on resubmission;
  * payments go through wallet.payment_allocation: cash / bank / Airtel /
    Mpamba reach Cash & Bank once, credit is a receivable;
  * returns void the line (excluded from every total), restore the exact
    stock bucket and refund the money; a receipt with credit must be
    returned whole so the receivable is cancelled consistently.
"""
from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

CENT = Decimal("0.01")
SALE_METHOD = {"cash": "cash", "bank": "bank", "airtel_money": "airtel_money", "mpamba": "tnm_mpamba",
               "credit": "credit"}
CASHBANK_METHOD = {"cash": "cash", "bank": "bank", "airtel_money": "airtel_money", "tnm_mpamba": "mpamba",
                   "mpamba": "mpamba", "mobile_money": "airtel_money"}


def _money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _qty(v, label: str) -> int:
    try:
        q = Decimal(str(v if v not in (None, "") else "1").strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label}: enter a valid quantity.")
    if not q.is_finite():
        raise ValidationError(f"{label}: enter a valid quantity.")
    if q <= 0 or q != q.to_integral_value():
        raise ValidationError(f"{label}: quantity must be a whole number above zero.")
    return int(q)


def _products(business):
    from inventory.business_kinds import BusinessKind
    from inventory.models import MerchProduct

    return MerchProduct.objects.filter(business=business, kind=BusinessKind.CLOTHING)


def _movement(product, action, user, **changes):
    """Stock-movement trail (ClothingProductLog, exported in backups as
    "Clothing Stock Movements")."""
    from inventory.models_verticals import ClothingProductLog

    if product is None:
        # Barcode-only units (no catalogue product) have no product trail; the
        # ClothingSale row itself is the record of the sale.
        return
    ClothingProductLog.objects.create(product=product, action=action, changes=changes,
                                      performed_by=user if getattr(user, "pk", None) else None)


def _label(product, variant=None, unit=None) -> str:
    parts = [product.name if product else "Item"]
    size = (variant.size if variant else (unit.size if unit else "")) or ""
    color = (variant.color if variant else (unit.color if unit else "")) or ""
    extra = " / ".join(x for x in (size, color) if x)
    return f"{parts[0]} ({extra})" if extra else parts[0]


# ------------------------------------------------------------------- lookups
def resolve_code(business, code: str) -> Dict:
    """Scanned / typed code -> a sellable line. Unit barcode first, then
    variant SKU, then product barcode / SKU."""
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_verticals import ClothingVariant

    code = (code or "").strip()
    if not code:
        raise ValidationError("Scan or type a code.")
    unit = ClothingBarcodeUnit.objects.filter(business=business, barcode__iexact=code, is_active=True).first()
    if unit:
        if unit.status != "IN_STOCK":
            raise ValidationError(f"{code} is already sold.")
        return {"kind": "unit", "barcode": unit.barcode, "label": _label(unit.product, unit=unit),
                "price": str(unit.selling_price), "available": 1}
    variant = ClothingVariant.objects.filter(product__business=business, variant_sku__iexact=code,
                                             is_active=True).select_related("product").first()
    if variant is None:
        # A barcode printed on the item. One match selects it; a barcode shared by several colours /
        # sizes asks which one (never guesses, never merges their stock).
        by_barcode = list(ClothingVariant.objects.filter(
            product__business=business, product__is_archived=False, barcode__iexact=code, is_active=True)
            .select_related("product").order_by("product__name", "color", "size"))
        if len(by_barcode) == 1:
            variant = by_barcode[0]
        elif by_barcode:
            return {"kind": "choose_variant", "product_id": by_barcode[0].product_id, "label": by_barcode[0].product.name,
                    "variants": [{"variant_id": v.pk, "label": _label(v.product, v), "available": v.quantity_in_stock,
                                  "price": str(v.get_selling_price())} for v in by_barcode if v.quantity_in_stock > 0]}
    if variant:
        return {"kind": "variant", "variant_id": variant.pk, "label": _label(variant.product, variant),
                "price": str(variant.get_selling_price()), "available": variant.quantity_in_stock}
    product = _products(business).filter(is_active=True).filter(
        Q(barcode__iexact=code) | Q(sku__iexact=code) | Q(internal_sku__iexact=code)).first()
    if product:
        variants = list(product.clothing_variants.filter(is_active=True))
        if variants:
            return {"kind": "choose_variant", "product_id": product.pk, "label": product.name,
                    "variants": [{"variant_id": v.pk, "label": _label(product, v), "available": v.quantity_in_stock,
                                  "price": str(v.get_selling_price())} for v in variants if v.quantity_in_stock > 0]}
        return {"kind": "product", "product_id": product.pk, "label": product.name,
                "price": str(product.selling_price or 0), "available": int(product.quantity_in_stock or 0)}
    raise ValidationError(f"No product, size or item found for {code}.")


def sellable_catalogue(business) -> List[Dict]:
    """Everything in stock, as the till's search list (no barcode needed)."""
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_verticals import ClothingVariant

    out: List[Dict] = []
    products = {p.pk: p for p in _products(business).filter(is_active=True, is_archived=False)}
    with_variants = set(ClothingVariant.objects.filter(product_id__in=products, is_active=True)
                        .values_list("product_id", flat=True))
    for v in ClothingVariant.objects.filter(product_id__in=products, is_active=True, quantity_in_stock__gt=0) \
            .select_related("product"):
        out.append({"key": f"v{v.pk}", "variant_id": v.pk, "label": _label(v.product, v), "group": v.product.name,
                    "brand": v.product.brand or "", "category": v.product.category or "other",
                    "scan_code": v.barcode or "", "code": v.variant_sku, "price": str(v.get_selling_price()),
                    "available": v.quantity_in_stock})
    for p in products.values():
        if p.pk not in with_variants and (p.quantity_in_stock or 0) > 0:
            out.append({"key": f"p{p.pk}", "product_id": p.pk, "label": p.name, "group": p.name,
                        "brand": p.brand or "", "category": p.category or "other", "code": p.barcode or p.sku or "", "price": str(p.selling_price or 0),
                        "available": int(p.quantity_in_stock)})
    for u in ClothingBarcodeUnit.objects.filter(business=business, status="IN_STOCK", is_active=True) \
            .select_related("product"):
        out.append({"key": f"u{u.pk}", "barcode": u.barcode, "label": _label(u.product, unit=u),
                    "group": u.product.name if u.product else (u.category or "Item"), "brand": u.brand or "",
                    "category": (u.product.category if u.product else u.category) or "other",
                    "code": u.barcode, "price": str(u.selling_price), "available": 1})
    # Presentation metadata only: preserve the line identifiers used by sell().
    from assetlib.registry import match_product
    from inventory.clothing_config import get_category_display

    for row in out:
        category = row.get("category") or "other"
        row["category_label"] = get_category_display(category)
        art = match_product(row["group"], category_hint=category)
        row["image"] = art.url if art and art.category in ("clothing", "jerseys") else ""
    out.sort(key=lambda r: (r["group"].lower(), r["label"].lower()))
    return out


# ---------------------------------------------------------------------- sell
@transaction.atomic
def sell(*, business, user, lines: List[Dict], payments: Optional[Dict] = None, payment_method: str = "cash",
         customer_name: str = "", customer_phone: str = "", receipt_ref: str = "", notes: str = "") -> Dict:
    from inventory.models import MerchProduct
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_verticals import ClothingSale, ClothingVariant
    from wallet import payment_allocation as PA

    # Screens send "BANK" / "Mobile_Money" etc.; an unrecognised case used to
    # fall back to cash, booking a bank sale into the cash drawer.
    payment_method = (payment_method or "cash").strip().lower()

    receipt_ref = (receipt_ref or "").strip()[:40] or uuid.uuid4().hex[:10].upper()
    existing = ClothingSale.all_objects.filter(business=business, receipt_ref=receipt_ref)
    if existing.exists():
        return {"ok": True, "duplicate": True, "receipt_ref": receipt_ref,
                "total": existing.filter(is_voided=False).aggregate(t=Sum("total_price"))["t"] or Decimal("0")}
    if not lines:
        raise ValidationError("Add at least one item.")

    created = []
    now = timezone.now()
    for line in lines:
        unit = variant = None
        barcode = (line.get("barcode") or "").strip()
        if barcode or line.get("unit_id"):
            q = ClothingBarcodeUnit.objects.select_for_update().filter(business=business, is_active=True)
            unit = (q.filter(barcode__iexact=barcode) if barcode else q.filter(pk=line["unit_id"])).first()
            if unit is None:
                raise ValidationError(f"Item {barcode or line.get('unit_id')} not found.")
            if unit.status != "IN_STOCK":
                raise ValidationError(f"{unit.barcode} is already sold.")
            product, qty = unit.product, 1
            list_price, cost = _money(unit.selling_price or 0), _money(unit.cost_price or 0)
        elif line.get("variant_id"):
            variant = ClothingVariant.objects.select_for_update().select_related("product").filter(
                pk=line["variant_id"], product__business=business, is_active=True).first()
            if variant is None:
                raise ValidationError("That size / colour is not available.")
            product = variant.product
            qty = _qty(line.get("quantity"), _label(product, variant))
            if qty > variant.quantity_in_stock:
                raise ValidationError(f"Insufficient stock: only {variant.quantity_in_stock} of {_label(product, variant)} in stock.")
            list_price, cost = _money(variant.get_selling_price() or 0), _money(variant.get_cost_price() or 0)
        elif line.get("product_id"):
            product = MerchProduct.objects.select_for_update().filter(
                pk=line["product_id"], business=business, is_active=True).first()
            if product is None:
                raise ValidationError("Product not found.")
            if ClothingVariant.objects.filter(product=product, is_active=True).exists():
                raise ValidationError(f"Choose the size / colour of {product.name}.")
            if ClothingBarcodeUnit.objects.filter(product=product, status="IN_STOCK").exists():
                # Each piece has its own tag: selling by product would leave the tag "in stock".
                raise ValidationError(f"{product.name} has a barcode tag on each piece: scan the tag to sell it.")
            qty = _qty(line.get("quantity"), product.name)
            if qty > (product.quantity_in_stock or 0):
                raise ValidationError(f"Insufficient stock: only {product.quantity_in_stock or 0} of {product.name} in stock.")
            list_price, cost = _money(product.selling_price or 0), _money(product.cost_price or 0)
        else:
            raise ValidationError("Each item needs a product, size or barcode.")

        price = line.get("unit_price")
        try:
            price = _money(str(price).replace(",", "")) if price not in (None, "") else list_price
        except (InvalidOperation, ValueError):
            raise ValidationError("Enter a valid price.")
        name = _label(product, variant, unit)
        if price <= 0:
            raise ValidationError(f"{name} has no selling price.")

        sale = ClothingSale.objects.create(
            business=business, product=product, variant=variant, barcode_unit=unit, receipt_ref=receipt_ref,
            quantity=qty, unit_price=price, list_price=list_price,
            discount_amount=max(Decimal("0.00"), (list_price - price) * qty),
            total_price=price * qty, unit_cost=cost, total_cost=cost * qty,
            payment_method="cash", sold_by=user, sold_at=now, notes=notes or "",
            customer_name=customer_name, customer_phone=customer_phone,
        )
        _movement(product, "sold", user, quantity_sold=qty, receipt_ref=receipt_ref, sale_id=sale.pk,
                  variant_id=getattr(variant, "pk", None), barcode=getattr(unit, "barcode", None),
                  unit_price=str(price))
        if unit:
            unit.status, unit.sold_at = "SOLD", timezone.localdate()
            unit.save(update_fields=["status", "sold_at", "updated_at"])
        elif variant:
            variant.quantity_in_stock -= qty
            variant.save(update_fields=["quantity_in_stock", "updated_at"])
        else:
            product.quantity_in_stock = (product.quantity_in_stock or 0) - qty
            product.save(update_fields=["quantity_in_stock"])
        created.append(sale)

    total = sum((s.total_price for s in created), Decimal("0.00"))
    customer = dict(customer_name=customer_name, customer_phone=customer_phone)
    if payments:
        alloc = PA.validate(total, payments, **customer)
    else:
        m = {"tnm_mpamba": "mpamba", "mobile_money": "airtel_money"}.get(payment_method, payment_method)
        alloc = PA.single(total, m if m in SALE_METHOD else "cash", **customer)
    method = "credit" if alloc.credit > 0 else SALE_METHOD[alloc.primary_method]
    if not payments and payment_method == "mobile_money":
        method = "mobile_money"  # network not stated by older screens; keep their label
    ClothingSale.objects.filter(pk__in=[s.pk for s in created]).update(payment_method=method)
    PA.record(business, f"clothing:receipt:{receipt_ref}", alloc, created_by=user, category="Clothing sale")
    cogs = sum((s.total_cost for s in created), Decimal("0.00"))
    return {"ok": True, "duplicate": False, "receipt_ref": receipt_ref, "total": total, "cogs": cogs,
            "profit": total - cogs, "received": alloc.received, "credit": alloc.credit,
            "discount": sum((s.discount_amount for s in created), Decimal("0.00")), "lines": len(created)}


# ------------------------------------------------------------- returns
@transaction.atomic
def return_items(*, business, receipt_ref: str, user, reason: str = "", sale_ids: Optional[List[int]] = None,
                 refund_method: str = "") -> Dict:
    """Return some or all lines of a receipt: stock back, lines voided, money refunded once."""
    from inventory.models import MerchProduct
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_verticals import ClothingSale, ClothingVariant
    from wallet import payment_allocation as PA
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction, SalePayment

    live = ClothingSale.objects.select_for_update().filter(business=business, receipt_ref=receipt_ref)
    lines = list(live.filter(pk__in=sale_ids)) if sale_ids else list(live)
    if not lines:
        raise ValidationError("Nothing to return on that receipt.")
    ref = f"clothing:receipt:{receipt_ref}"
    payments = SalePayment.objects.filter(business=business, reference=ref, is_reversed=False)
    has_credit = payments.filter(method="credit").exists()
    whole = len(lines) == live.count()
    if has_credit and not whole:
        raise ValidationError("This receipt was partly on credit: return the whole receipt.")

    for s in lines:
        if s.product_id:
            _movement(s.product, "stock_in", user, returned_qty=s.quantity, receipt_ref=receipt_ref,
                      sale_id=s.pk, reason=(reason or "Returned")[:120])
        if s.barcode_unit_id:
            ClothingBarcodeUnit.objects.filter(pk=s.barcode_unit_id).update(status="IN_STOCK", sold_at=None)
        elif s.variant_id:
            v = ClothingVariant.objects.select_for_update().get(pk=s.variant_id)
            v.quantity_in_stock += s.quantity
            v.save(update_fields=["quantity_in_stock", "updated_at"])
        elif s.product_id:
            p = MerchProduct.objects.select_for_update().get(pk=s.product_id)
            p.quantity_in_stock = (p.quantity_in_stock or 0) + s.quantity
            p.save(update_fields=["quantity_in_stock"])
    now = timezone.now()
    ClothingSale.all_objects.filter(pk__in=[s.pk for s in lines]).update(
        is_voided=True, voided_at=now, voided_by=user, void_reason=(reason or "Returned")[:255])
    value = sum((s.total_price for s in lines), Decimal("0.00"))

    refunded = Decimal("0.00")
    if payments.exists() and has_credit:
        refunded = sum(PA.reverse(business, ref, created_by=user, reason=reason).values(), Decimal("0.00"))
    elif payments.exists():
        method = CASHBANK_METHOD.get(refund_method) or CASHBANK_METHOD.get(
            payments.order_by("-amount").first().method, "cash")
        record_cash_bank_transaction(
            business=business, amount=value, direction=CashBankTransaction.Direction.CASH_OUT,
            category="Customer refund", payment_method=method,
            description=f"Return on receipt {receipt_ref}: {reason or 'returned'}"[:255],
            related_sale_reference=f"{ref}:return:{'-'.join(str(s.pk) for s in lines)}", created_by=user,
        )
        refunded = value
    else:
        # Sales made before receipts: money was posted per sale by the generic
        # signal (reference "sale:inventory.ClothingSale:<id>[:method]").
        for s in lines:
            base_ref = f"sale:inventory.ClothingSale:{s.pk}"
            for tx in CashBankTransaction.objects.filter(
                    business=business, direction=CashBankTransaction.Direction.CASH_IN,
                    related_sale_reference__startswith=base_ref):
                if tx.related_sale_reference not in (base_ref,) and not tx.related_sale_reference.startswith(
                        base_ref + ":"):
                    continue  # e.g. ...ClothingSale:12 must not match ...ClothingSale:123
                record_cash_bank_transaction(
                    business=business, amount=tx.amount, direction=CashBankTransaction.Direction.CASH_OUT,
                    category="Customer refund", payment_method=tx.payment_method,
                    description=f"Return of sale #{s.pk}: {reason or 'returned'}"[:255],
                    related_sale_reference=f"{tx.related_sale_reference}:return", created_by=user,
                )
                refunded += tx.amount
    return {"ok": True, "returned": len(lines), "value": value, "refunded": refunded}


# ------------------------------------------------------------- stock in
@transaction.atomic
def receive(*, business, quantity, unit_cost=None, product_id=None, variant_id=None, user=None) -> Dict:
    """Restock common stock or a size/colour; cost is re-averaged across the
    product's whole stock so earlier sales keep their own cost snapshot."""
    from inventory.models import MerchProduct
    from inventory.models_verticals import ClothingVariant

    variant = None
    if variant_id:
        variant = ClothingVariant.objects.select_for_update().select_related("product").get(
            pk=variant_id, product__business=business)
        product = MerchProduct.objects.select_for_update().get(pk=variant.product_id)
    else:
        product = MerchProduct.objects.select_for_update().get(pk=product_id, business=business)
        if ClothingVariant.objects.filter(product=product, is_active=True).exists():
            raise ValidationError(f"Choose the size / colour of {product.name} to restock.")
    qty = _qty(quantity, product.name)
    on_hand = (product.quantity_in_stock or 0) + (ClothingVariant.objects.filter(product=product).aggregate(
        t=Sum("quantity_in_stock"))["t"] or 0)
    if unit_cost not in (None, ""):
        try:
            cost = _money(str(unit_cost).replace(",", ""))
        except (InvalidOperation, ValueError):
            raise ValidationError("Enter a valid cost.")
        if cost < 0:
            raise ValidationError("Cost cannot be negative.")
        old = Decimal(product.cost_price or 0)
        product.cost_price = cost if on_hand <= 0 or not old else _money((on_hand * old + qty * cost) / (on_hand + qty))
    if variant:
        variant.quantity_in_stock += qty
        variant.save(update_fields=["quantity_in_stock", "updated_at"])
        product.save(update_fields=["cost_price"])
    else:
        product.quantity_in_stock = (product.quantity_in_stock or 0) + qty
        product.save(update_fields=["quantity_in_stock", "cost_price"])
    _movement(product, "stock_in", user, quantity_added=qty, variant_id=getattr(variant, "pk", None),
              unit_cost=None if unit_cost in (None, "") else str(unit_cost), cost_price=str(product.cost_price))
    return {"ok": True, "added": qty, "cost_price": product.cost_price}


def stock_value(business) -> Decimal:
    """Common stock + variants at average cost, plus barcoded units at their own cost."""
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_verticals import ClothingVariant

    total = Decimal("0.00")
    for p in _products(business).filter(is_active=True):
        total += Decimal(p.quantity_in_stock or 0) * Decimal(p.cost_price or 0)
    for v in ClothingVariant.objects.filter(product__business=business, is_active=True, quantity_in_stock__gt=0) \
            .select_related("product"):
        total += Decimal(v.quantity_in_stock) * Decimal(v.get_cost_price() or 0)
    total += ClothingBarcodeUnit.objects.filter(business=business, status="IN_STOCK", is_active=True).aggregate(
        t=Sum("cost_price"))["t"] or Decimal("0")
    return _money(total)
