"""
Automatic attendance from the phone's location (2026-12-18).

The phone only reports readings; the server decides. A change (arrive, leave, come back)
needs two agreeing readings at least MIN_GAP seconds apart, each accurate enough, fresh,
and newer than the last one seen. Readings in the uncertain band around the fence change
nothing. Missing readings (no signal, phone locked, app closed) never change anything:
nobody is marked away or absent because the signal went quiet.

Automatic check-in happens only at a store whose manager turned it on and set its pin.
Ending the shift stays a tap (or a manager correction): a phone cannot tell "went home"
from "stepped out", and being away never ends a shift by itself.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_tz
from decimal import Decimal
from typing import Optional

from django.conf import settings
from django.db import transaction
from django.utils import timezone

MAX_ACCURACY_M = 50  # readings vaguer than this are ignored
MAX_AGE_S = 60  # a reading older than this when it reaches the server is ignored
MAX_FUTURE_S = 10
MIN_GAP_S = 10  # two confirming readings at least this far apart...
MAX_GAP_S = 180  # ...and no further apart than this, or the run starts again
RADIUS_CHOICES = (10, 15, 20, 30, 50, 100, 150)
PROPOSED_RADIUS_M = 15
PIN_MAX_ACCURACY_M = 30  # setting the shop pin needs a good reading
LEGACY_RADIUS_M = 150


def enabled() -> bool:
    return bool(getattr(settings, "EMAJINET_TIME_AUTO", False))


def distance_m(lat1, lon1, lat2, lon2) -> int:
    r = 6371000
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp, dl = p2 - p1, math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))))


# ---------------------------------------------------------------- stores
def store_setup(location):
    from inventory.models_attendance import StoreAttendance

    if location is None:
        return None
    try:
        return location.attendance_setup
    except StoreAttendance.DoesNotExist:
        return None


def store_is_auto(location) -> bool:
    s = store_setup(location)
    return bool(s and s.auto_enabled and location.latitude is not None and location.longitude is not None)


def store_status(location) -> dict:
    """What a manager needs to know about one store's attendance fence."""
    s = store_setup(location)
    pinned = location.latitude is not None and location.longitude is not None
    radius = int(location.geofence_radius_m or LEGACY_RADIUS_M)
    return {
        "id": location.id, "name": location.name, "pinned": pinned, "radius_m": radius,
        "latitude": location.latitude, "longitude": location.longitude,
        "confirmed": s is not None, "auto": bool(s and s.auto_enabled and pinned),
        "version": s.version if s else 0, "updated_by": (s.updated_by.get_full_name() or s.updated_by.username)
        if s and s.updated_by_id else "", "updated_at": s.updated_at if s else None,
        # An old store that still has the 150 m default was never chosen on purpose.
        "needs_confirmation": s is None and pinned,
        "pin_accuracy_m": s.last_accuracy_m if s else None,
    }


@transaction.atomic
def save_store(location, *, user, radius_m=None, lat=None, lon=None, accuracy_m=None, auto=None):
    """Change a store's fence on purpose. Returns (setup, changes). Raises ValueError with a message."""
    from inventory.models import Location
    from inventory.models_attendance import StoreAttendance

    loc = Location.objects.select_for_update().get(pk=location.pk)
    setup, created = StoreAttendance.objects.select_for_update().get_or_create(
        location=loc, defaults={"business_id": loc.business_id, "updated_by": user})
    changes = []
    if lat is not None and lon is not None:
        if accuracy_m is None or accuracy_m > PIN_MAX_ACCURACY_M:
            raise ValueError(f"The phone's location is too vague to set the pin (needs {PIN_MAX_ACCURACY_M} m or "
                             "better). Stand inside the shop, wait a few seconds and try again.")
        loc.latitude = Decimal(str(lat)).quantize(Decimal("0.000001"))
        loc.longitude = Decimal(str(lon)).quantize(Decimal("0.000001"))
        setup.last_accuracy_m = int(accuracy_m)
        changes.append("pin")
    if radius_m is not None:
        radius_m = int(radius_m)
        if radius_m not in RADIUS_CHOICES:
            raise ValueError("Pick one of the listed distances.")
        if radius_m != loc.geofence_radius_m:
            loc.geofence_radius_m = radius_m
            changes.append("radius")
    if auto is not None:
        if auto and (loc.latitude is None or loc.longitude is None):
            raise ValueError("Set the shop pin before turning on automatic check-in.")
        if bool(auto) != setup.auto_enabled:
            setup.auto_enabled = bool(auto)
            changes.append("auto_on" if auto else "auto_off")
    if changes or created:
        loc.save(update_fields=["latitude", "longitude", "geofence_radius_m"])
        if "pin" in changes or "radius" in changes:
            setup.version = (setup.version or 0) + (0 if created else 1)
        setup.updated_by = user
        setup.save()
    return setup, changes


def member_store(user, biz_id, *, lat=None, lon=None):
    """The store this person works at. Never "whichever store was created first".

    1. the store on their membership;  2. the store of the shift they are on;
    3. with a reading: the nearest automatic store whose fence holds it;
    4. the business's default store;  5. the only store, if there is just one.
    """
    from inventory.models import Location
    from inventory.models_attendance import TimeLog
    from tenants.models import Membership

    mem = (Membership.objects.filter(user=user, business_id=biz_id, status="ACTIVE")
           .select_related("location").first())
    if mem and mem.location_id and mem.location.business_id == biz_id:
        return mem.location
    last_arrival = (TimeLog.objects.filter(business_id=biz_id, user=user, kind="ARRIVAL",
                                           ts__gte=timezone.now() - timedelta(hours=36), location__isnull=False)
                    .select_related("location").order_by("-ts", "-id").first())
    if last_arrival:
        last = TimeLog.objects.filter(business_id=biz_id, user=user).order_by("-ts", "-id").first()
        if last and last.kind != "DEPARTURE":
            return last_arrival.location
    stores = list(Location.objects.filter(business_id=biz_id).select_related("attendance_setup"))
    if lat is not None and lon is not None:
        inside = []
        for s in stores:
            if store_is_auto(s):
                d = distance_m(lat, lon, s.latitude, s.longitude)
                if d <= int(s.geofence_radius_m or LEGACY_RADIUS_M):
                    inside.append((d, s.id, s))
        if inside:
            return min(inside)[2]
    default = [s for s in stores if s.is_default]
    if default:
        return default[0]
    return stores[0] if len(stores) == 1 else None


# ---------------------------------------------------------------- readings
@dataclass
class Fix:
    lat: Decimal
    lon: Decimal
    accuracy_m: int
    captured_at: datetime
    sample_id: str = ""


def parse_fix(payload) -> tuple[Optional[Fix], str]:
    """Validate one reading. Returns (fix, "") or (None, reason)."""
    try:
        lat = Decimal(str(payload.get("latitude", payload.get("lat"))))
        lon = Decimal(str(payload.get("longitude", payload.get("lon"))))
    except Exception:
        return None, "no_location"
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, "no_location"
    try:
        acc = int(round(float(payload.get("accuracy_m", payload.get("accuracy")))))
    except (TypeError, ValueError):
        return None, "no_accuracy"
    if acc <= 0 or acc > MAX_ACCURACY_M:
        return None, "weak"
    try:
        cap = datetime.fromtimestamp(float(payload.get("captured_at")) / 1000.0, tz=dt_tz.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None, "no_time"
    now = timezone.now()
    if cap > now + timedelta(seconds=MAX_FUTURE_S):
        return None, "clock_ahead"
    if cap < now - timedelta(seconds=MAX_AGE_S):
        return None, "stale"
    sid = str(payload.get("sample_id") or "")[:64]
    return Fix(lat, lon, acc, min(cap, now), sid), ""


def zone_for(fix: Fix, store) -> tuple[str, int]:
    """inside / outside / uncertain, with the distance. Outside means outside even allowing for the error."""
    d = distance_m(fix.lat, fix.lon, store.latitude, store.longitude)
    r = int(store.geofence_radius_m or LEGACY_RADIUS_M)
    if d <= r:
        return "inside", d
    if d - fix.accuracy_m > r:
        return "outside", d
    return "uncertain", d


# ---------------------------------------------------------------- decision
NOTE = {"ARRIVAL": "Checked in automatically at {store} (GPS, 2 readings)",
        "AWAY": "Left {store} (GPS, 2 readings)",
        "RETURN": "Back at {store} (GPS, 2 readings)"}


def process(user, biz_id, payload) -> dict:
    """Take one reading and maybe record a change. Returns what the phone should know."""
    from inventory.models_attendance import AttendanceEvidence, TimeLog
    from inventory.services import attendance as A

    fix, why = parse_fix(payload)
    out = {"ok": True, "changed": None, "zone": None, "next_s": 60, "reason": why}
    if fix is None:
        out.update(ok=False, next_s=30)
        return out
    store = member_store(user, biz_id, lat=fix.lat, lon=fix.lon)
    if store is None or not store_is_auto(store):
        out.update(reason="not_set_up", next_s=600)
        return out
    zone, dist = zone_for(fix, store)
    out.update(zone=zone, distance_m=dist, store=store.name)

    with transaction.atomic():
        ev, _ = AttendanceEvidence.objects.select_for_update().get_or_create(business_id=biz_id, user=user)
        if ev.last_fix_at and fix.captured_at <= ev.last_fix_at:
            out.update(ok=False, reason="replay")  # same or older reading again (second tab, retry, replay)
            return out
        if fix.sample_id and TimeLog.objects.filter(sample_id=fix.sample_id).exists():
            out.update(ok=False, reason="replay")
            return out
        ev.last_fix_at = fix.captured_at
        version = store_setup(store).version
        if ev.fence_version != version:  # the pin moved: old evidence no longer counts
            ev.zone, ev.count, ev.first_at, ev.fence_version = "", 0, None, version
        if zone == "outside":
            ev.seen_outside_at = fix.captured_at

        # The shift engine decides what is possible from here.
        list(TimeLog.objects.select_for_update().filter(business_id=biz_id, user=user).order_by("-ts", "-id")[:1])
        shift = A.current_shift(TimeLog, user, biz_id)
        state = shift.state if shift else "off"
        want = None
        if state == "off" and zone == "inside":
            last = TimeLog.objects.filter(business_id=biz_id, user=user).order_by("-ts", "-id").first()
            ended_here = last is not None and last.kind == "DEPARTURE" and last.ts > timezone.now() - timedelta(hours=12)
            # After "End shift" inside the shop, wait until they have actually left before checking in again.
            if not ended_here or (ev.seen_outside_at and ev.seen_outside_at > last.ts):
                want = "ARRIVAL"
            else:
                out["reason"] = "ended_here"
        elif state == "on_duty" and zone == "outside":
            want = "AWAY"
        elif state == "away" and zone == "inside":
            want = "RETURN"

        if state == "away" and zone == "outside":
            credit_away(shift, fix.captured_at)
        if want is None or zone == "uncertain":
            if zone != ev.zone:
                ev.zone, ev.count, ev.first_at = "", 0, None
            ev.save()
            return out

        # Build the run of agreeing readings.
        fresh_run = (ev.zone != zone or ev.first_at is None
                     or (fix.captured_at - ev.first_at).total_seconds() > MAX_GAP_S)
        if fresh_run:
            ev.zone, ev.count, ev.first_at = zone, 1, fix.captured_at
            ev.first_lat, ev.first_lon, ev.first_accuracy_m, ev.first_distance_m = fix.lat, fix.lon, fix.accuracy_m, dist
            ev.save()
            out.update(next_s=15, reason="confirming")
            return out
        if (fix.captured_at - ev.first_at).total_seconds() < MIN_GAP_S:
            ev.save()
            out.update(next_s=max(1, int(MIN_GAP_S - (fix.captured_at - ev.first_at).total_seconds()) + 1),
                       reason="confirming")
            return out

        # Confirmed. The change happened at the first reading, never before the last recorded event.
        last_ts = shift.events[-1].ts if shift and shift.events else None
        ts = ev.first_at if not last_ts or ev.first_at > last_ts else last_ts + timedelta(seconds=1)
        log = TimeLog.objects.create(
            business_id=biz_id, user=user, location=store, kind=want, ts=ts, lat=fix.lat, lon=fix.lon,
            accuracy_m=fix.accuracy_m, distance_m=dist,
            geofence_status="Inside Zone" if zone == "inside" else "Outside Zone",
            note=NOTE[want].format(store=store.name), source="auto", verified=True,
            sample_id=fix.sample_id or None,
            confirmed_secs=max(0, int((fix.captured_at - ts).total_seconds())) if want == "AWAY" else None,
            last_seen_at=fix.captured_at if want == "AWAY" else None,
        )
        ev.zone, ev.count, ev.first_at = "", 0, None
        ev.save()
        if want == "RETURN":
            credit_away(shift, ts)
            transaction.on_commit(lambda: propose_safely(user.id, biz_id, ts))
        if want == "AWAY":
            log_id = log.id
            transaction.on_commit(lambda: alert_managers_left(log_id))
    out.update(changed=want, next_s=60, reason="recorded", log_id=log.id,
               at=timezone.localtime(log.ts).strftime("%H:%M"))
    return out


def credit_away(shift, seen_at) -> None:
    """Add the time since the last reading to the open time away, but only if readings were close together."""
    log = next((e for e in reversed(shift.events) if e.kind == "AWAY"), None) if shift else None
    if log is None or log.last_seen_at is None or seen_at <= log.last_seen_at:
        return
    gap = (seen_at - log.last_seen_at).total_seconds()
    if gap <= MAX_GAP_S:
        log.confirmed_secs = (log.confirmed_secs or 0) + int(round(gap))
    log.last_seen_at = seen_at
    log.save(update_fields=["confirmed_secs", "last_seen_at"])


def propose_safely(user_id, biz_id, around) -> None:
    """Policy work must never lose or delay an attendance event."""
    import logging

    from inventory.services import attendance_policy as P

    try:
        P.sync(biz_id, around - timedelta(hours=36), around + timedelta(minutes=1), user_id=user_id)
    except Exception:
        logging.getLogger(__name__).exception("attendance: policy check failed for user %s", user_id)


# ---------------------------------------------------------------- alerts
def alert_managers_left(log_id: int) -> None:
    """In-app note + email to the managers when someone leaves the shop during a shift. Once per event."""
    import logging

    from inventory.models_attendance import TimeLog

    log = TimeLog.objects.select_related("user", "location", "business").filter(pk=log_id).first()
    if not log:
        return
    who = log.user.get_full_name() or log.user.username
    when = timezone.localtime(log.ts).strftime("%H:%M")
    where = log.location.name if log.location_id else "the shop"
    subject = f"{who} left {where} at {when}"
    message = (f"{who} left {where} at {when} during their shift. The time away is counted until they are back. "
               "Nothing is deducted automatically.")
    try:
        from notifications.models import Notification
        from tenants.models import Membership

        mgr_ids = set(Membership.objects.filter(business_id=log.business_id, status="ACTIVE",
                                                role__in=["MANAGER", "ADMIN", "OWNER", "SUPERVISOR"])
                      .exclude(user_id=log.user_id).values_list("user_id", flat=True))
        owner_id = getattr(log.business, "owner_id", None) or getattr(log.business, "created_by_id", None)
        if owner_id and owner_id != log.user_id:
            mgr_ids.add(owner_id)
        for uid in mgr_ids:
            Notification.objects.get_or_create(
                user_id=uid, business_id=log.business_id, category="general",
                meta__time_log_id=log.id,
                defaults={"audience": "ADMIN", "level": "warning", "message": subject,
                          "meta": {"time_log_id": log.id, "kind": "attendance_away"}},
            )
    except Exception:
        logging.getLogger(__name__).exception("attendance: in-app alert failed for log %s", log_id)
    try:
        from notifications.services import send_important_alert

        send_important_alert(log.business, subject, message, dedupe_key=f"ATT_AWAY:{log.id}")
    except Exception:
        logging.getLogger(__name__).exception("attendance: email alert failed for log %s", log_id)
