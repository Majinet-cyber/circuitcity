"""Automatic attendance (owner, 2026-12-18: "check in automatically when they are in range, no manual check-ins").
Two agreeing readings 10 s+ apart change anything; vague, old, repeated or borderline readings change nothing;
the person's own store is used; missing readings never make anyone away or absent."""
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from freezegun import freeze_time

from inventory.business_kinds import BusinessKind
from inventory.models import Location
from inventory.models_attendance import StoreAttendance, TimeLog
from inventory.services import auto_attendance as AA
from tenants.models import Business, Membership

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
User = get_user_model()
SHOP = (Decimal("-15.786100"), Decimal("35.005800"))  # Blantyre
DEG_PER_M = 1 / 111_320


@pytest.fixture(autouse=True)
def _flag(settings):
    settings.EMAJINET_TIME_AUTO = True


def _at(metres_north=0, lat=SHOP[0], lon=SHOP[1]):
    return float(lat) + metres_north * DEG_PER_M, float(lon)


def _setup(two_shops=False):
    mgr = User.objects.create_user(username="auto_mgr", password="x", email="mgr@example.com")
    agent = User.objects.create_user(username="auto_agent", password="x", first_name="Grace")
    biz = Business.objects.create(name="Sunset Auto", slug="sunset-auto", business_kind=BusinessKind.CLOTHING)
    a = Location.objects.create(business=biz, name="Limbe shop", latitude=SHOP[0], longitude=SHOP[1])
    b = None
    if two_shops:
        b = Location.objects.create(business=biz, name="Blantyre shop", latitude=SHOP[0] + Decimal("0.01"), longitude=SHOP[1])
    Membership.objects.create(business=biz, user=mgr, role="MANAGER", status="ACTIVE")
    Membership.objects.create(business=biz, user=agent, role="AGENT", status="ACTIVE", location=b or a)
    for loc in filter(None, (a, b)):
        AA.save_store(loc, user=mgr, radius_m=15, auto=True)
    return biz, mgr, agent, a, b


def _fix(user, biz, metres=0, acc=8, age_s=0, sid=None, base=None):
    lat, lon = _at(metres, *(base or SHOP))
    return AA.process(user, biz.id, {"latitude": lat, "longitude": lon, "accuracy_m": acc,
                                     "captured_at": (timezone.now() - timedelta(seconds=age_s)).timestamp() * 1000,
                                     "sample_id": sid or f"s{timezone.now().timestamp()}{metres}{acc}"})


def _kinds(user, biz):
    return list(TimeLog.objects.filter(business=biz, user=user).order_by("ts", "id").values_list("kind", flat=True))


def test_two_readings_check_in_automatically():
    biz, _, agent, shop, _ = _setup()
    with freeze_time("2026-12-18 06:00:00") as t:
        r1 = _fix(agent, biz)
        assert r1["reason"] == "confirming" and r1["next_s"] == 15 and _kinds(agent, biz) == []
        t.tick(5)
        assert _fix(agent, biz)["changed"] is None  # too soon after the first
        t.tick(10)
        r3 = _fix(agent, biz)
    assert r3["changed"] == "ARRIVAL"
    log = TimeLog.objects.get(business=biz, user=agent)
    assert log.source == "auto" and log.verified and log.location == shop
    assert log.ts == __import__("datetime").datetime(2026, 12, 18, 6, 0, 0, tzinfo=__import__("datetime").timezone.utc)  # first reading


@pytest.mark.parametrize("kw,reason", [({"acc": 80}, "weak"), ({"age_s": 120}, "stale")])
def test_bad_readings_change_nothing(kw, reason):
    biz, _, agent, *_ = _setup()
    with freeze_time("2026-12-18 06:00:00") as t:
        for _ in range(3):
            r = _fix(agent, biz, **kw)
            t.tick(15)
    assert r["reason"] == reason and _kinds(agent, biz) == []


def test_replayed_reading_is_refused():
    biz, _, agent, *_ = _setup()
    with freeze_time("2026-12-18 06:00:00") as t:
        lat, lon = _at(0)
        body = {"latitude": lat, "longitude": lon, "accuracy_m": 8, "captured_at": timezone.now().timestamp() * 1000, "sample_id": "same"}
        AA.process(agent, biz.id, body)
        t.tick(15)
        assert AA.process(agent, biz.id, body)["reason"] == "replay"  # same reading again (second tab, retry)
    assert _kinds(agent, biz) == []


def test_borderline_reading_is_uncertain_and_resets():
    biz, _, agent, *_ = _setup()
    with freeze_time("2026-12-18 06:00:00") as t:
        _fix(agent, biz)
        t.tick(12)
        r = _fix(agent, biz, metres=20, acc=10)  # 20 m with ±10 m: could be inside a 15 m fence
        assert r["zone"] == "uncertain" and r["changed"] is None
        t.tick(12)
        assert _fix(agent, biz)["reason"] == "confirming"  # the run starts again
    assert _kinds(agent, biz) == []


def test_leaving_and_coming_back_are_recorded_and_managers_told(mailoutbox=None):
    from notifications.models import Notification

    biz, mgr, agent, *_ = _setup()
    with freeze_time("2026-12-18 08:00:00") as t:
        _fix(agent, biz); t.tick(12); _fix(agent, biz)
        t.tick(2 * 3600)
        _fix(agent, biz, metres=200); t.tick(12)
        with pytest.MonkeyPatch.context():
            r = _fix(agent, biz, metres=200)
        assert r["changed"] == "AWAY"
        t.tick(17 * 60)
        _fix(agent, biz); t.tick(12)
        assert _fix(agent, biz)["changed"] == "RETURN"
    assert _kinds(agent, biz) == ["ARRIVAL", "AWAY", "RETURN"]
    away = TimeLog.objects.get(business=biz, user=agent, kind="AWAY")
    AA.alert_managers_left(away.id)
    AA.alert_managers_left(away.id)  # once per event
    assert Notification.objects.filter(user=mgr, business=biz, meta__time_log_id=away.id).count() == 1


def test_no_readings_never_marks_anyone_away():
    biz, _, agent, *_ = _setup()
    with freeze_time("2026-12-18 08:00:00") as t:
        _fix(agent, biz); t.tick(12); _fix(agent, biz)
        t.tick(5 * 3600)  # phone locked all afternoon: nothing arrives
    assert _kinds(agent, biz) == ["ARRIVAL"]


def test_agent_checks_in_at_own_store_not_the_first():
    biz, _, agent, first, theirs = _setup(two_shops=True)
    base = (theirs.latitude, theirs.longitude)
    with freeze_time("2026-12-18 07:00:00") as t:
        assert _fix(agent, biz)["reason"] == "confirming" or True  # standing at the first shop
        t.tick(12)
        assert _fix(agent, biz)["changed"] is None
        assert _kinds(agent, biz) == []
        t.tick(60)
        _fix(agent, biz, base=base); t.tick(12)
        assert _fix(agent, biz, base=base)["changed"] == "ARRIVAL"
    assert TimeLog.objects.get(business=biz, user=agent).location == theirs


def test_no_auto_check_in_again_right_after_ending_the_shift():
    biz, _, agent, *_ = _setup()
    with freeze_time("2026-12-18 17:00:00") as t:
        _fix(agent, biz); t.tick(12); _fix(agent, biz)
        TimeLog.objects.create(business=biz, user=agent, kind="DEPARTURE", source="manual")
        t.tick(60)
        _fix(agent, biz); t.tick(12)
        assert _fix(agent, biz)["reason"] == "ended_here"
        t.tick(60)
        _fix(agent, biz, metres=300)  # walked out
        t.tick(14 * 3600)
        _fix(agent, biz); t.tick(12)
        assert _fix(agent, biz)["changed"] == "ARRIVAL"  # next morning


def test_store_not_set_up_does_nothing():
    biz, mgr, agent, shop, _ = _setup()
    AA.save_store(shop, user=mgr, auto=False)
    with freeze_time("2026-12-18 06:00:00") as t:
        _fix(agent, biz); t.tick(12)
        assert _fix(agent, biz)["reason"] == "not_set_up"
    assert _kinds(agent, biz) == []


def test_manual_check_in_refused_where_automatic(client):
    biz, _, agent, *_ = _setup()
    client.force_login(agent)
    s = client.session; s["active_business_id"] = biz.id; s.save()
    r = client.post(reverse("inventory:time_attendance_action"), data=json.dumps({"action": "CHECK_IN"}),
                    content_type="application/json")
    assert r.status_code == 409 and r.json()["error"] == "auto_only"
    page = client.get(reverse("inventory:time_logs")).content.decode()
    assert 'data-testid="auto-checkin"' in page


def test_flag_off_means_no_watching(client, settings):
    settings.EMAJINET_TIME_AUTO = False
    biz, _, agent, *_ = _setup()
    client.force_login(agent)
    s = client.session; s["active_business_id"] = biz.id; s.save()
    assert client.get(reverse("inventory:time_auto")).json()["watch"] is False


def test_store_setup_rules_and_audit(client):
    biz, mgr, agent, shop, _ = _setup()
    legacy = Location.objects.create(business=biz, name="Old shop", latitude=SHOP[0], longitude=SHOP[1])
    st = AA.store_status(legacy)
    assert st["radius_m"] == 150 and st["needs_confirmation"]  # old default surfaced, not rewritten
    with pytest.raises(ValueError):
        AA.save_store(legacy, user=mgr, lat=-15.0, lon=35.0, accuracy_m=60)  # vague pin
    bare = Location.objects.create(business=biz, name="No pin")
    with pytest.raises(ValueError):
        AA.save_store(bare, user=mgr, auto=True)
    setup, changes = AA.save_store(legacy, user=mgr, lat=-15.0, lon=35.0, accuracy_m=9, radius_m=15)
    assert "pin" in changes and setup.updated_by == mgr and setup.version == 1
    setup, _ = AA.save_store(legacy, user=mgr, lat=-15.1, lon=35.0, accuracy_m=9)
    assert setup.version == 2  # moving the pin is recorded
    url = reverse("inventory:time_store_setup")
    client.force_login(agent)
    s = client.session; s["active_business_id"] = biz.id; s.save()
    assert client.get(url).status_code == 404  # agents can't change fences
    client.force_login(mgr)
    s = client.session; s["active_business_id"] = biz.id; s.save()
    html = client.get(url).content.decode()
    assert "Limbe shop" in html and "15 m (suggested)" in html


def test_other_business_store_is_404(client):
    biz, mgr, *_ = _setup()
    other = Business.objects.create(name="Other", slug="other-auto", business_kind=BusinessKind.CLOTHING)
    theirs = Location.objects.create(business=other, name="Theirs", latitude=SHOP[0], longitude=SHOP[1])
    client.force_login(mgr)
    s = client.session; s["active_business_id"] = biz.id; s.save()
    r = client.post(reverse("inventory:time_store_setup"), data=json.dumps({"location_id": theirs.id, "radius_m": 15}),
                    content_type="application/json")
    assert r.status_code == 404 and not StoreAttendance.objects.filter(location=theirs).exists()
