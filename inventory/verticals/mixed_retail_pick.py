"""General Store "Add product": Pick item -> Set prices -> Done.

Shown when the shared catalog is on for the business (`catalog.flags.catalog_enabled`:
EMAJINET_CATALOG or EMAJINET_PILOT_BUSINESS_IDS). Everywhere else the classic form
in `mixed_retail.product_add` is unchanged.

Browsing (`api_items`, `api_match`) only reads. `api_save` is the one writer: it
creates a RetailProduct after the merchant presses Save, scoped to the active
business, locked against double taps and idempotent per save token.
"""
from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from catalog import pick
from catalog.flags import catalog_enabled
from inventory.helpers import get_active_business
from inventory.mixed_retail_seed import get_departments_for_business
from inventory.models_mixed_retail import RetailDepartment, RetailProduct
from tenants.utils import require_business

log = logging.getLogger(__name__)
SESSION_KEY = "mr_pick_saved"
UNIT_CODES = {c for c, _ in RetailProduct.UNIT_CHOICES}


def enabled(business) -> bool:
    return catalog_enabled(business)


def _enabled_departments(business):
    return get_departments_for_business(business)


def _dept_for(business, dept_id, *, enabled_only=True):
    """A department the business may use: enabled for it, or (browsing) any seeded one."""
    if not str(dept_id or "").isdigit():
        return None
    pk = int(dept_id)
    for d in _enabled_departments(business):
        if d.pk == pk:
            return d
    if enabled_only:
        return None
    return RetailDepartment.objects.filter(pk=pk, business__isnull=True, is_seeded=True).first()


def _clean_map(raw, *, max_keys=12) -> dict:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in list(data.items())[:max_keys]:
        if isinstance(k, str) and isinstance(v, (str, int, float)) and str(v).strip():
            out[k.strip()[:30]] = str(v).strip()[:80]
    return out


def _template(template_id):
    from catalog.models import Template

    if not str(template_id or "").isdigit():
        return None
    return Template.objects.filter(pk=int(template_id), status="active").select_related("category").first()


def _money(raw) -> Decimal | None:
    s = str(raw or "").replace(",", "").replace("K", "").replace("MWK", "").strip()
    if not s:
        return None
    try:
        v = Decimal(s).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ValidationError("bad")
    if v < 0:
        raise ValidationError("negative")
    return v


def _product_json(p: RetailProduct) -> dict:
    return {"id": p.pk, "name": p.name, "cost": str(p.cost_price), "sell": str(p.selling_price), "unit": p.unit,
            "unit_label": p.get_unit_display(), "stock": f"{p.stock_quantity.normalize():f}",
            "serial": p.track_serials,
            "stock_in_url": reverse("mixed_retail:stock_in") + f"?product={p.pk}",
            "edit_url": reverse("mixed_retail:product_edit", args=[p.pk])}


# --------------------------------------------------------------------------- page
def render_page(request, business):
    departments = _enabled_departments(business)
    enabled_ids = {d.pk for d in departments}
    available = [d for d in RetailDepartment.objects.filter(business__isnull=True, is_seeded=True)
                 .order_by("sort_order", "name") if d.pk not in enabled_ids]
    start = None
    want = request.GET.get("dept")
    if want:
        start = _dept_for(business, want, enabled_only=False)
    if start is None and len(departments) == 1:
        start = departments[0]
    ctx = {
        "business": business,
        "active_tab": "products",
        "departments": departments,
        "available_departments": available,
        "start_dept": start,
        "start_dept_enabled": bool(start and start.pk in enabled_ids),
        "jersey_first": bool(start and pick.jersey_first(business, start.slug)),
        "jersey_groups": pick.JERSEY_GROUP_LABELS,
        "from_stock_in": request.GET.get("from") == "stock_in",
        "saved_count": int(request.session.get(SESSION_KEY, 0) or 0),
        "currency": getattr(business, "currency", "") or "MWK",
    }
    return render(request, "verticals/mixed_retail/product_pick.html", ctx)


# --------------------------------------------------------------------------- read APIs
@login_required
@require_business
@require_GET
def api_items(request):
    business = get_active_business(request)
    if not enabled(business):
        raise Http404
    g = request.GET
    dept = _dept_for(business, g.get("dept"), enabled_only=False)
    if dept is None:
        return JsonResponse({"ok": False, "error": "Choose a department."}, status=400)
    try:
        offset = max(0, int(g.get("offset") or 0))
        limit = max(1, min(int(g.get("limit") or 8), 48))
    except ValueError:
        offset, limit = 0, 8
    rows, more = pick.items_for(business, dept, q=g.get("q", "")[:60], collection=g.get("collection", "")[:20],
                                group=g.get("group", "")[:20], offset=offset, limit=limit)
    brands = []
    collection = g.get("collection", "")
    if dept.slug in pick.PHONE_DEPARTMENTS and collection in ("phones", "laptops"):
        brands = sorted({d.brand for d in pick.devices().values() if d.kind == collection[:-1]})
    return JsonResponse({"ok": True, "items": rows, "has_more": more, "brands": brands})


@login_required
@require_business
@require_GET
def api_match(request):
    """Options for a picked item, its composed name and the business's exact match."""
    business = get_active_business(request)
    if not enabled(business):
        raise Http404
    g = request.GET
    t = _template(g.get("template"))
    preset, attrs = _clean_map(g.get("preset")), _clean_map(g.get("attrs"))
    custom = (g.get("name") or "").strip()[:200]
    name = pick.compose_name(t, preset, attrs, custom=custom if t is None else "")
    variant = pick.variant_of(preset, attrs)
    match = pick.exact_match(business, t.pk if t else None, variant, name)
    opts = pick.options_for(t, preset) if t is not None else {
        "quick": [], "more": [], "units": [], "service": False, "serial": False,
        "default_unit": preset.get("unit") if preset.get("unit") in UNIT_CODES else "pcs"}
    return JsonResponse({"ok": True, "name": name, "options": opts,
                         "match": _product_json(match) if match else None})


# --------------------------------------------------------------------------- save
@login_required
@require_business
@require_POST
def api_save(request):
    business = get_active_business(request)
    if not enabled(business):
        raise Http404
    p = request.POST
    token = (p.get("token") or "")[:64]
    ckey = f"mr-pick-save:{business.pk}:{request.user.pk}:{token}" if token else ""
    if ckey:
        cached = cache.get(ckey)
        if cached:
            return JsonResponse(cached)

    errors = {}
    dept = _dept_for(business, p.get("dept"))
    if dept is None:
        errors["dept"] = "Choose one of your departments."
    t = _template(p.get("template"))
    preset, attrs, more = _clean_map(p.get("preset")), _clean_map(p.get("attrs")), _clean_map(p.get("more"))
    custom = (p.get("name") or "").strip()[:200]
    if t is None and not custom:
        errors["name"] = "Pick an item or type its name."
    service = bool(t is not None and t.kind == "service") or (preset.get("unit") == "service")
    try:
        cost = _money(p.get("cost"))
    except ValidationError:
        cost, errors["cost"] = None, "Enter the buying price as a number."
    try:
        sell = _money(p.get("sell"))
    except ValidationError:
        sell, errors["sell"] = None, "Enter the selling price as a number."
    if "sell" not in errors and not sell:
        errors["sell"] = "Enter the selling price."
    if not service and "cost" not in errors and not cost:
        # Unknown cost is not zero cost: a missing buying price would show as profit.
        errors["cost"] = "Enter the buying price."
    try:
        opening = _money(p.get("opening")) or Decimal("0")
    except ValidationError:
        opening, errors["opening"] = Decimal("0"), "Enter the opening quantity as a number."
    try:
        reorder = _money(p.get("reorder"))
    except ValidationError:
        reorder, errors["reorder"] = None, "Enter the reorder level as a number."
    if errors:
        # Validation answers are a normal 200 response: SafeErrorResponseMiddleware blanks
        # 4xx JSON bodies in production, and the merchant needs to see which field to fix.
        return JsonResponse({"ok": False, "fields": errors})

    attrs_all = {**attrs, **more}
    name = pick.compose_name(t, preset, attrs_all, custom=custom if t is None else "")
    variant = pick.variant_of(preset, attrs_all)
    opts = pick.options_for(t, preset) if t is not None else {"default_unit": "pcs", "serial": False}
    unit = p.get("unit") if p.get("unit") in UNIT_CODES else (
        preset.get("unit") if preset.get("unit") in UNIT_CODES else opts["default_unit"])
    if service:
        unit, opening = "service", Decimal("0")
    serial = bool(opts.get("serial"))
    update_id = p.get("update") or ""
    from catalog.services import record_use
    from inventory.services import mixed_retail as svc
    from tenants.models import Business

    with transaction.atomic():
        Business.objects.select_for_update().filter(pk=business.pk).first()  # one save at a time per business
        existing = pick.exact_match(business, t.pk if t else None, variant, name)
        if existing is not None:
            if str(existing.pk) != str(update_id):
                resp = {"ok": True, "exists": True, "product": _product_json(existing)}
                return JsonResponse(resp)
            existing.cost_price = cost if cost is not None else existing.cost_price
            existing.selling_price = sell
            existing.save(update_fields=["cost_price", "selling_price", "updated_at"])
            product, created = existing, False
        else:
            product = RetailProduct.objects.create(
                business=business, department=dept, name=name, catalog_template=t, variant=variant,
                brand=(more.get("brand") or preset.get("brand") or (t.brand.name if t is not None and t.brand_id else ""))[:100],
                model_number=preset.get("model", "")[:100], sku=(p.get("sku") or "").strip()[:100],
                cost_price=cost or Decimal("0"), selling_price=sell, stock_quantity=Decimal("0"),
                track_serials=serial, unit=unit, size=variant.get("size", "")[:50],
                color=(variant.get("colour") or variant.get("color") or "")[:50],
                style=(variant.get("kit") or "")[:100],
                reorder_level=reorder if reorder is not None else Decimal("5"),
                supplier_name=(p.get("supplier") or "").strip()[:255], notes=(p.get("notes") or "").strip(),
                created_by=request.user,
            )
            created = True
        if created and opening > 0 and not serial:
            svc.receive_stock(business=business, product_id=product.pk, quantity=str(opening),
                              unit_cost=str(cost or 0), user=request.user)
            product.refresh_from_db()
        extra = []
    if t is not None:
        try:
            record_use(business, t)
        except Exception:  # ranking only; never fail a save over it
            log.warning("record_use failed", exc_info=True)
    n = int(request.session.get(SESSION_KEY, 0) or 0) + (1 if created else 0) + len(extra)
    request.session[SESSION_KEY] = n
    resp = {"ok": True, "created": created, "product": _product_json(product),
            "also": [_product_json(x) for x in extra], "saved_count": n,
            "below_cost": bool(cost and sell < cost)}
    if ckey:
        cache.set(ckey, resp, 600)
    return JsonResponse(resp)


@login_required
@require_business
@require_POST
def api_also_sizes(request):
    """After a save: create the same item in more sizes the merchant ticked, same prices."""
    business = get_active_business(request)
    if not enabled(business):
        raise Http404
    try:
        base = RetailProduct.objects.get(pk=int(request.POST.get("product") or 0), business=business, is_active=True)
    except (RetailProduct.DoesNotExist, ValueError):
        raise Http404
    t = base.catalog_template
    variant = dict(base.variant or {})
    if t is None or "size" not in variant:
        return JsonResponse({"ok": False, "error": "This item has no sizes."}, status=400)
    try:
        sizes = [str(s)[:30] for s in json.loads(request.POST.get("sizes") or "[]") if str(s).strip()][:12]
    except (TypeError, ValueError):
        sizes = []
    allowed = set((t.attributes or {}).get("size", {}).get("options") or [])
    created = []
    with transaction.atomic():
        from tenants.models import Business

        Business.objects.select_for_update().filter(pk=business.pk).first()
        for size in sizes:
            if size == variant["size"] or (allowed and size not in allowed):
                continue
            v2 = dict(sorted({**variant, "size": size}.items()))
            if pick.exact_match(business, t.pk, v2):
                continue
            preset = {k: v for k, v in v2.items() if k in ("team", "brand", "model")}
            attrs = {k: v for k, v in v2.items() if k not in preset}
            created.append(RetailProduct.objects.create(
                business=business, department=base.department, name=pick.compose_name(t, preset, attrs),
                catalog_template=t, variant=v2, brand=base.brand, model_number=base.model_number,
                cost_price=base.cost_price, selling_price=base.selling_price, stock_quantity=Decimal("0"),
                track_serials=base.track_serials, unit=base.unit, size=size[:50], color=base.color, style=base.style,
                reorder_level=base.reorder_level, supplier_name=base.supplier_name, created_by=request.user))
    n = int(request.session.get(SESSION_KEY, 0) or 0) + len(created)
    request.session[SESSION_KEY] = n
    return JsonResponse({"ok": True, "created": [_product_json(x) for x in created], "saved_count": n})
