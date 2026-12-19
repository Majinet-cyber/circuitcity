"""The old sell pages (scan-sold, scan-sell, sell/quick) are retired.

Opening one sends the user to their vertical's current Sell screen instead of the
legacy "Mark item as SOLD" form; posts from older clients still reach the original
handler (covered by tests/critical/test_phones_scan_in.py).
"""
import pytest
from django.contrib.auth import get_user_model

from tenants.models import Business, Membership

LEGACY = ["/inventory/scan-sold/", "/inventory/scan-sell/", "/inventory/sell/quick/"]


def _manager(kind):
    user = get_user_model().objects.create_user(username=f"legacy-{kind}", email=f"legacy-{kind}@example.com",
                                                password="Legacy-Sell-2026!")
    business = Business.objects.create(name=f"Legacy {kind}", business_kind=kind, created_by=user)
    Membership.objects.create(user=user, business=business, role="MANAGER", status="ACTIVE")
    return user


@pytest.mark.django_db
@pytest.mark.parametrize("kind,target", [
    ("phones", "/inventory/phones/sell/"),
    ("mixed_retail", "/mixed-retail/sell/"),
    ("liquor", "/liquor/sell/"),
])
def test_legacy_sell_pages_redirect_to_current_till(client, kind, target):
    client.force_login(_manager(kind))
    for path in LEGACY:
        r = client.get(path)
        assert r.status_code == 302, path
        assert r["Location"].split("?")[0] == target, (path, r["Location"])


@pytest.mark.django_db
def test_legacy_sell_redirect_never_loops(client):
    client.force_login(_manager("farm"))
    r = client.get("/inventory/scan-sold/", follow=True)
    assert r.status_code == 200
    assert len(r.redirect_chain) < 4
    assert not any("/inventory/scan-sold" in url for url, _ in r.redirect_chain)


@pytest.mark.django_db
def test_sell_landing_category_chooser_stays(client):
    """sell-landing is the phone / laptop / desktop chooser, not a legacy form: it still renders."""
    client.force_login(_manager("phones"))
    r = client.get("/inventory/sell-landing/")
    assert r.status_code == 200
    html = r.content.decode()
    from django.urls import reverse
    for name in ("inventory:laptop_sale_wizard", "inventory:desktop_sale_wizard"):
        assert reverse(name) in html, name
    assert "Laptops" in html and "Desktops" in html


@pytest.mark.django_db
def test_hardware_keeps_its_scan_sold_till(client):
    """Hardware's sidebar Sell is scan-sold: it must still open there, not bounce to the dashboard."""
    client.force_login(_manager("hardware"))
    r = client.get("/inventory/scan-sold/")
    assert r.status_code == 200
    # ...while the other retired pages still send hardware to that till.
    r = client.get("/inventory/sell/quick/")
    assert r.status_code == 302 and r["Location"].split("?")[0] == "/inventory/scan-sold/"
