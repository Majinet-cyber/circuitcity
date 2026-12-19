"""Time-away policy and attendance reports (brief 2026-12-18, scenarios A and B).
One set of figures everywhere; nothing deducted without a manager's approval; only minutes GPS saw count."""
import csv
import io
from datetime import datetime, timedelta, timezone as dt_tz
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from freezegun import freeze_time

from inventory.business_kinds import BusinessKind
from inventory.models import Location
from inventory.models_attendance import AttendanceAdjustment as Adj
from inventory.models_attendance import AttendanceMonth, AttendancePolicy, TimeLog
from inventory.services import attendance_policy as P
from inventory.services import attendance_report as R
from inventory.services import auto_attendance as AA
from tenants.models import Business, Membership
from wallet.models import Payslip, TxnType, WalletTransaction

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
User = get_user_model()
SHOP = (Decimal("-15.786100"), Decimal("35.005800"))
BASIS = "Signed contract, section 7: unpaid absence"


@pytest.fixture(autouse=True)
def _flags(settings):
    settings.EMAJINET_TIME_AUTO = settings.EMAJINET_TIME_REPORTS = settings.EMAJINET_TIME_POLICY = True


def utc(d, h, m=0, month=12, year=2026):
    """Local Blantyre time (UTC+2) as an aware datetime."""
    return datetime(year, month, d, h, m, tzinfo=dt_tz.utc) - timedelta(hours=2)


@pytest.fixture
def shop(db):
    mgr = User.objects.create_user(username="pol_mgr", password="x", email="m@example.com")
    agent = User.objects.create_user(username="pol_agent", password="x", first_name="Grace")
    biz = Business.objects.create(name="Sunset", slug="sunset-pol", business_kind=BusinessKind.CLOTHING)
    loc = Location.objects.create(business=biz, name="Limbe", latitude=SHOP[0], longitude=SHOP[1])
    Membership.objects.create(business=biz, user=mgr, role="MANAGER", status="ACTIVE")
    Membership.objects.create(business=biz, user=agent, role="AGENT", status="ACTIVE", location=loc)
    AA.save_store(loc, user=mgr, radius_m=15, auto=True)
    return biz, mgr, agent, loc


def ev(shop, kind, at, **kw):
    biz, _, agent, loc = shop
    return TimeLog.objects.create(business=biz, user=agent, location=loc, kind=kind, ts=at, **kw)


def incident(shop, day=10, out=(10, 4), back=(10, 21), confirmed=17 * 60, month=12):
    """A GPS-confirmed time away inside an 08:00-17:00 shift."""
    g = {"source": "auto", "verified": True}
    ev(shop, "ARRIVAL", utc(day, 8, month=month), **g)
    a = ev(shop, "AWAY", utc(day, *out, month=month), confirmed_secs=confirmed, **g)
    ev(shop, "RETURN", utc(day, *back, month=month), **g)
    ev(shop, "DEPARTURE", utc(day, 17, month=month), source="manual")
    return a


def policy(shop, when, **kw):
    _, mgr, _, loc = shop
    args = {"on": True, "grace": 5, "method": "per_minute", "rate": "100", "max_per_day": "5000", "authority": BASIS}
    with freeze_time(when):
        return P.save_policy(loc, user=mgr, **{**args, **kw})


def sync(shop):
    return P.sync(shop[0].id, utc(1, 0), utc(31, 0))


def login(client, user, biz):
    client.force_login(user)
    s = client.session
    s["active_business_id"] = biz.id
    s.save()


# ------------------------------------------------------------------ scenario A
def scenario_a(shop):
    g = {"source": "auto", "verified": True}
    ev(shop, "ARRIVAL", utc(10, 8), **g)
    ev(shop, "AWAY", utc(10, 10, 4), confirmed_secs=17 * 60, **g)
    ev(shop, "RETURN", utc(10, 10, 21), **g)
    for kind, h, m in (("BREAK", 12, 0), ("BREAK_END", 12, 30), ("OFFSITE", 14, 0), ("ONSITE", 14, 45), ("DEPARTURE", 17, 0)):
        ev(shop, kind, utc(10, h, m), source="manual")


def test_scenario_a_every_minute_reconciles_everywhere(shop, client):
    biz, mgr, agent, loc = shop
    scenario_a(shop)
    with freeze_time(utc(20, 12)):
        r = R.build(biz.id, utc(1, 0), utc(21, 0))["rows"][0]
        m = {k: r[k] // 60 for k in R.SECS}
        assert (m["shop"], m["offsite"], m["break"], m["away"], m["worked"]) == (448, 45, 30, 17, 493)  # 7h28, 45, 30, 17, 8h13
        assert m["shop"] + m["offsite"] + m["break"] + m["away"] == 9 * 60
        assert m["away_confirmed"] == 17 and m["away_unseen"] == 0 and r["days"] == 1

        login(client, mgr, biz)
        url = reverse("inventory:time_report")
        page = client.get(url).content.decode()
        assert "8h 13m" in page and "7h 28m" in page
        row = list(csv.DictReader(io.StringIO(client.get(url + "?format=csv").content.decode())))[0]
        assert (row["At shop (minutes)"], row["Total work (minutes)"], row["Breaks (minutes)"]) == ("448", "493", "30")
        pdf = client.get(url + "?format=pdf")
        assert pdf["Content-Type"] == "application/pdf" and pdf.content[:5] == b"%PDF-"

        from wallet.views import _attendance_summary_for_payslip

        slip = _attendance_summary_for_payslip(agent, biz, 2026, 12)
        assert slip["worked_seconds"] == 493 * 60 and slip["hours_worked"] == "8.22" and slip["days_worked"] == 1


def test_readings_while_away_are_counted_but_a_silent_phone_is_not(shop):
    """Real readings through the engine: 17 min seen; then the same absence with the phone asleep."""
    biz, _, agent, _ = shop

    def fix(metres):
        return AA.process(agent, biz.id, {
            "latitude": float(SHOP[0]) + metres / 111_320, "longitude": float(SHOP[1]), "accuracy_m": 7,
            "captured_at": timezone.now().timestamp() * 1000, "sample_id": f"p{timezone.now().timestamp()}"})

    def leave(t, minutes, silent):
        fix(200); t.tick(15); assert fix(200)["changed"] == "AWAY"
        if silent:
            t.tick(minutes * 60 - 15)
        else:
            t.tick(45)
            for _ in range(minutes - 1):
                fix(200); t.tick(60)
        fix(0); t.tick(15); assert fix(0)["changed"] == "RETURN"

    with freeze_time(utc(10, 8)) as t:
        fix(0); t.tick(15); fix(0); t.tick(3600)
        leave(t, 17, silent=False); t.tick(3600)
        leave(t, 100, silent=True)
    seen, asleep = TimeLog.objects.filter(kind="AWAY").order_by("ts")
    assert seen.confirmed_secs == 17 * 60
    assert asleep.confirmed_secs == 15  # only until the last reading; 100 unseen minutes are not evidence
    with freeze_time(utc(10, 14)):
        r = R.build(biz.id, utc(10, 0), utc(11, 0))["rows"][0]
    assert r["away_unseen"] == 100 * 60 - 15


# ------------------------------------------------------------------ scenario B: policy
def test_no_policy_or_flag_off_means_no_adjustments(shop, settings):
    incident(shop)
    assert sync(shop) == 0
    policy(shop, utc(1, 0), on=False)
    assert sync(shop) == 0
    policy(shop, utc(2, 0))
    settings.EMAJINET_TIME_POLICY = False
    assert sync(shop) == 0 and not Adj.objects.exists()


def test_seventeen_minutes_with_five_allowed_gives_twelve_once(shop):
    incident(shop)
    policy(shop, utc(1, 0))
    assert sync(shop) == 1 and sync(shop) == 0  # running it again proposes nothing new
    a = Adj.objects.get()
    assert (a.confirmed_minutes, a.grace_minutes, a.eligible_minutes, a.amount) == (17, 5, 12, Decimal("1200.00"))
    assert a.status == "proposed" and not WalletTransaction.objects.exists()  # proposing moves no money


@pytest.mark.parametrize("change", [
    {"confirmed_secs": 4 * 60},                    # phone asleep for most of it
    {"confirmed_secs": None}, {"verified": None},  # not proven
    {"source": "manual"},                          # tapped by hand
])
def test_unproven_time_is_never_eligible(shop, change):
    a = incident(shop)
    TimeLog.objects.filter(pk=a.pk).update(**change)
    policy(shop, utc(1, 0))
    assert sync(shop) == 0


def test_open_shift_exempt_person_and_earlier_incidents_are_left_out(shop):
    g = {"source": "auto", "verified": True}
    ev(shop, "ARRIVAL", utc(9, 8), **g)
    ev(shop, "AWAY", utc(9, 9), confirmed_secs=3600, **g)  # never came back: no proven end
    incident(shop, day=10)
    policy(shop, utc(11, 0))  # later than both: a rule never reaches back
    assert sync(shop) == 0
    policy(shop, utc(12, 0), exempt=[str(shop[2].id)])
    incident(shop, day=13)
    assert sync(shop) == 0


def test_daily_limit_and_rule_in_force_at_the_time(shop):
    g = {"source": "auto", "verified": True}
    policy(shop, utc(1, 0), max_per_day="2000")
    ev(shop, "ARRIVAL", utc(10, 8), **g)
    for h in (9, 11):
        ev(shop, "AWAY", utc(10, h), confirmed_secs=17 * 60, **g)
        ev(shop, "RETURN", utc(10, h, 17), **g)
    ev(shop, "DEPARTURE", utc(10, 17))
    policy(shop, utc(11, 0), grace=0, rate="900")  # a later change must not apply to the 10th
    assert sync(shop) == 2
    assert [a.amount for a in Adj.objects.order_by("started_at")] == [Decimal("1200.00"), Decimal("800.00")]
    assert {a.policy.version for a in Adj.objects.all()} == {1}


@pytest.mark.parametrize("bad", [{"authority": ""}, {"rate": ""}, {"rate": "-5"}, {"rate": "NaN"}, {"max_per_day": ""}, {"grace": "x"}])
def test_a_deduction_policy_needs_amount_limit_and_basis(shop, bad):
    with pytest.raises(P.PolicyError):
        policy(shop, utc(1, 0), **bad)
    assert not AttendancePolicy.objects.exists()


# ------------------------------------------------------------------ decisions and money
@pytest.fixture
def proposed(shop):
    incident(shop)
    policy(shop, utc(1, 0))
    sync(shop)
    return Adj.objects.get()


def test_approval_posts_once_and_reversal_cancels_it(shop, proposed):
    from wallet.views import _compute_breakdown

    biz, mgr, agent, _ = shop
    P.approve(proposed.id, biz.id, user=mgr)
    P.approve(proposed.id, biz.id, user=mgr)  # double tap
    t = WalletTransaction.objects.get()
    assert (t.amount, t.type, t.business, t.agent) == (Decimal("-1200.00"), TxnType.PENALTY, biz, agent)
    first, last = datetime(2026, 12, 1).date(), datetime(2026, 12, 31).date()
    assert _compute_breakdown(agent, first, last, biz)["penalties"] == Decimal("1200.00")
    with pytest.raises(P.PolicyError):
        P.reverse(proposed.id, biz.id, user=mgr, note="")
    P.reverse(proposed.id, biz.id, user=mgr, note="Was at the bank for us")
    P.reverse(proposed.id, biz.id, user=mgr, note="again")
    assert WalletTransaction.objects.count() == 2
    assert _compute_breakdown(agent, first, last, biz)["penalties"] == 0
    proposed.refresh_from_db()
    assert [e.action for e in proposed.events.all()] == ["proposed", "approved", "reversed"]


def test_money_moves_to_the_next_month_when_the_payslip_is_already_made(shop, proposed):
    biz, mgr, agent, _ = shop
    Payslip.objects.create(business=biz, agent=agent, year=2026, month=12)
    P.approve(proposed.id, biz.id, user=mgr)
    assert str(WalletTransaction.objects.get().effective_date) == "2027-01-01"
    Payslip.objects.create(business=biz, agent=agent, year=2027, month=1)
    P.reverse(proposed.id, biz.id, user=mgr, note="Mistake")
    back = WalletTransaction.objects.get(amount__gt=0)
    assert (back.type, str(back.effective_date)) == (TxnType.BONUS, "2027-02-01")  # payslips count bonuses as pay


def test_explained_incidents_need_a_reason_and_nobody_decides_their_own(shop, proposed):
    biz, mgr, agent, _ = shop
    P.explain(proposed.id, biz.id, user=agent, text="I was sent to the bank")
    with pytest.raises(P.PolicyError):
        P.approve(proposed.id, biz.id, user=mgr)
    with pytest.raises(P.PolicyError):
        P.approve(proposed.id, biz.id, user=agent, note="ok")
    Adj.objects.filter(pk=proposed.pk).update(user=mgr)
    with pytest.raises(P.PolicyError):
        P.waive(proposed.id, biz.id, user=mgr)
    Adj.objects.filter(pk=proposed.pk).update(user=agent)
    assert P.waive(proposed.id, biz.id, user=mgr, note="Agreed").status == "waived"
    with pytest.raises(P.PolicyError):
        P.approve(proposed.id, biz.id, user=mgr, note="changed my mind")
    assert not WalletTransaction.objects.exists()


def test_flag_only_policy_can_never_post_money(shop):
    incident(shop)
    policy(shop, utc(1, 0), method="flag")
    sync(shop)
    a = Adj.objects.get()
    assert a.amount is None
    with pytest.raises(P.PolicyError):
        P.approve(a.id, shop[0].id, user=shop[1])
    assert not WalletTransaction.objects.exists()


def test_correcting_the_record_cancels_the_proposal(shop, proposed, client):
    biz, mgr, _, _ = shop
    login(client, mgr, biz)
    log = proposed.away_log
    with freeze_time(utc(12, 12)):
        client.post(reverse("inventory:time_log_correct", args=[log.id]),
                    {"reason": "Left later", "date": "2026-12-10", "time": "10:15", "kind": "AWAY"})
    proposed.refresh_from_db(); log.refresh_from_db()
    assert proposed.status == "void" and log.source == "manager" and log.confirmed_secs is None
    assert sync(shop) == 0


def test_another_business_money_stays_out_of_this_payslip(shop):
    from wallet.views import _compute_breakdown

    biz, _, agent, _ = shop
    other = Business.objects.create(name="Other", slug="other-pol", business_kind=BusinessKind.CLOTHING)
    for b, amt in ((biz, -100), (other, -900), (None, -50)):
        WalletTransaction.objects.create(agent=agent, business=b, type=TxnType.PENALTY, amount=amt,
                                         effective_date=datetime(2026, 12, 5).date())
    d = datetime(2026, 12, 1).date(), datetime(2026, 12, 31).date()
    got = _compute_breakdown(agent, *d, biz)["penalties"]
    mine = sum(-t.amount for t in WalletTransaction.objects.filter(agent=agent).exclude(business=other))
    assert got == mine


def test_old_unreviewed_fines_stay_off(shop):
    from wallet.models import AttendanceLog
    from wallet.services import apply_attendance_dispositions

    AttendanceLog.objects.create(agent=shop[2], date=datetime(2026, 12, 10).date(),
                                 check_in=datetime(2026, 12, 10, 10, 0).time())
    apply_attendance_dispositions(datetime(2026, 12, 10).date())
    assert not WalletTransaction.objects.exists()


# ------------------------------------------------------------------ month end
def test_shift_over_month_end_is_split_not_doubled(shop):
    biz = shop[0]
    ev(shop, "ARRIVAL", utc(30, 20, month=11))
    ev(shop, "DEPARTURE", utc(1, 4))
    with freeze_time(utc(5, 8)):
        nov = R.build(biz.id, *R.month_window(2026, 11))["rows"][0]
        dec = R.build(biz.id, *R.month_window(2026, 12))["rows"][0]
    assert (nov["worked"], dec["worked"]) == (4 * 3600, 4 * 3600)
    assert (nov["days"], dec["days"]) == (1, 0)


@pytest.mark.parametrize("later", [False, True])
def test_forgotten_clock_out_never_invents_hours(shop, later):
    biz = shop[0]
    ev(shop, "ARRIVAL", utc(30, 8, month=11))
    ev(shop, "BREAK", utc(30, 12, month=11))
    if later:
        ev(shop, "ARRIVAL", utc(2, 8)); ev(shop, "DEPARTURE", utc(2, 17))
    with freeze_time(utc(9, 8)):
        r = R.build(biz.id, *R.month_window(2026, 11))["rows"][0]
    assert r["worked"] == 4 * 3600 and r["break"] == 0 and r["unresolved"] == 1


def test_lateness_only_against_hours_the_business_set(shop):
    from timelogs.models import WorkingHours

    biz = shop[0]
    ev(shop, "ARRIVAL", utc(10, 8, 40)); ev(shop, "DEPARTURE", utc(10, 17))
    with freeze_time(utc(20, 8)):
        r = R.build(biz.id, utc(1, 0), utc(20, 0))["rows"][0]
        assert R.cell(r, "late_minutes") == "No hours set"
        WorkingHours.objects.create(business=biz, scheduled_start="08:00", scheduled_end="17:00", is_active=True)
        assert R.build(biz.id, utc(1, 0), utc(20, 0))["rows"][0]["late_minutes"] == 40


def test_month_is_saved_once_and_corrections_add_a_version(shop, client):
    from inventory.tasks_attendance import close_last_month

    biz, mgr, *_ = shop
    incident(shop, day=10, month=11)
    with freeze_time(utc(1, 1)):  # just after midnight in Blantyre, still November in UTC
        assert close_last_month() == {"saved": 1, "already": 0, "failed": 0}
        assert close_last_month()["already"] == 1
        first = AttendanceMonth.objects.get()
        assert (first.year, first.month, first.data["total"]["days"]) == (2026, 11, 1)
        with pytest.raises(ValueError):
            R.close_month(biz.id, 2026, 12)
        TimeLog.objects.filter(kind="DEPARTURE").update(ts=utc(10, 16, month=11))
        login(client, mgr, biz)
        url = reverse("inventory:time_month_again")
        client.post(url, {"year": 2026, "month": 11})
        client.post(url, {"year": 2026, "month": 11})  # nothing new the second time
    v1, v2 = AttendanceMonth.objects.order_by("version")
    assert v1.data["total"]["worked"] - v2.data["total"]["worked"] == 3600
    assert v1.data == first.data


# ------------------------------------------------------------------ access
def test_agents_see_only_themselves_and_other_businesses_get_404(shop, proposed, client):
    biz, mgr, agent, loc = shop
    peer = User.objects.create_user(username="pol_peer", password="x", first_name="Peter")
    Membership.objects.create(business=biz, user=peer, role="AGENT", status="ACTIVE", location=loc)
    TimeLog.objects.create(business=biz, user=peer, location=loc, kind="ARRIVAL", ts=utc(10, 8))
    TimeLog.objects.create(business=biz, user=peer, location=loc, kind="DEPARTURE", ts=utc(10, 9))
    report, reviews = reverse("inventory:time_report"), reverse("inventory:time_reviews")
    with freeze_time(utc(20, 8)):
        login(client, peer, biz)
        for q in ("", f"?person={agent.id}", "?format=csv", f"?format=csv&person={agent.id}"):
            assert "Grace" not in client.get(report + q).content.decode()
        assert "Grace" not in client.get(reviews).content.decode()
        assert client.post(reviews, {"id": proposed.id, "action": "waive"}).status_code == 404
        assert client.get(reverse("inventory:time_policy")).status_code == 404

        other = Business.objects.create(name="Other", slug="other-pol2", business_kind=BusinessKind.CLOTHING)
        boss = User.objects.create_user(username="pol_boss", password="x")
        Membership.objects.create(business=other, user=boss, role="MANAGER", status="ACTIVE")
        login(client, boss, other)
        assert client.post(reviews, {"id": proposed.id, "action": "approve"}).status_code == 404
        assert client.post(reverse("inventory:time_policy"), {"store": loc.id, "on": "1"}).status_code == 404
        assert client.get(report + f"?store={loc.id}").status_code == 404
        assert client.get(report + f"?person={agent.id}").status_code == 404
        assert "Grace" not in client.get(report + "?format=csv").content.decode()
    assert not WalletTransaction.objects.exists()


def test_pages_work_for_manager_and_agent_and_flags_hide_them(shop, proposed, client, settings):
    biz, mgr, agent, loc = shop
    pages = [reverse(f"inventory:{n}") for n in ("time_report", "time_reviews", "time_policy")]
    with freeze_time(utc(20, 8)):
        login(client, mgr, biz)
        html = client.get(pages[1]).content.decode()
        assert "Approve MWK 1,200.00 deduction" in html and BASIS in html
        client.post(pages[1], {"id": proposed.id, "action": "approve"})
        assert "Reverse and give the money back" in client.get(pages[1]).content.decode()
        bad = client.post(pages[2], {"store": loc.id, "on": "1", "grace": "5", "method": "per_minute", "rate": "77"})
        assert bad.status_code == 400 and b'value="77"' in bad.content  # what was typed is kept
        assert "Reports" in client.get(reverse("inventory:time_logs")).content.decode()
        assert client.get(pages[0] + f"?person={agent.id}").status_code == 200
        login(client, agent, biz)
        assert "My attendance" in client.get(pages[0]).content.decode()
        settings.EMAJINET_TIME_REPORTS = settings.EMAJINET_TIME_POLICY = False
        login(client, mgr, biz)
        assert [client.get(p).status_code for p in pages] == [404, 404, 404]


def test_csv_names_cannot_run_as_formulas():
    assert R.safe_cell("=HYPERLINK(1)").startswith("'=") and R.safe_cell("Grace") == "Grace"


def test_a_worker_can_start_and_knows_the_month_end_job():
    from cc.celery import app

    app.loader.import_default_modules()
    assert "inventory.tasks_attendance.close_last_month" in app.tasks
