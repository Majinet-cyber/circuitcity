"""Shared offline endpoints.

/api/offline/ping/       authenticated reachability + session check (never cached)
/api/offline/bootstrap/  minimal snapshot the device may keep (this business, this user)
/api/offline/sync/       apply queued operations, exactly once each
/offline/status/         merchant sync details (pending on this device + server conflicts)
/offline-sw.js           the offline service worker (only registered when the flag is on)
"""
from __future__ import annotations

import json
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from inventory.helpers import get_active_business
from tenants.utils import require_business

from . import services
from .flags import offline_enabled, offline_session_hours
from .models import OfflineDevice, SyncOperation


def _is_manager(user, business) -> bool:
    try:
        from tenants.utils_roles import is_manager

        return bool(user.is_superuser or is_manager(user, business))
    except Exception:
        return bool(getattr(user, "is_superuser", False))


def _session(request, business) -> dict:
    return {"business_id": business.pk, "user_id": request.user.pk,
            "offline_until": (timezone.now() + timedelta(hours=offline_session_hours())).isoformat(),
            "server_time": timezone.now().isoformat(),
            "version": getattr(settings, "APP_VERSION", "") or getattr(settings, "BUILD_ID", "")}


def _json(data, status=200):
    r = JsonResponse(data, status=status)
    r["Cache-Control"] = "no-store"
    return r


@never_cache
@require_GET
def ping(request):
    if not request.user.is_authenticated:
        return _json({"ok": True, "authenticated": False})
    business = get_active_business(request)
    if business is None or not offline_enabled(business):
        return _json({"ok": True, "authenticated": True, "enabled": False})
    return _json({"ok": True, "authenticated": True, "enabled": True, **_session(request, business)})


@login_required
@require_business
@never_cache
@require_GET
def bootstrap(request):
    business = get_active_business(request)
    if not offline_enabled(business):
        raise Http404
    from inventory.models_mixed_retail import RetailPaymentMethod, RetailProduct
    from inventory.services import mixed_retail as svc

    products = list(RetailProduct.objects.filter(business=business, is_active=True)
                    .select_related("department", "category").order_by("name")[:5000])
    serials = svc.available_serials(business, [p.pk for p in products if p.track_serials])
    data = {
        **_session(request, business),
        "business": {"name": business.name, "currency": getattr(business, "currency", "") or "MWK"},
        "offline_payment_methods": [c for c in RetailPaymentMethod.choices if c[0] in ("cash", "credit")],
        "products": [{"id": p.pk, "name": p.name, "brand": p.brand, "sku": p.sku, "unit": p.unit,
                      "unit_label": p.get_unit_display(), "price": str(p.selling_price),
                      "stock": f"{p.stock_quantity.normalize():f}", "whole": p.unit in svc.WHOLE_UNITS,
                      "dept": p.department.name if p.department else "",
                      "serials": serials.get(p.pk, []) if p.track_serials else None,
                      "v": p.updated_at.isoformat()} for p in products],
    }
    return _json(data)


@login_required
@require_business
@never_cache
@require_POST
def sync(request):
    business = get_active_business(request)
    if not offline_enabled(business):
        return _json({"ok": False, "code": "disabled", "message": "Offline sync is not switched on for this business."}, 409)
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return _json({"ok": False, "code": "bad_json"}, 400)
    claimed = body.get("business_id")
    if claimed is not None and str(claimed) != str(business.pk):
        # Records made in another workspace stay on the device until that workspace is active.
        return _json({"ok": False, "code": "wrong_business",
                      "message": "These records belong to another business. Switch to it to sync."}, 409)
    if body.get("user_id") is not None and str(body.get("user_id")) != str(request.user.pk):
        return _json({"ok": False, "code": "wrong_user",
                      "message": "These records were made by another account on this device."}, 409)
    device = services.touch_device(business, request.user, body.get("device_id", ""),
                                   app_version=body.get("app_version", ""), pending=body.get("pending"),
                                   failed=body.get("failed"), label=request.META.get("HTTP_USER_AGENT", "")[:120])
    acks = services.apply_batch(business=business, user=request.user, device=device, ops=body.get("ops") or [])
    if device is not None and acks:
        # The phone counted its queue before sending; it drops every record answered here.
        done = len({a["id"] for a in acks if a.get("status") != "waiting"})
        OfflineDevice.objects.filter(pk=device.pk).update(
            last_sync_at=timezone.now(), reported_pending=max(0, device.reported_pending - done))
    conflicts = SyncOperation.objects.filter(business=business, status=SyncOperation.CONFLICT).count()
    return _json({"ok": True, "acks": acks, "conflicts": conflicts, **_session(request, business)})


@login_required
@require_business
def status(request):
    business = get_active_business(request)
    if not offline_enabled(business):
        raise Http404
    manager = _is_manager(request.user, business)
    qs = SyncOperation.objects.filter(business=business)
    if not manager:
        qs = qs.filter(user=request.user)
    ctx = {
        "business": business, "is_manager": manager,
        "conflicts": list(qs.filter(status=SyncOperation.CONFLICT).select_related("user")[:100]),
        "rejected": list(qs.filter(status=SyncOperation.REJECTED).select_related("user")[:50]),
        "recent": list(qs.filter(status=SyncOperation.APPLIED).select_related("user")[:20]),
        "devices": list(OfflineDevice.objects.filter(business=business, **({} if manager else {"user": request.user}))
                        .select_related("user").order_by("-last_seen")[:50]),
    }
    return render(request, "offline/status.html", ctx)


@login_required
@require_business
@require_POST
def resolve(request, op_id: int):
    business = get_active_business(request)
    if not offline_enabled(business) or not _is_manager(request.user, business):
        raise Http404
    op = get_object_or_404(SyncOperation, pk=op_id, business=business)  # other businesses: 404
    if request.POST.get("action") == "retry":
        services.retry_operation(op, user=request.user)
    elif request.POST.get("action") == "dismiss":
        services.dismiss_operation(op, user=request.user, note=request.POST.get("note", ""))
    return redirect("offline:status")


@require_GET
def service_worker(request):
    from pathlib import Path

    from django.contrib.staticfiles import finders

    path = finders.find("js/offline/offline-sw.js") or str(Path(settings.BASE_DIR) / "static/js/offline/offline-sw.js")
    with open(path, encoding="utf-8") as fh:
        body = fh.read().replace("__BUILD__", str(getattr(settings, "BUILD_ID", "") or "dev"))
    r = HttpResponse(body, content_type="application/javascript")
    r["Cache-Control"] = "no-cache, no-store, must-revalidate"
    r["Service-Worker-Allowed"] = "/"
    return r


@require_GET
def fallback(request):
    """Shown by the service worker for pages that were never saved for offline use."""
    return render(request, "offline/offline.html")


# ------------------------------------------------------------------ HQ monitoring
def hq_devices(request):
    """HQ: every phone using offline mode, what it last reported, and conflicts waiting per business."""
    from django.db.models import Count, Q

    from hq.permissions import is_staff_or_superuser

    if not (request.user.is_authenticated and is_staff_or_superuser(request.user)):
        raise Http404
    stale = timezone.now() - timedelta(hours=24)
    devices = (OfflineDevice.objects.select_related("business", "user")
               .order_by("-reported_pending", "-last_seen")[:300])
    by_business = (SyncOperation.objects.values("business_id", "business__name")
                   .annotate(conflicts=Count("id", filter=Q(status=SyncOperation.CONFLICT)),
                             rejected=Count("id", filter=Q(status=SyncOperation.REJECTED)),
                             applied=Count("id", filter=Q(status=SyncOperation.APPLIED)))
                   .order_by("-conflicts", "-rejected"))
    totals = {
        "devices": OfflineDevice.objects.count(),
        "waiting": sum(d.reported_pending for d in OfflineDevice.objects.only("reported_pending")),
        "silent": OfflineDevice.objects.filter(last_seen__lt=stale, reported_pending__gt=0).count(),
        "conflicts": SyncOperation.objects.filter(status=SyncOperation.CONFLICT).count(),
    }
    return render(request, "hq/offline_devices.html", {"devices": devices, "by_business": by_business,
                                                       "totals": totals, "stale": stale,
                                                       "flag_on": bool(getattr(settings, "EMAJINET_OFFLINE", False)),
                                                       "pilot_ids": sorted(getattr(settings, "EMAJINET_OFFLINE_BUSINESS_IDS", []) or [])})
