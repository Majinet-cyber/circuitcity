"""Hardware businesses use the cement / bulk-goods screens (dashboard map and
sidebar point there); the cement views must let them in, or the dashboard
redirect loops (/inventory/dashboard/ <-> /verticals/cement/dashboard/)."""
import pytest
from django.contrib.auth import get_user_model

from tenants.models import Business, Membership

pytestmark = pytest.mark.critical


@pytest.mark.django_db
def test_hardware_manager_reaches_dashboard_without_redirect_loop(client):
    user = get_user_model().objects.create_user(username="hw", email="hw@example.com", password="Hw-Pass-2026!")
    biz = Business.objects.create(name="Hardware Loop Check", business_kind="hardware", created_by=user)
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    client.force_login(user)

    response = client.get("/", follow=True)
    assert response.status_code == 200
    assert len(response.redirect_chain) < 6, response.redirect_chain
    for path in ("/cement/stock/", "/cement/sell/", "/cement/products/"):
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code, r.get("Location"))  # rendered, not bounced
