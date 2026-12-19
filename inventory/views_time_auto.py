"""Automatic attendance endpoints: phone readings, the phone's config, and the managers' store setup."""
from __future__ import annotations

import json

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from inventory.models import Location
from inventory.services import auto_attendance as AA
from inventory.views_time import _active_biz_id, _attendance_status_context, _can_manage_time_logs


def _payload(request):
    try:
        return json.loads((request.body or b"{}").decode("utf-8") or "{}")
    except ValueError:
        return request.POST


@login_required
@require_http_methods(["GET", "POST"])
def time_auto(request: HttpRequest) -> JsonResponse:
    """GET: should this phone watch its location, and for which store.  POST: one reading."""
    biz_id = _active_biz_id(request)
    if not AA.enabled() or not biz_id:
        return JsonResponse({"ok": True, "watch": False})
    if request.method == "GET":
        store = AA.member_store(request.user, biz_id)
        on = bool(store and AA.store_is_auto(store))
        if not on and store is None:  # managers without a fixed store: any automatic store counts
            on = any(AA.store_is_auto(s) for s in Location.objects.filter(business_id=biz_id))
        st = _attendance_status_context(request.user, biz_id) if on else {}
        return JsonResponse({"ok": True, "watch": on, "store": store.name if store else None,
                             "state": st.get("state"), "is_checked_in": st.get("is_checked_in", False)})
    out = AA.process(request.user, biz_id, _payload(request))
    if out.get("changed"):
        out["status"] = _attendance_status_context(request.user, biz_id)
    return JsonResponse(out)


@login_required
@require_http_methods(["GET", "POST"])
def time_store_setup(request: HttpRequest) -> HttpResponse:
    """Managers: the shop pin, the distance and automatic check-in, per store."""
    biz_id = _active_biz_id(request)
    if not biz_id or not _can_manage_time_logs(request.user, biz_id):
        raise Http404
    stores = list(Location.objects.filter(business_id=biz_id).select_related("attendance_setup",
                                                                             "attendance_setup__updated_by")
                  .order_by("name"))
    if request.method == "POST":
        data = _payload(request)
        try:
            loc = next(s for s in stores if s.id == int(data.get("location_id")))
        except (StopIteration, TypeError, ValueError):
            raise Http404
        auto = data.get("auto")
        try:
            _, changes = AA.save_store(
                loc, user=request.user,
                radius_m=data.get("radius_m") or None,
                lat=data.get("latitude"), lon=data.get("longitude"),
                accuracy_m=AA_int(data.get("accuracy_m")),
                auto=None if auto in (None, "") else str(auto).lower() in ("1", "true", "on", "yes"),
            )
        except ValueError as e:
            return JsonResponse({"ok": False, "message": str(e)}, status=400)
        loc.refresh_from_db()
        return JsonResponse({"ok": True, "changes": changes, "store": _jsonable(AA.store_status(loc))})
    return render(request, "inventory/time_store_setup.html", {
        "stores": [AA.store_status(s) for s in stores], "radius_choices": AA.RADIUS_CHOICES,
        "proposed": AA.PROPOSED_RADIUS_M, "flag_on": AA.enabled(),
    })


def AA_int(v):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def _jsonable(d):
    return {k: (str(v) if v is not None and not isinstance(v, (int, bool, str)) else v) for k, v in d.items()}
