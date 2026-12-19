"""
"Make It Yours": managers choose what their business does and which optional
tools it uses. Behind the EMAJINET_MAKE_IT_YOURS flag (or pilot business ids).

Saving only writes BusinessProfile. It never changes business_kind, stock,
prices, sales or money records, so every change can be undone by switching back.
"""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_http_methods

from . import registry as R
from .flags import make_it_yours_enabled
from .models import BusinessProfile
from .resolver import clear_cache, derived_activities, resolve_capabilities

MANAGER_ROLES = ("MANAGER", "BAR_MANAGER")


def _is_manager(user, business) -> bool:
    if user.is_superuser:
        return True
    from tenants.models import Membership

    return Membership.objects.filter(
        user=user, business=business, role__in=MANAGER_ROLES, status="ACTIVE"
    ).exists()


def _groups(enabled, locked):
    out = []
    for gkey, glabel in R.GROUP_LABELS.items():
        items = [
            {
                "key": c.key,
                "label": c.label,
                "description": c.description,
                "on": c.key in enabled,
                "locked": c.core or c.key in locked,
                "requires": [R.CAPABILITIES[r].label for r in c.requires],
            }
            for c in R.CAPABILITIES.values()
            if c.group == gkey
        ]
        out.append({"key": gkey, "label": glabel, "items": items})
    return out


@login_required
@require_http_methods(["GET", "POST"])
def make_it_yours(request):
    from tenants.resolution import resolve_active_business

    business = resolve_active_business(request)
    if business is None:
        return redirect("tenants:choose_business")
    if not make_it_yours_enabled(business):
        raise Http404()
    if not _is_manager(request.user, business):
        return HttpResponseForbidden("Only managers can change the business setup.")

    if request.method == "POST":
        return _save(request, business)

    caps = resolve_capabilities(business, use_cache=False)
    home_default = set(derived_activities(business))
    activities = [
        {
            "key": a.key,
            "label": a.label,
            "description": a.description,
            "on": a.key in caps.activities,
            "home": a.key in home_default,
            "kind": a.kind,
        }
        for a in R.ACTIVITIES.values()
    ]
    return render(request, "capabilities/make_it_yours.html", {
        "business": business,
        "caps": caps,
        "activities": activities,
        "groups": _groups(caps.enabled, locked=set()),
    })


def _save(request, business):
    chosen = [a for a in request.POST.getlist("activities") if a in R.ACTIVITIES]
    if not chosen:
        messages.error(request, "Choose at least one thing your business does.")
        return redirect("capabilities:make_it_yours")
    # Keep the business's home activities first so its main experience leads.
    home = [a for a in derived_activities(business) if a in chosen]
    activities = home + [a for a in chosen if a not in home]

    wanted = set(request.POST.getlist("capabilities"))
    # What the chosen activities give by default, without any merchant choices.
    from .resolver import compute_capabilities

    kind = (business.business_kind or "").lower()
    defaults = compute_capabilities(kind, activities, {})
    overrides = {}
    for key, cap in R.CAPABILITIES.items():
        if cap.core:
            continue
        want = key in wanted
        if want != (key in defaults):
            overrides[key] = want

    with transaction.atomic():
        profile, _ = BusinessProfile.objects.select_for_update().get_or_create(business=business)
        before = (list(profile.activities), dict(profile.capability_overrides))
        profile.activities = activities
        profile.capability_overrides = overrides
        profile.registry_version = R.VERSION
        profile.updated_by = request.user
        profile.save()

    clear_cache(business)
    try:
        from audit.utils import log_audit

        log_audit(
            request, "UPDATE", "BusinessProfile", str(profile.pk),
            f"Business setup changed. Activities {before[0]} -> {activities}; "
            f"tool choices {before[1]} -> {overrides}",
        )
    except Exception:
        pass
    messages.success(request, "Saved. Your records are unchanged; only the tools on offer changed.")
    return redirect("capabilities:make_it_yours")


@require_GET
def recommend_api(request):
    """Signup helper: suggest a business type from a free-text description.

    Pure computation over the registry (no records read or written), so it is
    open to signed-out visitors on signup. 404 while EMAJINET_ONBOARDING_V2 is off.
    """
    from django.conf import settings as dj_settings
    from django.http import Http404, JsonResponse

    from capabilities.registry import ACTIVITIES
    from capabilities.taxonomy import recommend
    from tenants.services.business_kind import CANONICAL_BUSINESS_KINDS

    if not getattr(dj_settings, "EMAJINET_ONBOARDING_V2", False):
        raise Http404
    from capabilities.registry import REVENUE_MODELS

    text = (request.GET.get("q") or "").strip()[:300]
    acts = [a for a in (request.GET.get("acts") or "").split(",") if a in ACTIVITIES and a != "other"][:20]
    revs = [r for r in (request.GET.get("rev") or "").split(",") if r in REVENUE_MODELS][:15]
    stock = {"yes": True, "no": False}.get(request.GET.get("stock") or "")
    if len(text) < 3 and not acts:
        return JsonResponse({"ok": True, "home_kind": None, "activities": []})
    answers = {"keeps_stock": stock} if stock is not None else None
    rec = recommend(description=text, offerings=acts, revenue_models=revs, answers=answers)
    if rec.unmatched_text and not acts:
        return JsonResponse({"ok": True, "home_kind": None, "activities": []})
    kind = rec.home_kind if rec.home_kind in CANONICAL_BUSINESS_KINDS else None
    labels = [ACTIVITIES[a].label for a in rec.activities if a in ACTIVITIES and a != "other"][:4]
    return JsonResponse({
        "ok": True,
        "home_kind": kind,
        "home_label": CANONICAL_BUSINESS_KINDS[kind]["display_name"] if kind else None,
        "activities": labels,
        "stock_tools": "inventory" in rec.capabilities,
    })
