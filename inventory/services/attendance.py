"""
Attendance engine: one state machine for every vertical.

Events (inventory.models_attendance.TimeLog.kind):
  ARRIVAL    clock in              DEPARTURE  clock out
  BREAK      start break           BREAK_END  end break
  AWAY       left the premises     RETURN     back on the premises
  OFFSITE    approved off-site     ONSITE     back from off-site work

Rules (from the workforce spec):
- A shift runs from ARRIVAL to DEPARTURE and may cross midnight.
- Nothing is invented: a shift with no clock-out stays open and, once it is
  older than STALE_HOURS, is flagged "needs review" for a manager instead of
  being closed at a made-up time.
- Durations come from non-overlapping intervals, never from event counts.
- Leaving the geofence is recorded as AWAY (time away), not a clock-out.
- Idle time is only recorded away time, never "time the app was closed".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from django.utils import timezone

STALE_HOURS = 16          # an open shift older than this needs review
LOOKBACK_HOURS = 36       # how far back an open shift can still be found

# state -> what each action moves to
TRANSITIONS: Dict[str, Dict[str, str]] = {
    "off":     {"ARRIVAL": "on_duty"},
    "on_duty": {"BREAK": "break", "AWAY": "away", "OFFSITE": "offsite", "DEPARTURE": "off"},
    "break":   {"BREAK_END": "on_duty", "DEPARTURE": "off"},
    "away":    {"RETURN": "on_duty", "DEPARTURE": "off"},
    "offsite": {"ONSITE": "on_duty", "DEPARTURE": "off"},
}
STATE_OF_KIND = {"ARRIVAL": "on_duty", "BREAK_END": "on_duty", "RETURN": "on_duty", "ONSITE": "on_duty",
                 "BREAK": "break", "AWAY": "away", "OFFSITE": "offsite", "DEPARTURE": "off"}
ACTION_LABELS = {
    "ARRIVAL": "Clock in", "DEPARTURE": "Clock out", "BREAK": "Start break", "BREAK_END": "End break",
    "AWAY": "Leaving premises", "RETURN": "Back on premises", "OFFSITE": "Off-site work", "ONSITE": "Back from off-site",
}
STATE_LABELS = {"off": "Off duty", "on_duty": "On duty", "break": "On break", "away": "Away from premises",
                "offsite": "Off-site work"}
# Interval kinds that count as worked time
WORKED = {"on_duty", "offsite"}

ACTION_ALIASES = {
    "CHECK_IN": "ARRIVAL", "CHECKIN": "ARRIVAL", "ARRIVAL": "ARRIVAL", "START": "ARRIVAL", "CLOCK_IN": "ARRIVAL",
    "CHECK_OUT": "DEPARTURE", "CHECKOUT": "DEPARTURE", "DEPARTURE": "DEPARTURE", "END": "DEPARTURE",
    "CLOCK_OUT": "DEPARTURE",
    "BREAK": "BREAK", "BREAK_START": "BREAK", "START_BREAK": "BREAK",
    "BREAK_END": "BREAK_END", "END_BREAK": "BREAK_END",
    "AWAY": "AWAY", "LEAVE": "AWAY", "LEAVE_PREMISES": "AWAY",
    "RETURN": "RETURN", "BACK": "RETURN", "RETURN_PREMISES": "RETURN",
    "OFFSITE": "OFFSITE", "OFFSITE_START": "OFFSITE", "ONSITE": "ONSITE", "OFFSITE_END": "ONSITE",
    "GPS_CHECK": "GPS_CHECK", "GEO_PING": "GPS_CHECK", "GEOFENCE_CHECK": "GPS_CHECK",
}


@dataclass
class Shift:
    events: list
    state: str = "off"
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    intervals: List[dict] = field(default_factory=list)
    totals: Dict[str, int] = field(default_factory=dict)
    needs_review: bool = False

    @property
    def is_open(self) -> bool:
        return self.ended_at is None and self.started_at is not None

    @property
    def worked_seconds(self) -> int:
        return sum(self.totals.get(k, 0) for k in WORKED)


def _intervals(events, until: datetime) -> Shift:
    """Fold one shift's events (ARRIVAL first) into intervals and totals."""
    sh = Shift(events=list(events))
    state, since = "off", None
    for ev in sh.events:
        nxt = TRANSITIONS.get(state, {}).get(ev.kind)
        if nxt is None:
            continue  # out-of-order/duplicate event: ignored, never double-counted
        if state != "off" and since is not None and ev.ts > since:
            sh.intervals.append({"state": state, "start": since, "end": ev.ts})
        if ev.kind == "ARRIVAL":
            sh.started_at = ev.ts
        if ev.kind == "DEPARTURE":
            sh.ended_at = ev.ts
        state, since = nxt, ev.ts
    if state != "off" and since is not None:
        end = max(since, until)
        if end > since:
            sh.intervals.append({"state": state, "start": since, "end": end, "open": True})
    sh.state = state
    for iv in sh.intervals:
        sh.totals[iv["state"]] = sh.totals.get(iv["state"], 0) + int((iv["end"] - iv["start"]).total_seconds())
    if sh.is_open and sh.started_at and (until - sh.started_at) > timedelta(hours=STALE_HOURS):
        sh.needs_review = True
    return sh


def split_shifts(events, until: Optional[datetime] = None) -> List[Shift]:
    """Group a user's ordered events into shifts (each starting at an ARRIVAL)."""
    until = until or timezone.now()
    shifts, cur = [], None
    for ev in events:
        if ev.kind == "ARRIVAL":
            if cur:
                shifts.append(cur)
            cur = [ev]
        elif cur is not None:
            cur.append(ev)
            if ev.kind == "DEPARTURE":
                shifts.append(cur)
                cur = None
    if cur:
        shifts.append(cur)
    out = []
    for i, evs in enumerate(shifts):
        # A later ARRIVAL means this shift was never closed: stop counting there and flag it.
        nxt_start = shifts[i + 1][0].ts if i + 1 < len(shifts) else None
        closed = evs[-1].kind == "DEPARTURE"
        sh = _intervals(evs, until if (closed or nxt_start is None) else evs[-1].ts)
        if not closed and nxt_start is not None:
            sh.needs_review = True
            sh.state = "off"
        elif sh.is_open and sh.needs_review:
            # Forgotten clock-out: count to the last recorded event, never on to "now".
            state = sh.state
            sh = _intervals(evs, evs[-1].ts)
            sh.needs_review, sh.state = True, state
        out.append(sh)
    return out


def current_shift(TimeLog, user, biz_id, now: Optional[datetime] = None) -> Optional[Shift]:
    """The user's open shift, if any (may have started yesterday)."""
    now = now or timezone.now()
    evs = list(TimeLog.objects.filter(business_id=biz_id, user=user, ts__gte=now - timedelta(hours=LOOKBACK_HOURS),
                                      ts__lte=now).order_by("ts", "id"))
    shifts = split_shifts(evs, now)
    if shifts and shifts[-1].is_open and not shifts[-1].needs_review:
        return shifts[-1]
    return None


def stale_open_shift(TimeLog, user, biz_id, now: Optional[datetime] = None) -> Optional[Shift]:
    now = now or timezone.now()
    evs = list(TimeLog.objects.filter(business_id=biz_id, user=user, ts__gte=now - timedelta(days=7),
                                      ts__lte=now).order_by("ts", "id"))
    shifts = split_shifts(evs, now)
    if shifts and shifts[-1].is_open and shifts[-1].needs_review:
        return shifts[-1]
    return None


def allowed_actions(state: str) -> List[dict]:
    order = ["ARRIVAL", "BREAK", "BREAK_END", "AWAY", "RETURN", "OFFSITE", "ONSITE", "DEPARTURE"]
    allowed = TRANSITIONS.get(state, {})
    return [{"action": a, "label": ACTION_LABELS[a]} for a in order if a in allowed]


def clip(intervals, start: datetime, end: datetime) -> List[dict]:
    out = []
    for iv in intervals:
        s, e = max(iv["start"], start), min(iv["end"], end)
        if e > s:
            out.append({**iv, "start": s, "end": e})
    return out


def window_summary(events, start: datetime, end: datetime, now: Optional[datetime] = None) -> dict:
    """Totals and timeline for [start, end) from a user's events (fetch from start - LOOKBACK)."""
    now = now or timezone.now()
    until = min(now, end)
    shifts = split_shifts(events, until)
    intervals, totals = [], {}
    first_in = last_out = None
    open_now = review = False
    for sh in shifts:
        ivs = clip(sh.intervals, start, end)
        if not ivs and not (sh.started_at and start <= sh.started_at < end):
            continue
        intervals += ivs
        for iv in ivs:
            totals[iv["state"]] = totals.get(iv["state"], 0) + int((iv["end"] - iv["start"]).total_seconds())
        if sh.started_at and start <= sh.started_at < end and (first_in is None or sh.started_at < first_in):
            first_in = sh.started_at
        if sh.ended_at and start <= sh.ended_at < end:
            last_out = sh.ended_at if last_out is None else max(last_out, sh.ended_at)
        if sh.is_open and not sh.needs_review:
            open_now = True
        if sh.needs_review:
            review = True
    state = "off"
    if open_now and shifts:
        state = shifts[-1].state
    return {
        "intervals": intervals, "totals": totals,
        "worked": sum(totals.get(k, 0) for k in WORKED),
        "break": totals.get("break", 0), "away": totals.get("away", 0), "offsite": totals.get("offsite", 0),
        "first_in": first_in, "last_out": last_out, "open": open_now, "needs_review": review, "state": state,
    }


def fmt_secs(seconds: int) -> str:
    seconds = max(int(seconds or 0), 0)
    h, rem = divmod(seconds, 3600)
    return f"{h}h {rem // 60:02d}m" if h else f"{rem // 60}m"
