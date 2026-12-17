"""Exercise the real tenant URLs with synthetic shops, not just the invitation service."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models import Location
from inventory.models_mixed_retail import RetailProduct
from tenants.models import AgentInvite, Membership
from tenants.services.invites import accept_invite_by_token, create_agent_invite, pending_invites_for_user
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
User = get_user_model()
EMAIL = "store-agent@example.com"


def shop():
    return bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")


def issue(owner, business, location, email=EMAIL):
    c = setup_authenticated_client(owner, business, location)
    response = c.post(reverse("tenants:create_agent_invite"),
                      {"invited_name": "Mwayi Banda", "email": email, "location_id": location.pk})
    assert response.status_code == 302 and "?" not in response.url
    return AgentInvite.all_objects.get(business=business, status="SENT")


def accept(invite):
    return reverse("tenants:invite_accept", args=[invite.token])


def test_password_once_then_inbox_and_scoped_switch(client):
    first, a, la = shop()
    second, b, _ = shop()
    lb = Location.objects.create(name="Other branch", business=b)
    initial = issue(first, a, la)
    other = issue(second, b, lb, EMAIL.upper())
    password = "NkQ2#long-pass123"
    response = client.post(accept(initial), {"password1": password, "password2": password, "name": "Mwayi Banda"})
    assert response.status_code == 302
    agent = User.objects.get(email__iexact=EMAIL)
    assert agent.check_password(password)
    assert client.session["active_business_id"] == a.pk
    for business, name in ((a, "North shelf"), (b, "South shelf")):
        RetailProduct.objects.create(business=business, name=name, unit="pcs", stock_quantity=4,
                                     cost_price=100, selling_price=200)
    home = client.get(reverse("mixed_retail:dashboard"))
    assert b'workspace-invitations' in home.content
    inbox = client.get(reverse("tenants:choose_business"))
    assert accept(other) in inbox.content.decode() and b"Accept and open store" in inbox.content
    assert client.get(accept(other)).status_code == 200
    assert not Membership.objects.filter(user=agent, business=b).exists()
    session = client.session
    session.update({"phone_pos_last": {"name": "North shelf"}, "mr_pick_saved": 3})
    session.save()
    assert client.post(accept(other)).status_code == 302
    assert client.session["active_business_id"] == b.pk
    assert not any(k in client.session for k in ("phone_pos_last", "mr_pick_saved"))
    assert not pending_invites_for_user(agent)
    assert client.post(accept(other)).status_code == 410
    agent.refresh_from_db()
    assert agent.check_password(password)
    assert Membership.objects.filter(user=agent, status="ACTIVE").count() == 2
    assert not agent.profile.force_password_change
    from django.contrib.auth.models import Group
    from tenants.utils_roles import get_role

    agent.groups.add(Group.objects.get_or_create(name="Manager")[0])
    assert get_role(agent, a) == "AGENT"
    assert get_role(agent, b) == "AGENT"
    for here, there, loc in [(b"South shelf", b"North shelf", lb), (b"North shelf", b"South shelf", la)]:
        page = client.get(reverse("mixed_retail:products"))
        assert page.status_code == 200
        assert here in page.content and there not in page.content
        assert client.session["active_location_id"] == loc.pk
        assert client.post(reverse("tenants:create_agent_invite"), {"invited_name": "Nobody"}).status_code == 403
        assert client.post(reverse("tenants:choose_business"), {"business_id": a.pk}).status_code == 302
    for data, headers in [({"_workspace_id": b.pk}, {}), ({}, {"HTTP_X_EMAJINET_WORKSPACE": str(b.pk)})]:
        assert client.post(reverse("mixed_retail:product_add"), data, **headers).status_code == 409


def test_existing_login_normal_sign_in_and_revocation(client):
    owner, a, loc = shop()
    agent = User.objects.create_user("member", EMAIL, "Kept-secret-234")
    inv = issue(owner, a, loc)
    assert inv.recipient_user_id == agent.pk and not inv.temp_password_hash
    assert pending_invites_for_user(agent) == [inv]
    for response in (client.get(accept(inv)), client.post(accept(inv), {"password1": "ignore"})):
        assert response.status_code == 302 and "next=" in response.url and reverse("accounts:login") in response.url
    agent.refresh_from_db()
    assert agent.check_password("Kept-secret-234")
    client.force_login(agent)
    assert accept(inv) in client.get(reverse("tenants:choose_business")).content.decode()
    manager = setup_authenticated_client(owner, a, loc)
    assert manager.post(reverse("tenants:revoke_agent_invite", args=[inv.pk])).status_code == 302
    assert client.post(accept(inv)).status_code == 410
    assert not pending_invites_for_user(agent)


def test_suspension_does_not_lock_other_store_or_leave_stale_access(client):
    owner, a, la = shop()
    other, b, lb = shop()
    agent = User.objects.create_user("member", EMAIL, "Kept-secret-234")
    for business, manager, loc in [(a, owner, la), (b, other, lb)]:
        inv = issue(manager, business, loc)
        accept_invite_by_token(token=inv.token, user=agent)
    member = Membership.objects.get(user=agent, business=b)
    client.force_login(agent)
    client.get(reverse("tenants:set_active", args=[b.pk]))
    assert client.session["active_business_id"] == b.pk
    c = setup_authenticated_client(other, b, lb)
    assert c.post(reverse("tenants:suspend_agent", args=[member.pk])).status_code == 302
    agent.refresh_from_db()
    assert agent.is_active
    client.get(reverse("mixed_retail:products"))
    assert client.session.get("active_business_id") == a.pk
    client.get(reverse("tenants:set_active", args=[b.pk]))
    assert client.session.get("active_business_id") != b.pk
    with pytest.raises(ValueError):
        accept_invite_by_token(token=inv.token, user=agent)
    assert Membership.objects.get(pk=member.pk).status == "SUSPENDED"


def test_inbox_excludes_others_expired_and_link_only(client):
    owner, a, loc = shop()
    _, _, foreign = shop()
    agent = User.objects.create_user("member", EMAIL, "Kept-secret-234")
    intruder = User.objects.create_user("other", "other@example.com", "sample")
    inv = issue(owner, a, loc)
    create_agent_invite(tenant=a, created_by=owner, invited_name="member")
    assert not pending_invites_for_user(intruder)
    client.force_login(intruder)
    assert client.post(accept(inv)).status_code == 403
    with pytest.raises(ValueError):
        accept_invite_by_token(token=inv.token, user=intruder)
    with pytest.raises(ValueError):
        create_agent_invite(tenant=a, created_by=owner, location=foreign)
    assert pending_invites_for_user(agent) == [inv]
    AgentInvite.all_objects.filter(pk=inv.pk).update(expires_at=timezone.now() - timedelta(seconds=2))
    assert not pending_invites_for_user(agent)
    assert not Membership.objects.filter(user__in=[intruder, agent]).exists()


def test_member_api_also_requires_agent_consent():
    owner, biz, loc = shop()
    agent = User.objects.create_user("pending", EMAIL, "SampleUnchanged7799!")
    c = setup_authenticated_client(owner, biz, loc)
    url = reverse("tenants:api_workspaces_members")
    result = c.post(url, {"email": agent.email, "role": "AGENT"}, content_type="application/json")
    assert result.status_code == 201
    assert result.json()["invitation"]["status"] == "SENT"
    assert not Membership.objects.filter(user=agent, business=biz).exists()
    assert len(pending_invites_for_user(agent)) == 1
    response = c.post(url, {"email": owner.email, "role": "AGENT"}, content_type="application/json")
    assert response.status_code == 409
    assert Membership.objects.get(user=owner, business=biz).role == "MANAGER"


def test_link_only_invitation_requires_confirmation_and_cannot_be_replayed(client):
    owner, biz, loc = shop()
    inv, _ = create_agent_invite(tenant=biz, created_by=owner, invited_name="Mwayi", location=loc,
                                 generate_temp_password=False)
    pwd = "Famous-Shoe-674x"
    response = client.post(accept(inv), {"email": EMAIL, "password1": pwd, "password2": pwd})
    assert response.status_code == 302
    original = User.objects.get(email=EMAIL)
    assert original.check_password(pwd)
    stranger = User.objects.create_user("visitor", "stranger@example.com", pwd)
    with pytest.raises(ValueError):
        accept_invite_by_token(token=inv.token, user=stranger)
    assert not Membership.objects.filter(user=stranger, business=biz).exists()
