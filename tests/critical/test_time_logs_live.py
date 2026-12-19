"""Time Logs (owner brief 2026-12-18): the manager who checks in shows up in the team totals,
the totals refresh without a reload, and a failure never shows as plausible zeros."""
import json
from datetime import datetime, time

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models_attendance import TimeLog
from tenants.models import Business, Membership

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
User = get_user_model()


def _login(client, user, biz):
    client.force_login(user)
    s = client.session
    s["active_business_id"] = biz.id
    s.save()


def _act(client, action, **extra):
    return client.post(reverse("inventory:time_attendance_action"), data=json.dumps({"action": action, **extra}),
                       content_type="application/json")


def _kpis(client):
    r = client.get(reverse("inventory:time_logs_api"), {"day": timezone.localdate().isoformat()})
    assert r.status_code == 200, r.content[:300]
    return r.json()["kpis"]


@pytest.mark.parametrize("role", ["MANAGER", "ADMIN", "AGENT"])
def test_manager_who_checks_in_is_counted(client, role):
    u = User.objects.create_user(username=f"m_{role}", password="x")
    biz = Business.objects.create(name=f"Sunset {role}", slug=f"sunset-{role.lower()}", business_kind=BusinessKind.CLOTHING)
    Membership.objects.create(business=biz, user=u, role=role, status="ACTIVE")
    _login(client, u, biz)
    assert _kpis(client)["present_today"] == 0
    assert _act(client, "CHECK_IN").status_code == 200
    k = _kpis(client)
    assert k["present_today"] == 1 and k["active_shifts"] == 1


def test_owner_without_membership_row_is_counted(client):
    u = User.objects.create_user(username="owner_nomember", password="x")
    biz = Business.objects.create(name="Sunset O", slug="sunset-o", business_kind=BusinessKind.CLOTHING, created_by=u)
    Membership.objects.filter(business=biz, user=u).delete()
    TimeLog.objects.create(business=biz, user=u, kind="ARRIVAL")
    other = User.objects.create_user(username="mgr2", password="x")
    Membership.objects.create(business=biz, user=other, role="MANAGER", status="ACTIVE")
    _login(client, other, biz)
    k = _kpis(client)
    assert k["present_today"] == 1 and k["active_shifts"] == 1


def test_team_block_refreshes_without_reload(client):
    mgr = User.objects.create_user(username="live_mgr", password="x")
    agent = User.objects.create_user(username="live_agent", password="x", first_name="Grace")
    biz = Business.objects.create(name="Sunset L", slug="sunset-l", business_kind=BusinessKind.CLOTHING)
    Membership.objects.create(business=biz, user=mgr, role="MANAGER", status="ACTIVE")
    Membership.objects.create(business=biz, user=agent, role="AGENT", status="ACTIVE")
    _login(client, mgr, biz)
    page = client.get(reverse("inventory:time_logs")).content.decode()
    assert 'data-testid="team-today"' in page and 'id="tt-body"' in page
    TimeLog.objects.create(business=biz, user=agent, kind="ARRIVAL")  # agent checks in on another phone
    r = client.get(reverse("inventory:time_logs_api"), {"partial": "team"}).json()
    assert r["ok"] and r["kpis"]["at_shop"] == 1 and "Grace" in r["html"] and "Active" in r["html"]


def test_failure_is_shown_not_zeros(client, monkeypatch):
    from inventory import views_time

    mgr = User.objects.create_user(username="err_mgr", password="x")
    biz = Business.objects.create(name="Sunset E", slug="sunset-e", business_kind=BusinessKind.CLOTHING)
    Membership.objects.create(business=biz, user=mgr, role="MANAGER", status="ACTIVE")
    _login(client, mgr, biz)

    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(views_time, "_collect_manager_overview", boom)
    page = client.get(reverse("inventory:time_logs")).content.decode()
    assert 'data-testid="time-load-error"' in page and 'data-testid="team-today"' not in page
    r = client.get(reverse("inventory:time_logs_api"), {"partial": "team"})
    assert r.status_code == 503 and r.json()["ok"] is False


def test_agent_sees_only_their_own_shift(client):
    mgr = User.objects.create_user(username="own_mgr", password="x")
    agent = User.objects.create_user(username="own_agent", password="x")
    biz = Business.objects.create(name="Sunset A", slug="sunset-a", business_kind=BusinessKind.CLOTHING)
    Membership.objects.create(business=biz, user=mgr, role="MANAGER", status="ACTIVE")
    Membership.objects.create(business=biz, user=agent, role="AGENT", status="ACTIVE")
    TimeLog.objects.create(business=biz, user=mgr, kind="ARRIVAL")
    _login(client, agent, biz)
    page = client.get(reverse("inventory:time_logs")).content.decode()
    assert 'data-testid="team-today"' not in page and 'data-testid="my-shift"' in page and "own_mgr" not in page
