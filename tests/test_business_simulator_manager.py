"""Managers can open the business simulator, and it shows their real month for any vertical."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from tenants.models import Business, Membership

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind", ["LIQUOR", "PHONES"])
def test_manager_opens_simulator(kind):
    biz = Business.objects.create(name=f"Sim {kind}", business_kind=kind, slug=f"sim-{kind.lower()}", status="ACTIVE")
    u = get_user_model().objects.create_user(username=f"m-{kind}@sim.test", email=f"m-{kind}@sim.test", password="x-pass-123")
    Membership.objects.create(user=u, business=biz, role="MANAGER", status="ACTIVE")
    c = Client(); c.force_login(u)
    s = c.session; s["active_business_id"] = biz.pk; s.save()
    r = c.get(reverse("simulator:business_home"))
    assert r.status_code == 200, r.get("Location")
    html = r.content.decode()
    assert 'data-testid="business-simulator"' in html
    assert 'id="l-price"' in html and 'id="chart"' in html
    assert r.context["baseline"]["has_data"] is False
