"""
Liquor: product setup, stock-in, point of sale and stock adjustments.

All unit choices come from inventory/liquor_rules.py and every write goes
through inventory/services/liquor_stock.py or liquor_sale.py, so the screens
and the backend enforce the same rules.
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.decorators import manager_required
from inventory import liquor_rules as R
from inventory.authz import require_business_kind
from inventory.business_kinds import BusinessKind
from inventory.helpers import get_active_business
from inventory.models import MerchProduct
from inventory.services import liquor_stock
from tenants.utils import require_business


# ------------------------------------------------------------------ helpers
def _dec(value, field, errors, required=False):
    raw = (value or "").strip().replace(",", "")
    if not raw:
        if required:
            errors[field] = "Required."
        return None
    try:
        d = Decimal(raw)
    except InvalidOperation:
        errors[field] = "Enter a number."
        return None
    if d < 0:
        errors[field] = "Cannot be negative."
        return None
    return d


def _int(value, field, errors, required=False, minimum=1):
    raw = (value or "").strip()
    if not raw:
        if required:
            errors[field] = "Required."
        return None
    try:
        i = int(raw)
    except ValueError:
        errors[field] = "Enter a whole number."
        return None
    if i < minimum:
        errors[field] = f"Must be at least {minimum}."
        return None
    return i


def _location(request):
    from inventory.stock_helpers import get_active_location_id

    business = get_active_business(request)
    loc_id = get_active_location_id(request)
    try:
        return liquor_stock.resolve_location(business, loc_id)
    except ValidationError:
        return liquor_stock.resolve_location(business)


# Recognisable colour per local brand for the drawn product thumbnails
# (no photographs are claimed). Order matters: specific names first.
_BRAND_COLORS = (
    ("carlsberg green", "#0f6b35"), ("green", "#0f6b35"), ("special", "#1e2a5e"), ("kuche", "#b3261e"),
    ("castel", "#a77b12"), ("chill", "#2f7d32"), ("pomme", "#7cb342"), ("savanna", "#c9a227"),
    ("hunters gold", "#b8860b"), ("hunters", "#7f1d1d"), ("esprit", "#6a1b9a"), ("amarula", "#6d4c2f"),
    ("jameson", "#1b5e20"), ("johnnie walker black", "#111827"), ("johnnie", "#7f1d1d"), ("grant", "#14532d"),
    ("jack daniel", "#0b0b0b"), ("malawi gin", "#1565c0"), ("gin", "#1565c0"), ("brandy", "#8d4004"),
    ("coca", "#c62828"), ("coke", "#c62828"), ("fanta", "#ef6c00"), ("sprite", "#2e7d32"), ("tonic", "#0284c7"),
    ("soda", "#0ea5e9"), ("water", "#38bdf8"), ("red bull", "#1d4ed8"), ("dragon", "#16a34a"),
)
_CATEGORY_COLORS = {"beer": "#d97706", "cider": "#059669", "whisky": "#b45309", "spirits": "#7c3aed", "wine": "#be185d",
                    "water": "#0284c7", "soft_drinks": "#dc2626", "energy": "#2563eb", "mixers": "#65a30d",
                    "juice": "#ea580c", "snacks": "#a16207"}


from inventory.liquor_images import product_image  # noqa: E402


def _thumb_color(p):
    n = f"{p.name} {p.brand or ''}".lower()
    for key, col in _BRAND_COLORS:
        if key in n:
            return col
    return _CATEGORY_COLORS.get(R.display_category(p), "#64748b")


def _unit_cost(p, unit):
    """Average cost of one selling unit, from the per-bottle (or per-cask) cost."""
    cb = p.cost_per_bottle
    if not cb:
        return None
    if unit in (R.SHOT, R.GLASS):
        vol, srv = p.container_volume_ml or 0, p.serving_size_ml or 0
        return (Decimal(cb) * srv / vol).quantize(Decimal("0.01")) if vol and srv else None
    if unit == R.SIX_PACK:
        return Decimal(cb) * R.SIX_PACK_SIZE
    return Decimal(cb)


_DEFAULT_PRICE_FIELD = {R.SHOT: "price_per_shot", R.GLASS: "price_per_glass", R.SIX_PACK: "price_per_pack"}


def _save_default_prices(business, user, request, lines):
    """'Save as my price' ticked on a cart line: becomes the default for future
    sales of that unit. Managers only; past sales are never touched."""
    from core.decorators import _is_manager as core_is_manager
    if not core_is_manager(user, request):
        return 0
    saved = 0
    for line in lines:
        if not line.get("save_default") or not line.get("unit_price"):
            continue
        p = MerchProduct.objects.filter(pk=line["product_id"], business=business, kind=BusinessKind.LIQUOR).first()
        if not p:
            continue
        try:
            price = Decimal(str(line["unit_price"]))
        except Exception:
            continue
        if price <= 0:
            continue
        field = _DEFAULT_PRICE_FIELD.get(line["unit"], "price_per_bottle")
        fields = [field]
        setattr(p, field, price)
        if field == "price_per_bottle":
            p.selling_price = price
            fields.append("selling_price")
        p.save(update_fields=fields)
        saved += 1
    return saved


def _product_payload(p, location=None):
    """Everything the POS needs about one product (units, prices, stock)."""
    try:
        R.validate_product_config(p)
        configured = True
    except ValidationError:
        configured = False
    stock = liquor_stock.describe_stock(p, location) if configured else {"text": "Setup incomplete", "sellable": {}}
    units = []
    for u in R.sale_units(p):
        price = R.default_sale_price(p, u)
        units.append(
            {
                "unit": u,
                "label": R.unit_label(u),
                "plural": R.unit_label(u, 2),
                "price": str(price or ""),
                "cost": str(_unit_cost(p, u) or ""),
                "available": int(stock.get("sellable", {}).get(u, 0)),
            }
        )
    return {
        "id": p.pk,
        "name": p.name,
        "brand": p.brand or "",
        "category": R.display_category(p),
        "size_ml": p.container_volume_ml or None,
        "color": _thumb_color(p),
        "image": product_image(p.name, p.brand or ""),
        "configured": configured,
        "stock_text": stock.get("text", ""),
        "units": units,
    }


# ------------------------------------------------------------ product form
FORM_FIELDS = (
    "category", "name", "brand", "liquor_packaging", "container_volume_ml", "serving_size_ml",
    "bottles_per_crate", "cost_per_container", "cost_per_pack", "price_per_bottle", "price_per_serving",
    "price_per_pack", "low_stock",
)


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
@manager_required
def product_form(request: HttpRequest, product_id: int | None = None):
    business = get_active_business(request)
    product = None
    if product_id:
        product = get_object_or_404(MerchProduct, pk=product_id, business=business, kind=BusinessKind.LIQUOR)

    errors: dict = {}
    duplicate_of = None
    data = {k: "" for k in FORM_FIELDS}
    if product is not None:
        cat = R.normalize_category(product.category)
        data.update(
            category=R.display_category(product),
            name=product.name,
            brand=product.brand or "",
            liquor_packaging=product.liquor_packaging or "",
            container_volume_ml=product.container_volume_ml or "",
            serving_size_ml=product.serving_size_ml or "",
            bottles_per_crate=product.bottles_per_crate or "",
            price_per_bottle=product.price_per_bottle or "",
            price_per_serving=(product.price_per_shot if cat in (R.SPIRITS, R.WHISKY) else product.price_per_glass) or "",
            price_per_pack=product.price_per_pack or "",
            cost_per_container=product.cost_per_bottle or "",
        )

    elif request.method == "GET":
        # Opened from a category tile ("+ Add first"): start with that category chosen
        wanted = (request.GET.get("category") or "").strip().lower()
        if wanted in R.CATEGORIES or wanted in R.DRINK_GROUPS:
            data["category"] = wanted

    if request.method == "POST":
        data = {k: request.POST.get(k, "").strip() for k in FORM_FIELDS}
        group = data["category"] if data["category"] in R.DRINK_GROUPS else ""
        cat = (R.OTHER if group else R.normalize_category(data["category"])) if data["category"] else ""
        if not cat:
            errors["category"] = "Choose a category."
        if not data["name"]:
            errors["name"] = "Enter the product name."
        else:
            # Product names are unique per business (DB constraint). Say so clearly
            # instead of crashing, and point to the existing product.
            clash = (MerchProduct.objects.filter(business=business, name__iexact=data["name"])
                     .exclude(pk=getattr(product, "pk", None)).first())
            if clash:
                errors["name"] = f"Another product is already called “{clash.name}”. Use a different name, or edit that product instead."
                duplicate_of = clash

        p = product or MerchProduct(business=business, kind=BusinessKind.LIQUOR, track_inventory=True, is_active=True)
        p.name, p.brand, p.category = data["name"], data["brand"], cat or "other"
        p.category_group = group

        price_bottle = _dec(data["price_per_bottle"], "price_per_bottle", errors)
        price_serving = _dec(data["price_per_serving"], "price_per_serving", errors)
        price_pack = _dec(data["price_per_pack"], "price_per_pack", errors)
        cost_container = _dec(data["cost_per_container"], "cost_per_container", errors)
        cost_pack = _dec(data["cost_per_pack"], "cost_per_pack", errors)

        if cat == R.BEER:
            p.bottles_per_crate = _int(data["bottles_per_crate"], "bottles_per_crate", errors, required=True)
            p.container_volume_ml = _int(data["container_volume_ml"], "container_volume_ml", errors)
            if not price_bottle:
                errors["price_per_bottle"] = "Enter the selling price per bottle."
            if cost_pack and p.bottles_per_crate:
                cost_container = (cost_pack / p.bottles_per_crate).quantize(Decimal("0.01"))
        elif cat == R.CIDER:
            p.container_volume_ml = _int(data["container_volume_ml"], "container_volume_ml", errors)
            if not price_bottle:
                errors["price_per_bottle"] = "Enter the selling price per bottle."
            p.price_per_pack = price_pack
            if cost_pack and not cost_container:
                cost_container = (cost_pack / R.SIX_PACK_SIZE).quantize(Decimal("0.01"))
        elif cat in (R.SPIRITS, R.WHISKY, R.WINE):
            if cat == R.WINE:
                p.liquor_packaging = data["liquor_packaging"] if data["liquor_packaging"] in ("bottle", "cask") else ""
                if not p.liquor_packaging:
                    errors["liquor_packaging"] = "Choose bottled or cask wine."
            p.container_volume_ml = _int(data["container_volume_ml"], "container_volume_ml", errors, required=True)
            p.serving_size_ml = _int(data["serving_size_ml"], "serving_size_ml", errors, required=True)
            if not price_serving:
                errors["price_per_serving"] = "Enter the selling price per serving."
            if not price_bottle:
                errors["price_per_bottle"] = "Enter the full-container selling price."
            if cat == R.WINE:
                p.price_per_glass = price_serving
            else:
                p.price_per_shot = price_serving
        elif cat == R.OTHER:
            # Soft drinks, water, mixers, snacks...: optional case size and case cost.
            p.bottles_per_crate = _int(data["bottles_per_crate"], "bottles_per_crate", errors) if data["bottles_per_crate"] else None
            p.container_volume_ml = _int(data["container_volume_ml"], "container_volume_ml", errors) if data["container_volume_ml"] else None
            if not price_bottle:
                errors["price_per_bottle"] = "Enter the selling price per item."
            if cost_pack and p.bottles_per_crate:
                cost_container = (cost_pack / p.bottles_per_crate).quantize(Decimal("0.01"))

        p.price_per_bottle = price_bottle
        p.selling_price = price_bottle
        # Starting cost only applies before any stock exists; afterwards the
        # weighted average is maintained by stock receipts.
        has_stock = product is not None and liquor_stock.sellable_units_total(product) > 0
        if cost_container and not has_stock:
            p.cost_per_bottle = cost_container

        if not errors:
            try:
                with transaction.atomic():
                    liquor_stock.configure_product(p, save=False)
                    p.save()
                    if R.is_poured(p) and p.cost_per_bottle:
                        p.save(update_fields=liquor_stock._set_derived_costs(p))
                    default_loc = liquor_stock.resolve_location(business)
                    liquor_stock._lock_balance(p, default_loc)  # create an empty balance row
                messages.success(request, f"{p.name} saved.")
                if product is None:
                    return redirect(reverse("liquor:v3_stock_in") + f"?product={p.pk}")
                return redirect("liquor:v3_products")
            except IntegrityError:
                # Lost a race with another save of the same name.
                errors["name"] = f"Another product is already called “{p.name}”. Use a different name."
            except ValidationError as e:
                if hasattr(e, "error_dict"):
                    for k, v in e.message_dict.items():
                        errors[k] = " ".join(v)
                else:
                    errors["form"] = " ".join(e.messages)

    return render(
        request,
        "liquor_v3/product_form.html",
        {
            "duplicate_of": duplicate_of,
            "drink_groups": list(R.DRINK_GROUPS.items()),
            "business": business,
            "product": product,
            "data": data,
            "errors": errors,
            "defaults_json": json.dumps(R.FORM_DEFAULTS),
            "active_tab": "products",
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def product_list(request: HttpRequest):
    business = get_active_business(request)
    location = _location(request)
    products = MerchProduct.objects.filter(
        business=business, kind=BusinessKind.LIQUOR, is_active=True, is_archived=False
    ).order_by("category", "name")
    order = [R.BEER, R.CIDER, R.WHISKY, R.SPIRITS, R.WINE, *R.DRINK_GROUPS, R.OTHER]
    names = {R.BEER: "Beer", R.CIDER: "Cider", R.WHISKY: "Whisky", R.SPIRITS: "Spirits", R.WINE: "Wine",
             R.OTHER: "Other", **R.DRINK_GROUPS}
    rows = []
    for p in products:
        r = _product_payload(p, location)
        r["in_stock"] = any(u["available"] > 0 for u in r["units"])
        r["low"] = bool(r["in_stock"] and (p.quantity_in_stock or 0) <= 5)
        r["cat_label"] = names.get(r["category"], r["category"].title())
        r["primary"] = next((u for pref in ("shot", "glass", "bottle") for u in r["units"] if u["unit"] == pref), r["units"][0] if r["units"] else None)
        rows.append(r)
    rows.sort(key=lambda r: (order.index(r["category"]) if r["category"] in order else 99, not r["in_stock"], r["name"].lower()))
    return render(
        request,
        "liquor_v3/product_list.html",
        {"business": business, "rows": rows, "location": location,
         "valuation": liquor_stock.stock_valuation(business, location), "active_tab": "products"},
    )


# ---------------------------------------------------------------- stock-in
@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
@manager_required
def stock_in(request: HttpRequest):
    business = get_active_business(request)
    location = _location(request)
    products = MerchProduct.objects.filter(
        business=business, kind=BusinessKind.LIQUOR, is_active=True, is_archived=False
    ).order_by("name")
    errors: dict = {}
    selected = request.GET.get("product") or request.POST.get("product_id") or ""

    if request.method == "POST" and request.POST.get("lines"):
        # A whole delivery (several products) recorded at once, all or nothing.
        supplier = request.POST.get("supplier", "").strip()[:80]
        notes = request.POST.get("notes", "").strip()
        note = " · ".join(x for x in (f"Supplier: {supplier}" if supplier else "", notes) if x)
        try:
            raw = json.loads(request.POST["lines"])
            if not isinstance(raw, list) or not raw:
                raise ValueError
            lines = []
            for i, ln in enumerate(raw, start=1):
                e: dict = {}
                qty = _int(str(ln.get("quantity", "")), "q", e, required=True)
                cost = _dec(str(ln.get("cost_per_unit", "")), "c", e, required=True)
                sell = _dec(str(ln.get("price_per_bottle") or ""), "s", e)
                if e or not cost:
                    raise ValidationError(f"Line {i}: enter a quantity and the cost.")
                servings = _int(str(ln.get("servings") or ""), "v", e, minimum=1) if ln.get("servings") else None
                serving_price = _dec(str(ln.get("price_per_serving") or ""), "p", e)
                if e:
                    raise ValidationError(f"Line {i}: shots or glasses per bottle must be a whole number.")
                lines.append({"product_id": int(ln["product_id"]), "unit": str(ln.get("unit", "")),
                              "quantity": qty, "cost": cost, "sell": sell,
                              "servings": servings, "serving_price": serving_price})
        except ValidationError as ve:
            errors["form"] = " ".join(ve.messages)
        except (ValueError, KeyError, TypeError, AttributeError):
            errors["form"] = "The delivery could not be read. Please try again."
        if not errors:
            try:
                import uuid

                ref = uuid.uuid4().hex
                with transaction.atomic():
                    total = Decimal("0")
                    names = {}
                    for ln in lines:
                        product = MerchProduct.objects.filter(pk=ln["product_id"], business=business,
                                                              kind=BusinessKind.LIQUOR).first()
                        if product is None:
                            raise ValidationError("A product in this delivery no longer exists.")
                        if ln["sell"] and ln["sell"] != (product.price_per_bottle or Decimal("0")):
                            product.price_per_bottle = ln["sell"]
                            product.selling_price = ln["sell"]
                            product.save(update_fields=["price_per_bottle", "selling_price"])
                        _apply_pour_settings(product, ln["servings"], ln["serving_price"])
                        liquor_stock.receive_stock(
                            business=business, product_id=product.pk, unit=ln["unit"], quantity=ln["quantity"],
                            cost_per_unit=ln["cost"], user=request.user, location=location,
                            date_received=request.POST.get("date_received") or None, notes=note,
                            delivery_ref=ref,
                        )
                        total += ln["cost"] * ln["quantity"]
                        names[product.pk] = product.name
                n = len(lines)
                messages.success(request, f"Delivery recorded: {n} product{'s' if n != 1 else ''}, MK {total:,.0f}.")
                request.session["liquor_delivery_done"] = {
                    "products": n, "total": f"{total:,.0f}",
                    "supplier": supplier,
                    "items": [f"{ln['quantity']} x {names.get(ln['product_id'], '')}" for ln in lines][:8],
                }
                return redirect("liquor:v3_stock_in")
            except ValidationError as e:
                errors["form"] = " ".join(e.messages)

    elif request.method == "POST":
        product = get_object_or_404(MerchProduct, pk=request.POST.get("product_id"), business=business,
                                    kind=BusinessKind.LIQUOR)
        qty = _int(request.POST.get("quantity"), "quantity", errors, required=True)
        cost = _dec(request.POST.get("cost_per_unit"), "cost_per_unit", errors, required=True)
        sell_price = _dec(request.POST.get("price_per_bottle"), "price_per_bottle", errors)
        if not errors:
            try:
                if sell_price and sell_price != (product.price_per_bottle or Decimal("0")):
                    # Merchant's confirmed bottle price becomes the default for
                    # future sales. Past sales keep the price they were sold at.
                    product.price_per_bottle = sell_price
                    product.selling_price = sell_price
                    product.save(update_fields=["price_per_bottle", "selling_price"])
                result = liquor_stock.receive_stock(
                    business=business, product_id=product.pk, unit=request.POST.get("unit", ""),
                    quantity=qty, cost_per_unit=cost, user=request.user, location=location,
                    date_received=request.POST.get("date_received") or None,
                    notes=request.POST.get("notes", ""),
                )
                messages.success(request, f"{result['message']} Stock now: {result['stock']['text']}.")
                return redirect(reverse("liquor:v3_stock_in") + f"?product={product.pk}")
            except ValidationError as e:
                errors["form"] = " ".join(e.messages)

    catalog = []
    for p in products:
        try:
            R.validate_product_config(p)
        except ValidationError:
            continue
        units = []
        for u in R.stock_in_units(p):
            per = R.bottles_per_stock_unit(p, u) if not R.is_poured(p) else 1
            last_cost = (Decimal(p.cost_per_bottle or 0) * per).quantize(Decimal("0.01")) if p.cost_per_bottle else ""
            units.append({"unit": u, "label": R.unit_label(u), "plural": R.unit_label(u, 2),
                          "bottles": per, "last_cost": str(last_cost)})
        stock = liquor_stock.describe_stock(p, location)
        info = {"id": p.pk, "name": p.name, "brand": p.brand or "", "category": R.display_category(p),
                "units": units, "stock_text": stock["text"], "in_stock": int(stock.get("units") or 0),
                "color": _thumb_color(p), "image": product_image(p.name, p.brand or ""),
                "size_ml": p.container_volume_ml or None,
                "price_per_bottle": str(p.price_per_bottle or "")}
        if R.is_poured(p):
            cfg = R.poured_config(p)
            su = R.serving_unit(p)
            info.update(container_ml=cfg.container_ml, serving_ml=cfg.serving_ml,
                        servings=cfg.servings_per_container, serving_label=R.unit_label(su, 2),
                        serving_one=R.unit_label(su), serving_price=str(R.default_sale_price(p, su) or ""))
        catalog.append(info)

    return render(
        request,
        "liquor_v3/stock_in.html",
        {"business": business, "catalog_json": catalog, "has_products": bool(catalog),
         "last_delivery": _last_delivery(business),
         "delivery_done": request.session.pop("liquor_delivery_done", None) if request.method == "GET" else None,
         "selected": selected, "errors": errors, "post": request.POST if request.method == "POST" else {},
         "location": location, "active_tab": "stock"},
    )


def _apply_pour_settings(product, servings, serving_price):
    """Shots (spirits, whisky) or glasses (wine) per bottle, and their price,
    set while receiving stock. Stock is kept in bottles and millilitres, so
    changing the pour size never changes what is already on the shelf."""
    if not R.is_poured(product) or not (servings or serving_price):
        return
    fields = []
    if servings:
        vol = int(product.container_volume_ml or 0)
        if vol <= 0:
            raise ValidationError(f"{product.name}: set the bottle size before setting shots per bottle.")
        if servings > vol:
            raise ValidationError(f"{product.name}: too many shots or glasses for a {vol} ml bottle.")
        size = vol // servings
        if size != product.serving_size_ml:
            product.serving_size_ml = size
            R.apply_derived_fields(product)
            R.validate_product_config(product)
            fields += ["serving_size_ml", "shots_per_bottle", "glasses_per_bottle"]
    if serving_price and serving_price > 0:
        field = _DEFAULT_PRICE_FIELD[R.serving_unit(product)]
        if getattr(product, field) != serving_price:
            setattr(product, field, serving_price)
            fields.append(field)
    if fields:
        product.save(update_fields=fields)


def _last_delivery(business):
    """The most recent delivery to offer as a repeat: every receipt recorded with
    it (same delivery reference), or the single latest receipt. Quantities and
    costs are suggestions; the merchant edits them before recording."""
    from inventory.models import LiquorStockMovement

    receipts = LiquorStockMovement.objects.filter(business=business, movement_type=LiquorStockMovement.RECEIPT)
    latest = receipts.order_by("-created_at", "-pk").first()
    if latest is None:
        return None
    batch = (receipts.filter(delivery_ref=latest.delivery_ref) if latest.delivery_ref
             else receipts.filter(pk=latest.pk)).select_related("product").order_by("pk")
    lines = []
    for m in batch:
        if not m.product or not m.product.is_active or m.product.is_archived or not m.quantity:
            continue
        lines.append({"product_id": m.product_id, "unit": m.unit, "quantity": m.quantity,
                      "cost_per_unit": str((m.value / m.quantity).quantize(Decimal("0.01")))})
    if not lines:
        return None
    supplier = ""
    if latest.notes.startswith("Supplier: "):
        supplier = latest.notes[len("Supplier: "):].split(" · ")[0]
    return {"date": latest.created_at.date().isoformat(), "supplier": supplier, "lines": lines}


# ------------------------------------------------------------------ POS
@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def pos(request: HttpRequest):
    from inventory.services.liquor_sale import OutOfStockError, create_liquor_sale_cart
    from inventory.views_liquor import get_or_start_active_shift

    business = get_active_business(request)
    location = _location(request)
    wants_json = "application/json" in request.headers.get("Accept", "")

    if request.method == "POST":
        try:
            if "lines" not in request.POST and request.POST.get("product_id"):
                # Legacy single-item sell form (product_id / quantity / mode)
                lines = [{
                    "product_id": request.POST["product_id"],
                    "unit": request.POST.get("unit") or request.POST.get("mode") or "bottle",
                    "quantity": request.POST.get("quantity") or 1,
                    "unit_price": request.POST.get("unit_price") or None,
                }]
            else:
                lines = json.loads(request.POST.get("lines") or "[]")
            if not isinstance(lines, list):
                raise ValueError
            clean = []
            for line in lines:
                clean.append({"product_id": int(line["product_id"]), "unit": str(line["unit"]),
                              "quantity": int(line["quantity"]),
                              "unit_price": line.get("unit_price") or None,
                              "save_default": bool(line.get("save_default"))})
        except (ValueError, KeyError, TypeError):
            clean = None
        if clean is None:
            err = "The sale could not be read. Please try again."
        else:
            try:
                shift = get_or_start_active_shift(request.user, business, location)
                split_keys = {"pay_cash": "cash", "pay_bank": "bank", "pay_airtel": "airtel_money",
                              "pay_mpamba": "mpamba", "pay_credit": "credit"}
                payments = None
                if request.POST.get("split") == "1":
                    payments = {m: request.POST.get(k, "") for k, m in split_keys.items()}
                result = create_liquor_sale_cart(
                    business=business, user=request.user, lines=clean,
                    sale_type="credit" if request.POST.get("sale_type") == "credit" else "cash",
                    customer_name=request.POST.get("customer_name", "").strip() or None,
                    customer_phone=request.POST.get("customer_phone", "").strip() or None,
                    payment_method=request.POST.get("payment_method") or "cash",
                    payments=payments,
                    client_txn_id=request.POST.get("client_txn_id"),
                    location=location, shift=shift,
                )
                if result["duplicate"]:
                    msg = "This sale was already recorded."
                else:
                    msg = f"Sale recorded: MK {result['total']:,.0f}"
                    if result.get("credit"):
                        msg += f" (received MK {result['received']:,.0f}, on credit MK {result['credit']:,.0f})"
                if not result["duplicate"]:
                    _save_default_prices(business, request.user, request, clean)
                if result["duplicate"]:
                    if not wants_json:
                        messages.success(request, msg)
                else:
                    # Shown once as the confirmation screen on the next page load.
                    names = {"cash": "Cash", "airtel_money": "Airtel Money", "mpamba": "Mpamba", "bank": "Bank"}
                    request.session["liquor_last_sale"] = {
                        "total": str(result["total"]), "received": str(result.get("received") or result["total"]),
                        "credit": str(result.get("credit") or 0),
                        "items": sum(int(l.get("quantity") or 0) for l in clean),
                        "method": "Split" if request.POST.get("split") == "1" else (
                            "Credit" if request.POST.get("sale_type") == "credit" else names.get(request.POST.get("payment_method") or "cash", "Cash")),
                    }
                if wants_json:
                    return JsonResponse({"ok": True, "message": msg, "sale_ids": result["sale_ids"]})
                return redirect("liquor:v3_pos")
            except (OutOfStockError, ValidationError) as e:
                err = "; ".join(getattr(e, "messages", None) or [str(e)])
        if wants_json:
            return JsonResponse({"ok": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("liquor:v3_pos")

    products = MerchProduct.objects.filter(
        business=business, kind=BusinessKind.LIQUOR, is_active=True, is_archived=False
    ).order_by("name")
    # Units sold per product over the last 30 days: "Top sellers" tab and ordering
    from datetime import timedelta

    from django.db.models import Count
    from django.utils import timezone as _tz

    from inventory.models_verticals import LiquorSale

    sold = dict(LiquorSale.objects.filter(business=business, sold_at__gte=_tz.now() - timedelta(days=30))
                .values("product_id").annotate(n=Count("id")).values_list("product_id", "n"))
    catalog = []
    needs_setup = []
    for p in products:
        c = _product_payload(p, location)
        if not c["configured"]:
            needs_setup.append({"id": p.pk, "name": p.name})
            continue
        c["sold_30d"] = sold.get(p.pk, 0)
        c["in_stock"] = any(u["available"] > 0 for u in c["units"])
        # Same rule as the dashboard's low-stock alert: 5 or fewer left
        c["low"] = bool(c["in_stock"] and (p.quantity_in_stock or 0) <= 5)
        catalog.append(c)
    return render(
        request,
        "liquor_v3/pos.html",
        {"business": business, "catalog_json": catalog, "location": location, "active_tab": "sell",
         "credit_mode": request.GET.get("mode") == "credit",
         "last_sale": request.session.pop("liquor_last_sale", None), "needs_setup": needs_setup},
    )


# ------------------------------------------------------------ adjustments
@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
@manager_required
def stock_detail(request: HttpRequest, product_id: int):
    from inventory.models import LiquorStockMovement

    business = get_active_business(request)
    location = _location(request)
    product = get_object_or_404(MerchProduct, pk=product_id, business=business, kind=BusinessKind.LIQUOR)
    errors: dict = {}

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "open":
                liquor_stock.open_container(business=business, product_id=product.pk, user=request.user,
                                            location=location)
                messages.success(request, "Container opened.")
            else:
                sign = -1 if request.POST.get("direction", "remove") == "remove" else 1
                units = int(request.POST.get("units") or 0) * sign
                liquor_stock.adjust_stock(
                    business=business, product_id=product.pk, reason=request.POST.get("reason", ""),
                    user=request.user, location=location, units=units,
                    servings=int(request.POST.get("servings") or 0), ml=int(request.POST.get("ml") or 0),
                    notes=request.POST.get("notes", ""),
                )
                messages.success(request, "Adjustment recorded.")
            return redirect("liquor:v3_stock_detail", product_id=product.pk)
        except (ValidationError, ValueError) as e:
            errors["form"] = " ".join(getattr(e, "messages", None) or ["Enter whole numbers."])

    movements = LiquorStockMovement.objects.filter(product=product).select_related("created_by", "location")[:100]
    return render(
        request,
        "liquor_v3/stock_detail.html",
        {"business": business, "product": product, "payload": _product_payload(product, location),
         "stock": liquor_stock.describe_stock(product, location), "movements": movements,
         "reasons": liquor_stock.ADJUSTMENT_REASONS, "is_poured": R.is_poured(product),
         "container_label": R.unit_label(R.container_unit(product), 2).lower(),
         "serving_label": (R.unit_label(R.serving_unit(product), 2) or "").lower() if R.is_poured(product) else "",
         "errors": errors, "location": location, "active_tab": "stock"},
    )


# ------------------------------------------------------------------ PRICES
_PRICE_FIELDS = ("price_per_bottle", "price_per_shot", "price_per_glass", "price_per_pack")


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
@manager_required
def prices(request: HttpRequest):
    """One screen to confirm and edit every selling price (and beer crate size).

    Only fields that actually change are saved; past sales keep the price they
    were sold at. Costs are not edited here: average cost comes from stock
    receipts, so changing it here would silently revalue stock already held."""
    business = get_active_business(request)
    products = list(MerchProduct.objects.filter(business=business, kind=BusinessKind.LIQUOR, is_archived=False)
                    .order_by("category", "name"))
    errors: dict = {}
    if request.method == "POST":
        changed = 0
        with transaction.atomic():
            for p in products:
                fields = []
                cat = R.normalize_category(p.category)
                allowed = {"price_per_bottle"}
                if cat in (R.SPIRITS, R.WHISKY):
                    allowed.add("price_per_shot")
                if cat == R.WINE:
                    allowed.add("price_per_glass")
                if cat == R.CIDER:
                    allowed.add("price_per_pack")
                for f in _PRICE_FIELDS:
                    key = f"{f}_{p.pk}"
                    if f not in allowed or key not in request.POST:
                        continue
                    raw = request.POST.get(key, "").strip()
                    if raw == "":
                        continue
                    val = _dec(raw, key, errors)
                    if val is None or key in errors:
                        continue
                    if val != (getattr(p, f) or Decimal("0")):
                        setattr(p, f, val)
                        fields.append(f)
                        if f == "price_per_bottle":
                            p.selling_price = val
                            fields.append("selling_price")
                if cat == R.BEER and f"bottles_per_crate_{p.pk}" in request.POST:
                    n = _int(request.POST.get(f"bottles_per_crate_{p.pk}"), f"bottles_per_crate_{p.pk}", errors)
                    if n and n != p.bottles_per_crate:
                        p.bottles_per_crate = n
                        fields.append("bottles_per_crate")
                if fields:
                    p.save(update_fields=fields)
                    changed += 1
            if errors:
                transaction.set_rollback(True)
        if not errors:
            messages.success(request, f"Prices saved for {changed} product{'s' if changed != 1 else ''}." if changed
                             else "No prices changed.")
            return redirect("liquor:v3_prices")
    groups: dict = {}
    for p in products:
        cat = R.normalize_category(p.category)
        groups.setdefault(R.display_category(p), []).append({
            "p": p, "cat": cat,
            "cost_per_bottle": p.cost_per_bottle,
            "cost_per_crate": (p.cost_per_bottle * p.bottles_per_crate) if (cat == R.BEER and p.cost_per_bottle and p.bottles_per_crate) else None,
            "serving_field": "price_per_shot" if cat in (R.SPIRITS, R.WHISKY) else ("price_per_glass" if cat == R.WINE else ""),
        })
    order = [R.BEER, R.CIDER, R.WHISKY, R.SPIRITS, R.WINE, *R.DRINK_GROUPS, R.OTHER]
    names = {R.BEER: "Beer", R.CIDER: "Cider", R.WHISKY: "Whisky", R.SPIRITS: "Spirits", R.WINE: "Wine", R.OTHER: "Other",
             **R.DRINK_GROUPS}
    sections = [{"key": k, "name": names.get(k, k.title()), "rows": groups[k]} for k in order if k in groups]
    sections += [{"key": k, "name": k.title(), "rows": v} for k, v in groups.items() if k not in order]
    return render(request, "liquor_v3/prices.html", {"business": business, "sections": sections, "errors": errors,
                                                      "post": request.POST, "active_tab": "products"})
