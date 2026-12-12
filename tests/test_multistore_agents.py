"""Multi-store agents (2.0): one person, one login, memberships in several stores,
each isolated. Invites never demote, re-role or hijack."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from tenants.models import Membership
from tenants.services.invites import accept_invite_by_token, create_agent_invite

pytestmark = pytest.mark.django_db
User = get_user_model()


def _store(kind=BusinessKind.MIXED_RETAIL):
    from tests.critical.conftest import bootstrap_business_with_user

    manager, business, location = bootstrap_business_with_user(kind, role="MANAGER")
    return manager, business, location


def _invite(business, manager, email, role="AGENT"):
    inv, _ = create_agent_invite(tenant=business, created_by=manager, email=email, role=role)
    return inv


def test_existing_agent_joins_second_store_keeps_first():
    m1, b1, _ = _store()
    m2, b2, _ = _store(BusinessKind.LIQUOR)
    agent = User.objects.create_user("ann", "ann@example.com", "pw-Ann-12345")
    accept_invite_by_token(token=_invite(b1, m1, "ann@example.com").token, user=agent)
    accept_invite_by_token(token=_invite(b2, m2, "ann@example.com").token, user=agent)
    active = Membership.objects.filter(user=agent, status="ACTIVE")
    assert set(active.values_list("business_id", flat=True)) == {b1.pk, b2.pk}
    assert User.objects.filter(email__iexact="ann@example.com").count() == 1


def test_invite_never_demotes_existing_manager():
    m1, b1, _ = _store()
    inv = _invite(b1, m1, (m1.email or "m@example.com"))
    _, mem = accept_invite_by_token(token=inv.token, user=m1)
    assert mem.role == "MANAGER"
    assert Membership.objects.filter(user=m1, business=b1, status="ACTIVE").count() == 1


def test_second_store_does_not_force_password_change():
    m1, b1, _ = _store()
    m2, b2, _ = _store()
    agent = User.objects.create_user("bob", "bob@example.com", "pw-Bob-12345")
    accept_invite_by_token(token=_invite(b1, m1, "bob@example.com").token, user=agent)
    prof = getattr(agent, "profile", None)
    if prof is None:
        pytest.skip("no profile model")
    prof.force_password_change = False
    prof.save(update_fields=["force_password_change"])
    accept_invite_by_token(token=_invite(b2, m2, "bob@example.com").token, user=agent)
    prof.refresh_from_db()
    assert prof.force_password_change is False


def test_signed_in_user_cannot_redeem_someone_elses_invite(client):
    m1, b1, _ = _store()
    inv = _invite(b1, m1, "carol@example.com")
    intruder = User.objects.create_user("eve", "eve@example.com", "pw-Eve-12345")
    client.force_login(intruder)
    resp = client.get(reverse("tenants:invite_accept", args=[inv.token]))
    assert resp.status_code == 403
    assert not Membership.objects.filter(user=intruder, business=b1).exists()


def test_switch_only_to_own_memberships_and_removal_keeps_user(client):
    m1, b1, _ = _store()
    m2, b2, _ = _store()
    _, b3, _ = _store()
    agent = User.objects.create_user("dan", "dan@example.com", "pw-Dan-12345")
    accept_invite_by_token(token=_invite(b1, m1, "dan@example.com").token, user=agent)
    accept_invite_by_token(token=_invite(b2, m2, "dan@example.com").token, user=agent)
    client.force_login(agent)
    client.get(reverse("tenants:set_active", args=[b3.pk]))
    assert client.session.get("active_business_id") != b3.pk
    client.get(reverse("tenants:set_active", args=[b2.pk]))
    assert client.session.get("active_business_id") == b2.pk
    # Store 2 removes the agent: the person and store 1 membership survive,
    # and store 2 stops resolving for them.
    Membership.objects.filter(user=agent, business=b2).update(status="INACTIVE")
    from tenants.resolution import _has_membership
    assert not _has_membership(agent, b2)
    assert _has_membership(agent, b1)
    assert User.objects.filter(pk=agent.pk, is_active=True).exists()
