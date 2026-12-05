"""Regression: the clock-in page and "My time logs" crashed with a 500 for everyone.

The views called the require_business *decorator* with the request, got a function
back and returned it; the CSRF cookie step then failed with
"'function' object has no attribute 'set_cookie'".
"""
import pytest
from django.contrib.auth import get_user_model

from inventory.models import Location
from tenants.models import Business, Membership

pytestmark = [pytest.mark.critical, pytest.mark.django_db]

PAGES = ["/inventory/time/check-in/", "/inventory/time/my/"]


def _member(role):
    owner = get_user_model().objects.create_user(username=f"owner_{role}", password="x-pass-123")
    biz = Business.objects.create(name=f"Bar {role}", slug=f"bar-{role.lower()}", business_kind="liquor",
                                  status="ACTIVE", created_by=owner)
    loc = Location.objects.create(business=biz, name="Main")
    user = owner
    if role == "AGENT":
        user = get_user_model().objects.create_user(username="agent_time", password="x-pass-123")
    Membership.objects.update_or_create(user=user, business=biz,
                                        defaults={"role": role, "status": "ACTIVE", "location": loc})
    return user, biz


@pytest.mark.parametrize("role", ["MANAGER", "AGENT"])
@pytest.mark.parametrize("path", PAGES)
def test_time_pages_open(client, role, path):
    user, biz = _member(role)
    client.force_login(user)
    session = client.session
    session["active_business_id"] = biz.pk
    session.save()
    response = client.get(path)
    assert response.status_code == 200, path
    assert b"callable returned by view" not in response.content
