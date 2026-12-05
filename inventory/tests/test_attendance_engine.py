"""Attendance engine: breaks, away, off-site, overnight shifts, missed clock-outs, corrections."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models_attendance import TimeLog
from inventory.services import attendance as A
from inventory.tests.test_time_logs_page import _login_with_business, _post_attendance
from tenants.models import Business, Membership

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def team():
    biz = Business.objects.create(name="Shift Biz", slug="shift-biz", business_kind=BusinessKind.LIQUOR)
    staff = User.objects.create_user(username="barman_eng", password="testpass123")
    mgr = User.objects.create_user(username="mgr_eng", password="testpass123")
    Membership.objects.create(business=biz, user=staff, role="AGENT", status="ACTIVE")
    Membership.objects.create(business=biz, user=mgr, role="MANAGER", status="ACTIVE")
    return biz, staff, mgr


def _ev(biz, user, kind, ago_min):
    return TimeLog.objects.create(business=biz, user=user, kind=kind, ts=timezone.now() - timedelta(minutes=ago_min))


def test_full_shift_flow_with_break_and_offsite(client, team):
    biz, staff, _ = team
    _login_with_business(client, staff, biz)
    assert _post_attendance(client, "CHECK_IN").json()["status"]["state"] == "on_duty"
    # Break twice in a row is refused
    assert _post_attendance(client, "BREAK").json()["status"]["state"] == "break"
    assert _post_attendance(client, "BREAK").status_code == 409
    assert _post_attendance(client, "BREAK_END").json()["status"]["state"] == "on_duty"
    # Off-site needs a reason
    assert _post_attendance(client, "OFFSITE").status_code == 400
    assert _post_attendance(client, "OFFSITE", note="Delivery to Area 47").json()["status"]["state"] == "offsite"
    actions = [a["action"] for a in _post_attendance(client, "ONSITE").json()["status"]["actions"]]
    assert actions == ["BREAK", "AWAY", "OFFSITE", "DEPARTURE"]
    assert _post_attendance(client, "CHECK_OUT").json()["status"]["state"] == "off"


def test_intervals_split_work_break_away(team):
    biz, staff, _ = team
    _ev(biz, staff, "ARRIVAL", 240); _ev(biz, staff, "BREAK", 180); _ev(biz, staff, "BREAK_END", 150)
    _ev(biz, staff, "AWAY", 120); _ev(biz, staff, "RETURN", 100); _ev(biz, staff, "OFFSITE", 60)
    _ev(biz, staff, "ONSITE", 30); _ev(biz, staff, "DEPARTURE", 0)
    evs = TimeLog.objects.filter(user=staff).order_by("ts")
    sh = A.split_shifts(list(evs))[0]
    m = {k: v // 60 for k, v in sh.totals.items()}
    assert m == {"on_duty": 60 + 30 + 40 + 30, "break": 30, "away": 20, "offsite": 30}
    assert sh.worked_seconds // 60 == 190  # on duty + off-site; break and away excluded


def test_overnight_shift_is_one_shift_split_across_days(team):
    biz, staff, _ = team
    tz = timezone.get_current_timezone()
    midnight = timezone.make_aware(timezone.datetime.combine(timezone.localdate(), timezone.datetime.min.time()), tz)
    TimeLog.objects.create(business=biz, user=staff, kind="ARRIVAL", ts=midnight - timedelta(hours=2))
    TimeLog.objects.create(business=biz, user=staff, kind="DEPARTURE", ts=midnight + timedelta(hours=3))
    evs = list(TimeLog.objects.filter(user=staff).order_by("ts"))
    today = A.window_summary(evs, midnight, midnight + timedelta(days=1), midnight + timedelta(hours=5))
    yday = A.window_summary(evs, midnight - timedelta(days=1), midnight, midnight + timedelta(hours=5))
    assert today["worked"] == 3 * 3600 and yday["worked"] == 2 * 3600


def test_overnight_open_shift_still_clocks_out(client, team):
    biz, staff, _ = team
    _ev(biz, staff, "ARRIVAL", 60 * 10)  # 10h ago, may be yesterday
    _login_with_business(client, staff, biz)
    r = _post_attendance(client, "CHECK_OUT")
    assert r.status_code == 200


def test_missed_clockout_flagged_never_invented(client, team):
    biz, staff, mgr = team
    _ev(biz, staff, "ARRIVAL", 60 * 30)  # 30h ago, never clocked out
    _login_with_business(client, staff, biz)
    st = _post_attendance(client, "BREAK")
    assert st.status_code == 409 and st.json()["status"]["needs_review"] is True
    assert _post_attendance(client, "CHECK_IN").status_code == 200  # can start today's shift
    assert not TimeLog.objects.filter(user=staff, kind="DEPARTURE").exists()

    # Manager records the real time with a reason
    _login_with_business(client, mgr, biz)
    left = timezone.localtime(timezone.now() - timedelta(hours=22))
    client.post(reverse("inventory:time_missed_clockout"), {"user_id": staff.pk, "date": left.date().isoformat(),
                                                             "time": left.strftime("%H:%M"), "reason": "Forgot"})
    dep = TimeLog.objects.get(user=staff, kind="DEPARTURE")
    assert "Forgot" in dep.note and "mgr_eng" in dep.note


def test_staff_cannot_record_missed_clockout(client, team):
    biz, staff, _ = team
    _ev(biz, staff, "ARRIVAL", 60 * 30)
    _login_with_business(client, staff, biz)
    left = timezone.localtime(timezone.now() - timedelta(hours=22))
    r = client.post(reverse("inventory:time_missed_clockout"), {"user_id": staff.pk, "date": left.date().isoformat(),
                                                                 "time": left.strftime("%H:%M"), "reason": "x"})
    assert r.status_code == 403


def test_correction_keeps_original(client, team):
    biz, staff, mgr = team
    ev = _ev(biz, staff, "ARRIVAL", 120)
    original = timezone.localtime(ev.ts).strftime("%H:%M")
    _login_with_business(client, mgr, biz)
    t = timezone.localtime(ev.ts - timedelta(minutes=30))
    client.post(reverse("inventory:time_log_correct", args=[ev.pk]),
                {"date": t.date().isoformat(), "time": t.strftime("%H:%M"), "kind": "ARRIVAL", "reason": "Arrived earlier"})
    ev.refresh_from_db()
    assert f"was ARRIVAL" in ev.note and original in ev.note and "Arrived earlier" in ev.note


def test_manager_overview_shows_break_and_away(client, team):
    biz, staff, mgr = team
    _ev(biz, staff, "ARRIVAL", 90); _ev(biz, staff, "BREAK", 30)
    _login_with_business(client, mgr, biz)
    data = client.get(reverse("inventory:time_logs_api"), {"day": timezone.localdate().isoformat()}).json()
    row = next(r for r in data["attendance_rows"] if r["staff"] == "barman_eng")
    assert row["status"] == "On break"
    assert data["kpis"]["on_break"] == 1
    assert row["timeline"] and row["timeline"][-1]["state"] == "break"
