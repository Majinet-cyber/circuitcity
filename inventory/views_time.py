# inventory/views_time.py
from __future__ import annotations

import json
import math
from decimal import Decimal, InvalidOperation
from typing import Optional, Dict, List, Tuple
from collections import defaultdict
from datetime import timedelta, datetime

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import (
    HttpRequest,
    HttpResponse,
    JsonResponse,
    HttpResponseBadRequest,
    StreamingHttpResponse,
)
from django.db import transaction
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from tenants.models import Membership
from tenants.utils import get_active_business, require_business
from .models import Location
from .models_attendance import TimeLog
import logging

logger = logging.getLogger(__name__)

User = get_user_model()

# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------


def _active_biz_id(request: HttpRequest) -> Optional[int]:
    """Get the active business ID from request."""
    biz = get_active_business(request)
    return biz.id if biz else None


def _wants_json(request: HttpRequest) -> bool:
    h = request.headers
    if h.get("X-Requested-With") == "XMLHttpRequest":
        return True
    ct = h.get("Content-Type") or ""
    accept = h.get("Accept") or ""
    return "application/json" in ct or "application/json" in accept


def _agent_default_location(request: HttpRequest) -> Optional[Location]:
    biz_id = _active_biz_id(request)
    if not biz_id:
        return None
    mem = Membership.objects.filter(user=request.user, business_id=biz_id).select_related("location").first()
    if mem and getattr(mem, "location_id", None):
        return mem.location
    qs = Location.objects.filter(business_id=biz_id).order_by("id")
    return qs.filter(name__icontains="store").first() or qs.first()


def _can_manage_time_logs(user, biz_id: Optional[int]) -> bool:
    if not user or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    if not biz_id:
        return False
    role = (
        Membership.objects.filter(user=user, business_id=biz_id, status="ACTIVE")
        .values_list("role", flat=True)
        .first()
    )
    return str(role or "").strip().upper() in {"OWNER", "ADMIN", "MANAGER", "SUPERVISOR", "FINANCE"}


def _decimal_or_none(value) -> Optional[Decimal]:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _int_or_none(value) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return max(int(round(float(value))), 0)
    except (TypeError, ValueError):
        return None


def _distance_m(lat1, lon1, lat2, lon2) -> int:
    radius_m = 6371000
    p1 = math.radians(float(lat1))
    p2 = math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(radius_m * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))))


def _attendance_location(biz_id: int) -> Optional[Location]:
    qs = Location.objects.filter(business_id=biz_id).order_by("id")
    return qs.filter(is_default=True).first() or qs.first()


def _active_shift_start(user, biz_id: int, start, end) -> Optional[TimeLog]:
    latest = (
        TimeLog.objects.filter(business_id=biz_id, user=user, ts__gte=start, ts__lt=end)
        .order_by("-ts", "-id")
        .first()
    )
    if latest and latest.kind == "ARRIVAL":
        return latest
    return None


def _attendance_status_context(user, biz_id: Optional[int], start=None, end=None) -> Dict[str, object]:
    """The signed-in person's shift right now, from the attendance engine."""
    from inventory.services import attendance as A

    now = timezone.now()
    base = {"server_now": timezone.localtime().isoformat(), "state": "off", "state_label": A.STATE_LABELS["off"],
            "is_checked_in": False, "checked_in_since": None, "active_work_seconds": 0,
            "break_seconds": 0, "away_seconds": 0, "offsite_seconds": 0, "actions": A.allowed_actions("off"),
            "needs_review": False, "status_text": "You are not clocked in"}
    if not biz_id:
        base.update(status_text="No active business selected", actions=[])
        return base
    shift = A.current_shift(TimeLog, user, biz_id, now)
    stale = None if shift else A.stale_open_shift(TimeLog, user, biz_id, now)
    if stale:
        base["needs_review"] = True
        base["review_since"] = timezone.localtime(stale.started_at).isoformat()
    if not shift:
        if start is None:
            start, end = _day_bounds()
        evs = list(TimeLog.objects.filter(business_id=biz_id, user=user,
                                          ts__gte=start - timedelta(hours=A.LOOKBACK_HOURS), ts__lt=end)
                   .order_by("ts", "id"))
        base["active_work_seconds"] = A.window_summary(evs, start, end, now)["worked"]
        if stale:
            base["status_text"] = (f"Your shift from {timezone.localtime(stale.started_at):%a %d %b %H:%M} was never "
                                   "clocked out. Your manager will review it. You can clock in for today.")
        return base
    since = timezone.localtime(shift.started_at)
    base.update({
        "state": shift.state, "state_label": A.STATE_LABELS.get(shift.state, shift.state),
        "is_checked_in": True, "checked_in_since": since.isoformat(),
        "active_work_seconds": shift.worked_seconds,
        "break_seconds": shift.totals.get("break", 0), "away_seconds": shift.totals.get("away", 0),
        "offsite_seconds": shift.totals.get("offsite", 0),
        "actions": A.allowed_actions(shift.state),
        "status_text": f"{A.STATE_LABELS.get(shift.state)} since you clocked in at {since:%H:%M}",
    })
    return base


def _geo_for_location(location: Optional[Location], lat: Optional[Decimal], lon: Optional[Decimal]) -> Dict[str, object]:
    if lat is None or lon is None:
        return {"status": "No GPS", "distance_m": None}
    if not location or location.latitude is None or location.longitude is None:
        return {"status": "No Location Configured", "distance_m": None}
    distance = _distance_m(lat, lon, location.latitude, location.longitude)
    radius = int(getattr(location, "geofence_radius_m", None) or 150)
    return {"status": "Inside Zone" if distance <= radius else "Outside Zone", "distance_m": distance}


def _location_payload(location: Optional[Location]) -> Dict[str, object]:
    return {
        "name": getattr(location, "name", None),
        "radius_m": getattr(location, "geofence_radius_m", None),
        "latitude": str(location.latitude) if location and location.latitude is not None else None,
        "longitude": str(location.longitude) if location and location.longitude is not None else None,
    }


def _parse_local_date(s: str | None) -> Optional[datetime]:
    if not s:
        return None
    try:
        # Treat as local date (no tz); convert to aware at local midnight
        y, m, d = [int(x) for x in s.split("-")]
        dt = datetime(y, m, d, 0, 0, 0)
        # localize to current timezone
        return timezone.make_aware(dt, timezone.get_current_timezone())
    except Exception:
        return None


def _day_bounds(now=None) -> Tuple[timezone.datetime, timezone.datetime]:
    """Start/end for 'today' in local tz."""
    now = now or timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return start, end


def _range_bounds(request: HttpRequest) -> Tuple[timezone.datetime, timezone.datetime]:
    """
    Choose a time window:
      - `day=YYYY-MM-DD` → that calendar day
      - or `from=YYYY-MM-DD` & `to=YYYY-MM-DD` (inclusive of 'to' day)
      - else → today
    """
    day = _parse_local_date(request.GET.get("day"))
    if day:
        start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        return start, end

    from_d = _parse_local_date(request.GET.get("from"))
    to_d = _parse_local_date(request.GET.get("to"))
    if from_d and to_d:
        start = from_d.replace(hour=0, minute=0, second=0, microsecond=0)
        end = to_d.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        return start, end

    return _day_bounds()


def _serialize_log(row: TimeLog) -> Dict[str, object]:
    u = getattr(row, "user", None)
    loc = getattr(row, "location", None)
    return {
        "id": getattr(row, "id", None),
        "ts": timezone.localtime(getattr(row, "ts")).isoformat() if getattr(row, "ts", None) else None,
        "kind": getattr(row, "kind", None),
        "user": (
            getattr(u, "get_full_name", lambda: "")() or getattr(u, "username", None) or getattr(u, "email", None)
        ),
        "user_id": getattr(u, "id", None),
        "location": getattr(loc, "name", None),
        "lat": getattr(row, "lat", None),
        "lon": getattr(row, "lon", None),
        "accuracy_m": getattr(row, "accuracy_m", None),
        "distance_m": getattr(row, "distance_m", None),
        "geofence": getattr(row, "geofence_status", None) or getattr(row, "geo_status", None),
        "note": getattr(row, "note", None),
    }


def _format_seconds(seconds: int) -> str:
    seconds = max(int(seconds or 0), 0)
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def _geo_label(ev: Optional[TimeLog]) -> Tuple[str, str]:
    if not ev or (getattr(ev, "lat", None) in (None, "") and getattr(ev, "lon", None) in (None, "")):
        return "No GPS", "muted"
    raw = getattr(ev, "geofence_status", None) or getattr(ev, "geo_status", None)
    raw_s = str(raw or "").strip().lower()
    if raw_s in {"inside", "inside zone", "in", "true", "1", "ok", "within"}:
        return "Inside Zone", "ok"
    if raw_s in {"outside", "outside zone", "out", "false", "0"}:
        return "Outside Zone", "warn"
    if raw_s in {"no gps", "no location configured"}:
        return str(raw or "No GPS"), "muted"
    return "Unknown Zone", "info"


# ---------------------------------------------------------------------
# Agent check-in page (session flags drive client clocks)
# ---------------------------------------------------------------------


@login_required
@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
def time_checkin(request: HttpRequest) -> HttpResponse:
    # The active business is enforced by require_business in inventory/urls.py.

    biz_id = _active_biz_id(request)
    location = _agent_default_location(request)

    if request.method == "GET":
        ctx = {
            "location": location,
            "shift_on": bool(request.session.get("shift_on", False)),
            "shift_started_at": request.session.get("shift_started_at", None),
        }
        return render(request, "inventory/time_checkin.html", ctx)

    # POST (form or JSON)
    kind: str = "ARRIVAL"
    lat: Optional[str] = None
    lon: Optional[str] = None

    if (request.headers.get("Content-Type") or "").startswith("application/json"):
        try:
            import json

            payload = json.loads((request.body or b"").decode("utf-8") or "{}")
        except Exception:
            if _wants_json(request):
                return HttpResponseBadRequest("Invalid JSON payload")
            messages.error(request, "Check-in failed: invalid data.")
            return redirect("inventory:time_checkin")

        kind = (payload.get("type") or payload.get("kind") or "ARRIVAL").upper()
        lat = payload.get("lat")
        lon = payload.get("lon")
        location_id = payload.get("location_id")
        if location_id:
            try:
                location = Location.objects.get(id=location_id, business_id=biz_id)
            except Location.DoesNotExist:
                pass
    else:
        kind = (request.POST.get("type") or request.POST.get("kind") or "ARRIVAL").upper()
        lat = request.POST.get("lat") or None
        lon = request.POST.get("lon") or None
        loc_id = request.POST.get("location_id")
        if loc_id:
            try:
                location = Location.objects.get(id=loc_id, business_id=biz_id)
            except Location.DoesNotExist:
                pass

    if kind not in {"ARRIVAL", "DEPARTURE"}:
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": "Invalid check-in type."}, status=400)
        messages.error(request, "Invalid check-in type.")
        return redirect("inventory:time_checkin")

    tl = TimeLog.objects.create(
        business_id=biz_id,
        user=request.user,
        location=location,
        kind=kind,
        lat=lat,
        lon=lon,
    )

    # session flags to drive client clocks
    if kind == "ARRIVAL":
        if not request.session.get("shift_on", False):
            request.session["shift_on"] = True
            request.session["shift_started_at"] = timezone.now().isoformat()
    else:  # DEPARTURE
        request.session["shift_on"] = False
        request.session.pop("shift_started_at", None)

    if _wants_json(request):
        return JsonResponse(
            {
                "ok": True,
                "log": {
                    "id": tl.id,
                    "ts": timezone.localtime(tl.ts).isoformat(),
                    "kind": tl.kind,
                    "location": getattr(location, "name", None),
                    "lat": tl.lat,
                    "lon": tl.lon,
                },
                "adjustment": {"bonus": 0, "deduction": 0, "net": 0},
                "shift_on": bool(request.session.get("shift_on", False)),
                "shift_started_at": request.session.get("shift_started_at"),
                "message": "Recorded.",
            }
        )

    messages.info(request, f"{kind.title()} recorded.")
    return redirect("inventory:my_time_logs")


@login_required
@require_http_methods(["POST"])
def time_attendance_action(request: HttpRequest) -> JsonResponse:
    """
    One endpoint for every attendance action. The engine decides what is
    allowed from the current state; server time is always used.
    GPS checks never clock anyone out: leaving the zone is recorded as
    "away" and coming back as "return", and only when the shift is on duty.
    """
    from inventory.services import attendance as A

    biz_id = _active_biz_id(request)
    if not biz_id:
        return JsonResponse({"ok": False, "error": "no_active_business"}, status=400)
    try:
        payload = json.loads((request.body or b"{}").decode("utf-8") or "{}")
    except ValueError:
        payload = request.POST
    raw = str(payload.get("action") or payload.get("kind") or "").strip().upper()
    kind = A.ACTION_ALIASES.get(raw)
    if not kind:
        return JsonResponse({"ok": False, "error": "invalid_action"}, status=400)

    from inventory.services import auto_attendance as AA

    lat = _decimal_or_none(payload.get("latitude") or payload.get("lat"))
    lon = _decimal_or_none(payload.get("longitude") or payload.get("lon") or payload.get("lng"))
    # The person's own store (membership, current shift, the fence they stand in), never "the first store".
    location = AA.member_store(request.user, biz_id, lat=lat, lon=lon)
    if location is None or location.latitude is None or location.longitude is None:
        # Their store has no pin yet: keep the previous behaviour (the business's default store) for
        # manual actions. Automatic check-in never does this; it only uses stores a manager set up.
        location = _attendance_location(biz_id) or location
    auto_store = AA.enabled() and AA.store_is_auto(location)
    accuracy_m = _int_or_none(payload.get("accuracy") or payload.get("accuracy_m"))
    geo = _geo_for_location(location, lat, lon)

    def reply(extra=None, status=200):
        body = {"ok": status == 200, "status": _attendance_status_context(request.user, biz_id),
                "location": _location_payload(location), "geofence": geo, "auto_checked_out": False}
        body.update(extra or {})
        return JsonResponse(body, status=status)

    with transaction.atomic():
        # Serialise this person's actions so a double tap cannot create two events.
        list(TimeLog.objects.select_for_update().filter(business_id=biz_id, user=request.user)
             .order_by("-ts", "-id")[:1])
        shift = A.current_shift(TimeLog, request.user, biz_id)
        state = shift.state if shift else "off"
        note_parts = []

        if kind == "GPS_CHECK":
            if state not in ("on_duty", "away"):
                return reply({"message": "No active shift."})
            if geo["status"] == "No GPS":
                return reply({"warning": "Enable location to verify attendance zone."})
            if geo["status"] == "No Location Configured":
                return reply({"message": "No change."})
            last = shift.events[-1] if shift and shift.events else None
            if state == "on_duty" and geo["status"] == "Outside Zone":
                kind, note_parts = "AWAY", ["Left the attendance zone (GPS)"]
            elif (state == "away" and geo["status"] != "Outside Zone" and last is not None
                  and "(GPS)" in (last.note or "")):
                kind, note_parts = "RETURN", ["Back in the attendance zone (GPS)"]
            else:
                return reply({"message": "No change."})

        if kind == "ARRIVAL" and auto_store:
            return reply({"error": "auto_only",
                          "message": f"Check-in at {location.name} is automatic: open Emajinet when you arrive, "
                                     "with location allowed."}, status=409)
        if kind in ("AWAY", "RETURN") and auto_store and state in ("on_duty", "away"):
            return reply({"error": "auto_only",
                          "message": "Leaving and coming back are recorded automatically at this shop."}, status=409)

        if kind not in A.TRANSITIONS.get(state, {}):
            errors = {"ARRIVAL": "already_checked_in", "DEPARTURE": "not_checked_in"}
            return reply({"error": errors.get(kind, "not_allowed_now"),
                          "message": f"You can't '{A.ACTION_LABELS.get(kind, kind).lower()}' while "
                                     f"{A.STATE_LABELS.get(state, state).lower()}."}, status=409)

        client_note = str(payload.get("note") or "").strip()
        if client_note:
            note_parts.append(client_note[:200])
        if kind == "OFFSITE" and not client_note:
            return reply({"error": "reason_required", "message": "Say where you are going for off-site work."},
                         status=400)
        if not location:
            note_parts.append("No attendance location configured.")
        log = TimeLog.objects.create(
            business_id=biz_id, user=request.user, location=location, kind=kind, lat=lat, lon=lon,
            accuracy_m=accuracy_m, distance_m=geo["distance_m"], geofence_status=geo["status"],
            note=" ".join(note_parts), source="auto" if note_parts[:1] and "(GPS)" in note_parts[0] else "manual",
        )

    if kind == "ARRIVAL":
        request.session["shift_on"] = True
        request.session["shift_started_at"] = timezone.now().isoformat()
    elif kind == "DEPARTURE":
        request.session["shift_on"] = False
        request.session.pop("shift_started_at", None)
    return reply({"log": _serialize_log(log), "message": f"{A.ACTION_LABELS[kind]} recorded at "
                                                         f"{timezone.localtime(log.ts):%H:%M}."})


@login_required
def my_time_logs(request: HttpRequest) -> HttpResponse:
    # The active business is enforced by require_business in inventory/urls.py.

    biz_id = _active_biz_id(request)
    logs = (
        TimeLog.objects.filter(business_id=biz_id, user=request.user).select_related("location").order_by("-ts")[:200]
    )
    return render(request, "inventory/time_logs.html", {"logs": logs})


# ---------------------------------------------------------------------
# Manager view: collect per-agent work/idle + latest log
# ---------------------------------------------------------------------


def _pair_work_seconds(events: List[TimeLog], now_local) -> Tuple[int, bool, Optional[str]]:
    """
    Given ordered TimeLogs for a user in a window, compute total work seconds.
    Returns: (work_secs, on_shift, last_ts_iso)
    """
    work = 0
    on_shift = False
    start = None
    last_ts_iso = None

    for e in events:
        last_ts_iso = timezone.localtime(e.ts).isoformat()
        if e.kind == "ARRIVAL":
            if start is None:
                start = e.ts
            on_shift = True
        elif e.kind == "DEPARTURE":
            if start is not None:
                work += int((e.ts - start).total_seconds())
                start = None
            on_shift = False

    if start is not None:
        work += int((now_local - start).total_seconds())
        on_shift = True

    return max(work, 0), on_shift, last_ts_iso


def _scheduled_start(biz_id: int, day, location_id=None):
    """Scheduled start for that weekday from the business's working hours, or 08:00."""
    from datetime import time as _time
    try:
        from timelogs.models import WorkingHours

        qs = WorkingHours.objects.filter(business_id=biz_id, is_active=True)
        wh = (qs.filter(location_id=location_id, day_of_week=day.weekday()).first() if location_id else None) \
            or qs.filter(day_of_week=day.weekday()).first() or qs.filter(day_of_week__isnull=True).first()
        if wh and wh.scheduled_start:
            return wh.scheduled_start, True
    except Exception:
        pass
    return _time(8, 0), False


def _collect_manager_overview(
    biz_id: int,
    start: timezone.datetime,
    end: timezone.datetime,
    expected_shift_seconds: int,
    *,
    visible_user_id: Optional[int] = None,
) -> Dict[str, object]:
    """
    Per-person attendance for [start, end), from real intervals only:
    worked (on duty + approved off-site), breaks, recorded time away,
    open shifts and shifts that need a manager's review.
    """
    from inventory.services import attendance as A

    now = timezone.now()
    now_local = timezone.localtime(now)
    attendance_location = _attendance_location(biz_id)
    span = max(1.0, (end - start).total_seconds())

    members = (Membership.objects.filter(business_id=biz_id, status="ACTIVE")
               .select_related("user", "location").order_by("user__first_name", "user__username"))
    if visible_user_id:
        members = members.filter(user_id=visible_user_id)
    events = (TimeLog.objects.filter(business_id=biz_id, ts__gte=start - timedelta(hours=A.LOOKBACK_HOURS), ts__lt=end)
              .select_related("user", "location").order_by("user_id", "ts", "id"))
    if visible_user_id:
        events = events.filter(user_id=visible_user_id)
    by_user: Dict[int, List[TimeLog]] = defaultdict(list)
    for ev in events:
        by_user[ev.user_id].append(ev)

    day = timezone.localtime(start).date()
    single_day = (end - start) <= timedelta(days=1)
    grace = 15
    agents, rows = [], []
    k = {"present": 0, "late": 0, "active": 0, "completed": 0, "review": 0, "on_break": 0, "away": 0,
         "at_shop": 0, "offsite_now": 0, "work": 0, "idle": 0, "break": 0, "offsite": 0}
    seen_users = set()

    # People who clocked in here but have no active membership row (the owner, or staff since
    # removed) still worked: their time is counted, never silently dropped from the totals.
    from types import SimpleNamespace

    member_ids = {m.user_id for m in members}
    extra = [SimpleNamespace(user=evs_[0].user, user_id=uid, location=None, location_id=None, role="")
             for uid, evs_ in by_user.items() if uid not in member_ids and evs_]
    for m in list(members) + extra:
        u = m.user
        if u.id in seen_users:
            continue
        seen_users.add(u.id)
        evs = by_user.get(u.id, [])
        w = A.window_summary(evs, start, end, now)
        name = u.get_full_name() or u.username or u.email or f"User {u.id}"
        first_in, last_out = w["first_in"], w["last_out"]
        late_minutes, sched_label = 0, ""
        if single_day:
            sched, configured = _scheduled_start(biz_id, day, m.location_id)
            sched_dt = timezone.make_aware(datetime.combine(day, sched), timezone.get_current_timezone())
            sched_label = sched.strftime("%H:%M") + ("" if configured else " (default)")
            if first_in and first_in > sched_dt + timedelta(minutes=grace):
                late_minutes = int((first_in - sched_dt).total_seconds() // 60)
        state = w["state"] if w["open"] else "off"
        if w["needs_review"] and not w["open"]:
            status_label, tone = "Needs review", "warn"
        elif w["open"]:
            status_label = "Active" if state == "on_duty" else A.STATE_LABELS.get(state, "Active")
            tone = {"on_duty": "ok", "break": "info", "away": "warn", "offsite": "info"}.get(state, "ok")
        elif last_out or (first_in and not w["open"]):
            status_label, tone = "Checked Out", "info"
        else:
            status_label, tone = "Not in", "muted"

        if first_in:
            k["present"] += 1
        if late_minutes:
            k["late"] += 1
        if w["open"]:
            k["active"] += 1
        if w["open"] and state == "on_duty":
            k["at_shop"] += 1
        if w["open"] and state == "offsite":
            k["offsite_now"] += 1
        if state == "break":
            k["on_break"] += 1
        if state == "away":
            k["away"] += 1
        if w["needs_review"]:
            k["review"] += 1
        if last_out and not w["open"]:
            k["completed"] += 1
        k["work"] += w["worked"]; k["idle"] += w["away"]; k["break"] += w["break"]; k["offsite"] += w["offsite"]

        timeline = [{"state": iv["state"], "left": round((iv["start"] - start).total_seconds() / span * 100, 2),
                     "width": max(0.4, round((iv["end"] - iv["start"]).total_seconds() / span * 100, 2)),
                     "from": timezone.localtime(iv["start"]).strftime("%H:%M"),
                     "to": "now" if iv.get("open") else timezone.localtime(iv["end"]).strftime("%H:%M"),
                     "label": A.STATE_LABELS.get(iv["state"], iv["state"])} for iv in w["intervals"]]
        pct = 0 if expected_shift_seconds <= 0 else min(100, int(round(w["worked"] / expected_shift_seconds * 100)))
        last_ev = evs[-1] if evs else None
        geo_label, geo_tone = _geo_label(last_ev)
        last_fix = next((e for e in reversed(evs) if e.lat is not None), None)
        since_ev = next((e for e in reversed(evs) if e.kind in A.STATE_OF_KIND), None) if w["open"] else None
        agent = {
            "user_id": u.id, "name": name, "email": u.email, "location": getattr(m.location, "name", None),
            "role": (m.role or "").title(),
            "work_secs": w["worked"], "idle_secs": w["away"], "break_secs": w["break"], "offsite_secs": w["offsite"],
            "on_shift": w["open"], "state": state, "pct": pct,
            "color": "success" if pct >= 80 else "primary" if pct >= 50 else "warning" if pct >= 25 else "danger",
            "last_ts": timezone.localtime(last_ev.ts).isoformat() if last_ev else None,
            "latest_kind": getattr(last_ev, "kind", None),
            "latest_ts": timezone.localtime(last_ev.ts).isoformat() if last_ev else None,
            "latest_geofence": getattr(last_ev, "geofence_status", None) if last_ev else None,
            "latest_note": getattr(last_ev, "note", None) if last_ev else None,
            "timeline": timeline, "needs_review": w["needs_review"],
        }
        agents.append(agent)
        rows.append({
            "user_id": u.id, "staff": name, "email": u.email, "role": agent["role"],
            "check_in": timezone.localtime(first_in).isoformat() if first_in else None,
            "check_out": timezone.localtime(last_out).isoformat() if last_out else None,
            "scheduled": sched_label,
            "worked_seconds": w["worked"], "worked_label": A.fmt_secs(w["worked"]),
            "idle_seconds": w["away"], "idle_label": A.fmt_secs(w["away"]),
            "break_label": A.fmt_secs(w["break"]), "offsite_label": A.fmt_secs(w["offsite"]),
            "late_minutes": late_minutes, "late_label": f"{late_minutes}m late" if late_minutes else ("On time" if first_in else "-"),
            "late_tone": "warn" if late_minutes else "ok",
            "status": status_label, "status_tone": tone, "needs_review": w["needs_review"],
            "gps_zone": geo_label, "gps_tone": geo_tone,
            "distance_m": getattr(last_ev, "distance_m", None) if last_ev else None,
            "distance_label": f"{last_ev.distance_m}m" if last_ev and last_ev.distance_m is not None else "-",
            "notes": getattr(last_ev, "note", "") if last_ev else "",
            "timeline": timeline, "on_shift": w["open"], "state": state,
            "branch": getattr(m.location, "name", None) or getattr(getattr(last_ev, "location", None), "name", None),
            "since": timezone.localtime(since_ev.ts).isoformat() if since_ev else None,
            "since_secs": int((now - since_ev.ts).total_seconds()) if since_ev else 0,
            "last_fix": timezone.localtime(last_fix.ts).isoformat() if last_fix else None,
            "events": [{"kind": e.kind, "label": A.ACTION_LABELS.get(e.kind, e.kind),
                        "ts": timezone.localtime(e.ts).isoformat(), "zone": e.geofence_status or "",
                        "note": e.note or ""} for e in evs if e.ts >= start][-30:],
        })

    order = {"Needs review": 0, "Active": 1, "On break": 1, "Away from premises": 1, "Off-site work": 1,
             "Checked Out": 2, "Not in": 3}
    agents.sort(key=lambda a: (not a["on_shift"], a["name"]))
    rows.sort(key=lambda r: (order.get(r["status"], 2), r["staff"]))
    raw_qs = TimeLog.objects.filter(business_id=biz_id, ts__gte=start, ts__lt=end)
    if visible_user_id:
        raw_qs = raw_qs.filter(user_id=visible_user_id)
    raw_logs = [_serialize_log(r) for r in raw_qs.select_related("user", "location").order_by("-ts")[:200]]
    hours = []
    if single_day:
        for h in range(0, 25, 3):
            hours.append({"label": f"{h:02d}:00", "left": round(h / 24 * 100, 2)})
    return {
        "now": now_local.isoformat(), "window_start": start.isoformat(), "window_end": end.isoformat(),
        "expected_shift_seconds": expected_shift_seconds, "agents": agents, "attendance_rows": rows,
        "raw_logs": raw_logs, "timeline_hours": hours, "single_day": single_day,
        "now_left": round(max(0, min(1, (now - start).total_seconds() / span)) * 100, 2),
        "attendance_location": {
            "name": getattr(attendance_location, "name", None),
            "radius_m": getattr(attendance_location, "geofence_radius_m", None),
            "latitude": str(attendance_location.latitude) if attendance_location and attendance_location.latitude is not None else None,
            "longitude": str(attendance_location.longitude) if attendance_location and attendance_location.longitude is not None else None,
        },
        "kpis": {
            "present_today": k["present"], "late_today": k["late"], "active_shifts": k["active"],
            "completed_shifts": k["completed"], "no_checkout": k["review"], "needs_review": k["review"],
            "on_break": k["on_break"], "away_now": k["away"], "at_shop": k["at_shop"],
            "offsite_now": k["offsite_now"],
            "total_hours_worked": A.fmt_secs(k["work"]), "total_idle_time": A.fmt_secs(k["idle"]),
            "total_break_time": A.fmt_secs(k["break"]), "total_offsite_time": A.fmt_secs(k["offsite"]),
            "total_work_seconds": k["work"], "total_idle_seconds": k["idle"],
        },
    }


# ---------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------


@login_required
@require_http_methods(["GET"])
def time_logs_page(request: HttpRequest) -> HttpResponse:
    """
    Managers see ALL agent rows + batteries. Page renders even when empty.
    Note: @require_business is applied in urls.py, so no need to call it here.
    """
    bid = _active_biz_id(request)
    if not bid:
        # Fallback: render empty page if no business context
        return render(
            request, "inventory/time_logs.html", {"active_tab": "time_logs", "logs": [], "agents": [], "batteries": []}
        )

    start, end = _range_bounds(request)
    shift_h = int(request.GET.get("shift_hours", "8") or 8)
    expected = max(0, shift_h) * 3600
    can_manage = _can_manage_time_logs(request.user, bid)
    visible_user_id = None if can_manage else request.user.id

    try:
        data = _collect_manager_overview(bid, start, end, expected, visible_user_id=visible_user_id)
    except Exception:
        # Never show a failure as plausible zeros: log it and tell the manager it didn't load.
        logger.exception("time_logs_page: overview failed for business %s", bid)
        data = {
            "load_error": True,
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "expected_shift_seconds": expected,
            "agents": [],
            "attendance_rows": [],
            "raw_logs": [],
            "attendance_location": {"name": None, "radius_m": None, "latitude": None, "longitude": None},
            "kpis": {
                "present_today": 0,
                "late_today": 0,
                "active_shifts": 0,
                "completed_shifts": 0,
                "no_checkout": 0,
                "total_hours_worked": "0m",
                "total_idle_time": "0m",
            },
        }

    data["active_tab"] = "time_logs"  # ✅ For sidebar nav highlighting
    data["can_manage_time_logs"] = can_manage
    data["attendance_status"] = _attendance_status_context(request.user, bid, start, end)
    from inventory.services import auto_attendance as AA

    my_store = AA.member_store(request.user, bid)
    data["auto"] = {"flag": AA.enabled(), "on": AA.enabled() and AA.store_is_auto(my_store),
                    "store": my_store.name if my_store else None}
    if can_manage and AA.enabled():
        stores = [AA.store_status(s) for s in Location.objects.filter(business_id=bid)]
        data["auto"]["stores_on"] = sum(1 for x in stores if x["auto"])
        data["auto"]["stores_need_setup"] = sum(1 for x in stores if not x["auto"])
    from inventory.services import attendance_policy as P, attendance_report as R

    data["reports_on"] = R.enabled()
    if P.enabled():
        from inventory.models_attendance import AttendanceAdjustment as Adj

        waiting = Adj.objects.filter(business_id=bid, status__in=(Adj.PROPOSED, Adj.DISPUTED))
        data["policy_decider"] = P.can_decide(request.user, bid)
        if not data["policy_decider"]:
            waiting = waiting.filter(user=request.user)
        data["reviews_waiting"] = waiting.count()
        data["policy_on"] = True
    return render(request, "inventory/time_logs.html", data)


# ---------------------------------------------------------------------
# JSON APIs
# ---------------------------------------------------------------------


@login_required
@require_http_methods(["GET"])
def time_logs_api(request: HttpRequest) -> JsonResponse:
    """
    Optional drill-down: ?user_id=123 returns last 30 logs for that user in the window.
    Otherwise returns the same overview payload as the page (agents + batteries).
    Note: @require_business is applied in urls.py, so no need to call it here.
    """
    bid = _active_biz_id(request)
    if not bid:
        return JsonResponse({"ok": False, "error": "no_active_business"}, status=400)

    start, end = _range_bounds(request)

    user_id = request.GET.get("user_id")
    if user_id:
        can_manage = _can_manage_time_logs(request.user, bid)
        if not can_manage and str(user_id) != str(request.user.id):
            return JsonResponse({"ok": False, "error": "forbidden"}, status=403)
        qs = (
            TimeLog.objects.filter(business_id=bid, user_id=user_id, ts__gte=start, ts__lt=end)
            .select_related("user", "location")
            .order_by("-ts")[:30]
        )
        return JsonResponse({"ok": True, "count": qs.count(), "logs": [_serialize_log(r) for r in qs]})

    shift_h = int(request.GET.get("shift_hours", "8") or 8)
    expected = max(0, shift_h) * 3600
    can_manage = _can_manage_time_logs(request.user, bid)
    visible_user_id = None if can_manage else request.user.id
    try:
        data = _collect_manager_overview(bid, start, end, expected, visible_user_id=visible_user_id)
    except Exception:
        logger.exception("time_logs_api: overview failed for business %s", bid)
        return JsonResponse({"ok": False, "error": "load_failed",
                             "message": "Couldn't load the team's attendance. Try again."}, status=503)
    data["can_manage_time_logs"] = can_manage
    data["attendance_status"] = _attendance_status_context(request.user, bid, start, end)
    if request.GET.get("partial") == "team":
        from django.template.loader import render_to_string

        html = render_to_string("inventory/_time_team.html", {**data, "request": request}, request=request)
        return JsonResponse({"ok": True, "html": html, "kpis": data["kpis"], "now": data["now"],
                             "attendance_status": data["attendance_status"]})
    return JsonResponse({"ok": True, **data})


@login_required
@require_http_methods(["GET"])
def manager_time_overview_page(request: HttpRequest) -> HttpResponse:
    biz_id = _active_biz_id(request)
    if not biz_id:
        return render(request, "inventory/time_overview.html", {"agents": []})
    start, end = _range_bounds(request)
    shift_h = int(request.GET.get("shift_hours", "8") or 8)
    expected = max(0, shift_h) * 3600
    data = _collect_manager_overview(biz_id, start, end, expected)
    return render(request, "inventory/time_overview.html", data)


@login_required
@require_http_methods(["GET"])
def manager_time_overview_api(request: HttpRequest) -> JsonResponse:
    biz_id = _active_biz_id(request)
    if not biz_id:
        return JsonResponse({"ok": False, "error": "no-business"}, status=403)
    start, end = _range_bounds(request)
    shift_h = int(request.GET.get("shift_hours", "8") or 8)
    expected = max(0, shift_h) * 3600
    return JsonResponse({"ok": True, **_collect_manager_overview(biz_id, start, end, expected)})


# ---------------------------------------------------------------------
# CSV Export
# ---------------------------------------------------------------------


@login_required
@require_http_methods(["GET"])
def time_logs_export_csv(request: HttpRequest) -> HttpResponse:
    """
    Export logs in the selected window as CSV. GET only.
    Query: day=YYYY-MM-DD  or from=...&to=...
    """
    bid = _active_biz_id(request)
    if not bid:
        return HttpResponse("No active business", status=400)
    start, end = _range_bounds(request)

    rows = (
        TimeLog.objects.filter(business_id=bid, ts__gte=start, ts__lt=end)
        .select_related("user", "location")
        .order_by("-ts")
    )
    if not _can_manage_time_logs(request.user, bid):
        rows = rows.filter(user=request.user)

    def _iter():
        yield "user,email,ts,kind,location,lat,lon,accuracy_m,distance_m,geofence,note\r\n"
        for r in rows:
            u = r.user
            loc = r.location.name if r.location_id else ""
            out = [
                (u.get_full_name() or u.username or u.email or "").replace(",", " "),
                (u.email or ""),
                timezone.localtime(r.ts).strftime("%Y-%m-%d %H:%M:%S"),
                (r.kind or ""),
                loc.replace(",", " "),
                str(r.lat or ""),
                str(r.lon or ""),
                str(r.accuracy_m or ""),
                str(r.distance_m or ""),
                (getattr(r, "geofence_status", "") or getattr(r, "geo_status", "") or ""),
                (r.note or "").replace("\r", " ").replace("\n", " ").replace(",", ";"),
            ]
            yield ",".join(out) + "\r\n"

    resp = StreamingHttpResponse(_iter(), content_type="text/csv")
    filename = f"time_logs_{start.date()}_{(end - timedelta(days=1)).date()}.csv"
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@login_required
@require_http_methods(["POST"])
def time_log_correct(request: HttpRequest, log_id: int) -> HttpResponse:
    """Manager correction of one event. The original time and type are kept in the note."""
    from inventory.models_attendance import CHECKIN_TYPES

    biz_id = _active_biz_id(request)
    if not biz_id or not _can_manage_time_logs(request.user, biz_id):
        return HttpResponse("Not allowed", status=403)
    try:
        log = TimeLog.objects.get(pk=log_id, business_id=biz_id)
    except TimeLog.DoesNotExist:
        return HttpResponse("Time log not found", status=404)
    reason = str(request.POST.get("reason") or "").strip()
    if not reason:
        messages.error(request, "Correction reason is required.")
        return redirect("inventory:time_logs")
    original = timezone.localtime(log.ts)
    date_raw = request.POST.get("date") or original.date().isoformat()
    time_raw = request.POST.get("time") or original.strftime("%H:%M")
    kind = str(request.POST.get("kind") or log.kind).upper()
    if kind not in dict(CHECKIN_TYPES):
        messages.error(request, "Choose a valid correction type.")
        return redirect("inventory:time_logs")
    try:
        corrected_ts = timezone.make_aware(datetime.strptime(f"{date_raw} {time_raw}", "%Y-%m-%d %H:%M"),
                                           timezone.get_current_timezone())
    except ValueError:
        messages.error(request, "Enter a valid correction date and time.")
        return redirect("inventory:time_logs")
    if corrected_ts > timezone.now() + timedelta(minutes=1):
        messages.error(request, "A corrected time cannot be in the future.")
        return redirect("inventory:time_logs")
    stamp = timezone.localtime().strftime("%Y-%m-%d %H:%M")
    note = (f"Corrected by {request.user.get_username()} at {stamp}: was {log.kind} {original:%Y-%m-%d %H:%M}, "
            f"now {kind} {timezone.localtime(corrected_ts):%Y-%m-%d %H:%M}. Reason: {reason}")
    log.note = f"{log.note or ''}\n{note}".strip()
    changed = corrected_ts != original.replace(second=0, microsecond=0) or kind != log.kind
    fields = ["note"]
    if changed:
        # A time a manager typed is no longer something GPS proved, so no policy can rest on it.
        log.ts, log.kind, log.source, log.verified, log.confirmed_secs = corrected_ts, kind, "manager", None, None
        fields += ["ts", "kind", "source", "verified", "confirmed_secs"]
    log.save(update_fields=fields)
    if changed:
        from inventory.services import attendance_policy

        attendance_policy.record_corrected(biz_id, log.user_id, [original, corrected_ts], user=request.user)
    messages.success(request, "Time log corrected. The original time is kept in the record.")
    return redirect("inventory:time_logs")


@login_required
@require_http_methods(["POST"])
def time_missed_clockout(request: HttpRequest) -> HttpResponse:
    """
    Manager records a missed clock-out for a shift that was left open.
    The time comes from the manager (with a reason), never from the system.
    """
    from inventory.services import attendance as A

    biz_id = _active_biz_id(request)
    if not biz_id or not _can_manage_time_logs(request.user, biz_id):
        return HttpResponse("Not allowed", status=403)
    reason = str(request.POST.get("reason") or "").strip()
    try:
        staff = Membership.objects.get(business_id=biz_id, user_id=int(request.POST.get("user_id") or 0)).user
        ts = timezone.make_aware(datetime.strptime(f"{request.POST.get('date')} {request.POST.get('time')}",
                                                   "%Y-%m-%d %H:%M"), timezone.get_current_timezone())
    except (Membership.DoesNotExist, ValueError, TypeError):
        messages.error(request, "Choose the staff member and enter the time they left.")
        return redirect("inventory:time_logs")
    if not reason:
        messages.error(request, "A reason is required.")
        return redirect("inventory:time_logs")
    evs = list(TimeLog.objects.filter(business_id=biz_id, user=staff, ts__gte=ts - timedelta(days=7), ts__lte=ts)
               .order_by("ts", "id"))
    shifts = A.split_shifts(evs, ts)
    open_shift = next((s for s in reversed(shifts) if s.ended_at is None), None)
    if not open_shift or ts <= open_shift.started_at or ts > timezone.now():
        messages.error(request, "That time is not inside an open shift for this person.")
        return redirect("inventory:time_logs")
    TimeLog.objects.create(business_id=biz_id, user=staff, location=open_shift.events[0].location, kind="DEPARTURE",
                           ts=ts, geofence_status="Manager entry", source="manager",
                           note=f"Missed clock-out recorded by {request.user.get_username()}: {reason}"[:500])
    messages.success(request, f"Clock-out recorded for {staff.get_full_name() or staff.username}.")
    return redirect("inventory:time_logs")


# ---------------------------------------------------------------------
# Export underscore aliases expected by urls.py (no calls here!)
# ---------------------------------------------------------------------

# Pages
_time_checkin_page = time_checkin
_time_logs_page = time_logs_page
_mgr_time_overview_page = manager_time_overview_page

# APIs
_time_logs_api = time_logs_api
_mgr_time_overview_api = manager_time_overview_api
_time_logs_export_csv = time_logs_export_csv
_time_log_correct = time_log_correct
_time_missed_clockout = time_missed_clockout

# Optional: a friendlier alias for personal logs page
my_time_logs_page = my_time_logs
