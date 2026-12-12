"""api/mark-sold/ changes stock with session auth, so it must enforce CSRF."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from tenants.models import Business, Membership

URL = "/inventory/api/mark-sold/"


@pytest.fixture
def manager(db):
    biz = Business.objects.create(name="CSRF Hardware", business_kind="hardware", status="ACTIVE")
    user = get_user_model().objects.create_user("csrf_mgr", "csrf_mgr@example.com", "pw-12345!")
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    return user


def test_cross_site_post_without_token_is_refused(manager):
    c = Client(enforce_csrf_checks=True)
    c.force_login(manager)
    r = c.post(URL, data='{"imei": "123456789012345"}', content_type="application/json")
    assert r.status_code == 403


def test_post_with_token_reaches_the_view(manager):
    c = Client(enforce_csrf_checks=True)
    c.force_login(manager)
    from django.middleware.csrf import _get_new_csrf_string

    token = _get_new_csrf_string()
    from django.conf import settings

    c.cookies[settings.CSRF_COOKIE_NAME] = token
    r = c.post(URL, data='{"imei": "123456789012345"}', content_type="application/json",
               HTTP_X_CSRFTOKEN=token)
    # Item doesn't exist: the view answers with its own error, not a CSRF 403.
    assert r.status_code != 403


def test_hardware_quick_sell_page_sends_a_csrf_token(manager):
    # The legacy quick-sell page now serves hardware businesses that already have
    # legacy products (new ones use the shared store, tenants/services/engine.py).
    from inventory.models import MerchProduct

    MerchProduct.objects.create(business=Business.objects.get(name="CSRF Hardware"), name="Legacy drill",
                                kind="hardware", is_active=True)
    c = Client()
    c.force_login(manager)
    r = c.get("/inventory/sell/quick/", follow=True)
    assert r.status_code == 200
    body = r.content.decode()
    assert "/inventory/api/mark-sold/" in body  # hardware still gets this page
    assert '"X-CSRFToken": ""' not in body
    assert "X-CSRFToken" in body
