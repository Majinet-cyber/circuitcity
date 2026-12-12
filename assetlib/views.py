"""Asset library: browse the canonical pictures, build a jersey, upload your own.

Behind EMAJINET_ASSET_LIBRARY (or pilot ids). Read-only except uploads, which
write only MerchantAsset rows for the active business.
"""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.text import slugify
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET, require_http_methods

from . import jerseys, registry
from .flags import asset_library_enabled
from .models import MerchantAsset
from .sanitize import UnsafeUpload, clean_raster, clean_svg


def _business(request):
    from tenants.resolution import resolve_active_business

    business = resolve_active_business(request)
    if business is None or not asset_library_enabled(business):
        raise Http404
    return business


def _is_member(user, business) -> bool:
    if user.is_superuser:
        return True
    from tenants.models import Membership

    return Membership.objects.filter(user=user, business=business, status="ACTIVE").exists()


@login_required
@require_http_methods(["GET", "POST"])
def library(request):
    business = _business(request)
    if not _is_member(request.user, business):
        raise Http404
    if request.method == "POST":
        return _upload(request, business)
    q = (request.GET.get("q") or "").strip()[:60]
    cat = request.GET.get("cat") or ""
    cats = registry.categories()
    if cat and cat not in {c for c, _, _ in cats}:
        cat = ""
    items = registry.search(q, cat or None, limit=400)
    own = MerchantAsset.objects.filter(business=business, is_active=True)[:60]
    return render(request, "assetlib/library.html", {
        "business": business, "items": items, "q": q, "cat": cat, "categories": cats, "own": own,
        "teams_by_group": [(jerseys.GROUP_LABELS[g], [t for t in jerseys.TEAMS if t.group == g])
                           for g in jerseys.GROUP_LABELS],
        "patterns": jerseys.PATTERNS, "kit_types": jerseys.KIT_TYPES, "sizes": jerseys.SIZES,
    })


def _upload(request, business):
    f = request.FILES.get("file")
    name = (request.POST.get("name") or "").strip()[:120]
    if not f or not name:
        messages.error(request, "Choose a picture and give it a name.")
        return redirect("assetlib:library")
    data = f.read(16 * 1024 * 1024 + 1)
    try:
        if f.name.lower().endswith(".svg") or (f.content_type or "").startswith("image/svg"):
            clean, ext, ctype = clean_svg(data), "svg", "image/svg+xml"
        else:
            clean, ext = clean_raster(data)
            ctype = "image/webp"
    except UnsafeUpload as exc:
        messages.error(request, str(exc))
        return redirect("assetlib:library")
    asset = MerchantAsset(business=business, name=name, uploaded_by=request.user, content_type=ctype,
                          category=slugify(request.POST.get("category") or "product")[:40] or "product")
    asset.file.save(f"{slugify(name)[:60] or 'picture'}.{ext}", ContentFile(clean), save=False)
    asset.save()
    messages.success(request, f"{name} saved to your pictures.")
    return redirect("assetlib:library")


@login_required
@require_GET
def search_api(request):
    _business(request)
    q = (request.GET.get("q") or "").strip()[:60]
    cat = request.GET.get("cat") or None
    return JsonResponse({"results": [
        {"id": a.id, "name": a.name, "category": a.category, "url": a.url, "kind": a.kind}
        for a in registry.search(q, cat, limit=50)]})


@login_required
@require_GET
def match_api(request):
    _business(request)
    a = registry.match_product(request.GET.get("name", "")[:200], request.GET.get("brand", "")[:80])
    return JsonResponse({"match": {"id": a.id, "name": a.name, "url": a.url} if a else None})


@require_GET
@cache_control(public=True, max_age=86400)
def jersey(request):
    """Custom-colour jersey. Only #rrggbb colours and known patterns are used."""
    g = request.GET
    team = jerseys.TEAMS_BY_SLUG.get(g.get("team", ""))
    if team and not g.get("p"):
        svg = jerseys.team_jersey_svg(team)
    else:
        svg = jerseys.jersey_svg(g.get("p", ""), g.get("s"), g.get("pattern", "plain"), g.get("t"),
                                 title=(team.name + " jersey") if team else "Jersey")
    resp = HttpResponse(svg, content_type="image/svg+xml")
    resp["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
