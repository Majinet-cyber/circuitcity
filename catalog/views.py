"""Universal catalog: discovery page, "My catalog" focus settings, and the JSON API used by
the shared picker in stock-in / product forms. Behind EMAJINET_CATALOG (or pilot ids).

Reads global reference data; writes only BusinessCatalogFocus, TemplateUse and
CatalogContribution for the active business. Never touches products, stock or prices.
"""
from __future__ import annotations

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import services as S
from .flags import catalog_enabled
from .models import BusinessCatalogFocus, CatalogContribution, Category, Template

MANAGER_ROLES = ("MANAGER", "BAR_MANAGER", "OWNER", "ADMIN")


def _business(request):
    from tenants.resolution import resolve_active_business

    business = resolve_active_business(request)
    if business is None or not catalog_enabled(business):
        raise Http404
    if not request.user.is_superuser:
        from tenants.models import Membership

        if not Membership.objects.filter(user=request.user, business=business, status="ACTIVE").exists():
            raise Http404
    return business


def _is_manager(user, business):
    if user.is_superuser:
        return True
    from tenants.models import Membership

    return Membership.objects.filter(user=user, business=business, role__in=MANAGER_ROLES, status="ACTIVE").exists()


def _int(v, default=0):
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return default


@login_required
@require_GET
def api_search(request):
    business = _business(request)
    g = request.GET
    rows, more = S.search(business, g.get("q", "")[:80], department=g.get("department", "")[:80],
                          category=g.get("category", "")[:80], scope=g.get("scope", "mine"),
                          kind=g.get("kind", ""), limit=_int(g.get("limit"), 20) or 20, offset=_int(g.get("offset")))
    return JsonResponse({"results": [S.payload(t) for t in rows], "has_more": more})


@login_required
@require_GET
def api_template(request, pk: int):
    _business(request)
    return JsonResponse(S.payload(get_object_or_404(Template.objects.select_related("category", "brand"), pk=pk,
                                                    status="active")))


@login_required
@require_POST
def api_use(request, pk: int):
    business = _business(request)
    S.record_use(business, get_object_or_404(Template, pk=pk, status="active"))
    return JsonResponse({"ok": True})


@login_required
@require_GET
def api_departments(request):
    business = _business(request)
    focus = S.effective_focus(business)
    cats = list(Category.objects.filter(status="active").order_by("sort_order"))
    out = []
    for d in [c for c in cats if c.parent_id is None]:
        out.append({"slug": d.slug, "name": d.name, "in_focus": d.slug in focus["departments"],
                    "categories": [{"slug": c.slug, "name": c.name, "in_focus": c.slug in focus["categories"]}
                                   for c in cats if c.parent_id == d.pk]})
    return JsonResponse({"departments": out})


@login_required
@require_GET
def api_vehicle_makes(request):
    business = _business(request)
    return JsonResponse({"makes": [{"id": m.pk, "name": m.name, "slug": m.slug, "popular": m.is_popular}
                                   for m in S.vehicle_makes(business, request.GET.get("q", "")[:40])]})


@login_required
@require_GET
def api_vehicle_models(request):
    _business(request)
    make = _int(request.GET.get("make"))
    return JsonResponse({"models": [{"id": m.pk, "name": m.name, "body_type": m.body_type,
                                     "aliases": m.aliases or []}
                                    for m in S.vehicle_models(make, request.GET.get("q", "")[:40])]})


@login_required
@require_POST
def api_contribute(request):
    """A merchant reports a missing product / service / brand / vehicle model. Reviewed at HQ."""
    business = _business(request)
    try:
        data = json.loads(request.body or "{}") if request.content_type == "application/json" else request.POST
    except ValueError:
        return JsonResponse({"ok": False, "error": "Bad request."}, status=400)
    name = (data.get("name") or "").strip()[:200]
    kind = data.get("kind") if data.get("kind") in dict(CatalogContribution.KIND_CHOICES) else "product"
    if not name:
        return JsonResponse({"ok": False, "error": "Give it a name."}, status=400)
    CatalogContribution.objects.create(business=business, submitted_by=request.user, kind=kind, name=name,
                                       department=(data.get("department") or "")[:80],
                                       details={"note": (data.get("note") or "")[:500]})
    return JsonResponse({"ok": True})


@login_required
@require_http_methods(["GET", "POST"])
def browse(request):
    business = _business(request)
    if request.method == "POST":
        if not _is_manager(request.user, business):
            raise Http404
        valid_cats = set(Category.objects.values_list("slug", flat=True))
        from inventory.models_car_dealer import CarMake

        valid_makes = set(CarMake.objects.values_list("slug", flat=True))
        BusinessCatalogFocus.objects.update_or_create(business=business, defaults={
            "departments": [d for d in request.POST.getlist("departments") if d in valid_cats][:40],
            "categories": [c for c in request.POST.getlist("categories") if c in valid_cats][:200],
            "brands": [b.strip() for b in request.POST.getlist("brands") if b.strip()][:200],
            "vehicle_makes": [m for m in request.POST.getlist("vehicle_makes") if m in valid_makes][:60],
        })
        messages.success(request, "Your catalog is updated. Everything else is still one search away.")
        return redirect("catalog:browse")
    g = request.GET
    dept = g.get("department", "")[:80]
    cat = g.get("category", "")[:80]
    q = g.get("q", "")[:80]
    scope = "all" if (g.get("all") or dept or cat) else "mine"
    offset = _int(g.get("offset"))
    rows, more = S.search(business, q, department=dept, category=cat, scope=scope, limit=48, offset=offset)
    focus = S.effective_focus(business)
    cats = list(Category.objects.filter(status="active").order_by("sort_order"))
    depts = [c for c in cats if c.parent_id is None]
    tree = [(d, [c for c in cats if c.parent_id == d.pk]) for d in depts]
    from assetlib import registry

    return render(request, "catalog/browse.html", {
        "business": business, "items": [S.payload(t) for t in rows], "has_more": more, "offset": offset,
        "next_offset": offset + 48, "q": q, "department": dept, "category": cat, "scope": scope, "focus": focus,
        "tree": tree, "dept_tiles": [(d, registry.url(d.asset_id)) for d in depts],
        "can_edit": _is_manager(request.user, business), "makes": S.vehicle_makes(business),
        "brands": S.brands_for(limit=400),
    })
