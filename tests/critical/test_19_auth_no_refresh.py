"""
Authentication transitions must never require a manual refresh.

Root cause fixed (2026-12): the CSRF cookie was HttpOnly, so the front-end
used the token frozen in the page (and a self-made 7-day "csrftoken" cookie).
Django rotates the CSRF token on login, so after login/logout every
JavaScript POST from an already-open page failed with 403 until reload.
"""
import pytest
from django.conf import settings
from django.test import Client

from inventory.business_kinds import BusinessKind
from tests.critical.conftest import bootstrap_business_with_user

pytestmark = pytest.mark.critical


@pytest.fixture
def manager(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    return user, business, location


def test_csrf_cookie_is_readable_by_frontend():
    assert settings.CSRF_COOKIE_HTTPONLY is False


def test_login_then_post_with_rotated_cookie_token_succeeds(manager):
    user, business, _ = manager
    c = Client(enforce_csrf_checks=True)
    page = c.get("/accounts/login/")
    token_before = c.cookies[settings.CSRF_COOKIE_NAME].value
    resp = c.post(
        "/accounts/login/",
        {"identifier": user.username, "password": "testpass123", "csrfmiddlewaretoken": page.context["csrf_token"]},
    )
    assert resp.status_code in (302, 303), resp.status_code
    token_after = c.cookies[settings.CSRF_COOKIE_NAME].value
    assert token_after != token_before  # Django rotated it on login

    # The front-end reads the cookie at request time, so a POST made with the
    # CURRENT cookie value is accepted without reloading the page.
    r = c.post("/liquor/pos/", {"lines": "[]"}, HTTP_X_CSRFTOKEN=token_after, HTTP_ACCEPT="application/json")
    assert r.status_code != 403


def test_login_redirects_to_dashboard_and_root_opens_dashboard(manager):
    user, business, _ = manager
    c = Client()
    resp = c.post("/accounts/login/", {"identifier": user.username, "password": "testpass123"}, follow=True)
    assert resp.status_code == 200
    final = resp.redirect_chain[-1][0] if resp.redirect_chain else ""
    assert "dashboard" in final, resp.redirect_chain
    root = c.get("/", follow=True)
    assert "dashboard" in (root.redirect_chain[-1][0] if root.redirect_chain else ""), root.redirect_chain


def test_logout_ends_session_and_protects_pages(manager):
    user, business, _ = manager
    c = Client()
    assert c.login(username=user.username, password="testpass123")
    c.post("/accounts/logout/")
    r = c.get("/verticals/liquor/dashboard/")
    assert r.status_code in (301, 302) and "/accounts/login" in r["Location"]


def test_authenticated_pages_are_not_cacheable(manager):
    user, business, location = manager
    from tests.critical.conftest import setup_authenticated_client

    c = setup_authenticated_client(user, business, location)
    r = c.get("/verticals/liquor/dashboard/")
    cc = r.get("Cache-Control", "")
    assert "no-store" in cc, cc
