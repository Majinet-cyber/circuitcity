"""Every business lands on ONE dashboard: login, the business switch / logo
(/dashboard/) and the sidebar "Dashboard" link all open the same page."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.utils_verticals import get_vertical_sidebar_items
from tenants.models import Business, Membership

pytestmark = pytest.mark.critical
PASSWORD = "Land-Check-2026!"


def _sidebar_dashboard(kind):
    for item in get_vertical_sidebar_items(kind):
        if item.get("key") == "dashboard":
            url = item["url"]
            return url if url.startswith("/") else reverse(url)
    return None


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [k.value for k in BusinessKind])
def test_login_switch_and_sidebar_open_the_same_dashboard(client, kind):
    user = get_user_model().objects.create_user(username=f"land-{kind}", email=f"land-{kind}@example.com",
                                                password=PASSWORD)
    biz = Business.objects.create(name=f"Land {kind}", business_kind=kind, created_by=user)
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")

    after_login = client.post(reverse("accounts:login"), {"identifier": user.email, "password": PASSWORD},
                              follow=True)
    assert after_login.status_code == 200
    landing = after_login.request["PATH_INFO"]
    assert "dashboard" in landing or landing.rstrip("/").endswith(("/phones", "/car-dealer")), landing

    via_dashboard = client.get("/dashboard/", follow=True)
    assert via_dashboard.status_code == 200
    assert via_dashboard.request["PATH_INFO"] == landing, (landing, via_dashboard.redirect_chain)

    # The sidebar a business sees is chosen by its engine (tenants/services/engine.py):
    # a new hardware business runs on the shared store.
    from tenants.services.engine import engine_kind

    sidebar = _sidebar_dashboard(engine_kind(biz) or kind)
    if sidebar:
        assert sidebar == landing, (kind, sidebar, landing)
