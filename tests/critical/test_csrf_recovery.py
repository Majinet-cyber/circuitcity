"""CSRF: stale auth pages recover safely (fresh GET, never a replay); financial
POSTs without a valid token are still refused; HQ sends the real cookie."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def test_stale_login_page_redirects_to_fresh_login():
    c = Client(enforce_csrf_checks=True)
    r = c.post("/accounts/login/", {"identifier": "x@example.com", "password": "nope", "csrfmiddlewaretoken": "stale"})
    assert r.status_code == 302 and r["Location"].endswith("/accounts/login/")


def test_stale_login_when_already_signed_in_continues_to_dashboard(settings):
    u = get_user_model().objects.create_user(username="csrf-u", email="csrf-u@example.com", password="Csrf-Check-2026!")
    c = Client(enforce_csrf_checks=True)
    c.force_login(u)
    r = c.post("/accounts/login/", {"csrfmiddlewaretoken": "stale"})
    assert r.status_code == 302 and r["Location"] == settings.LOGIN_REDIRECT_URL


def test_other_posts_without_token_are_still_refused():
    u = get_user_model().objects.create_user(username="csrf-v", email="csrf-v@example.com", password="Csrf-Check-2026!")
    c = Client(enforce_csrf_checks=True)
    c.force_login(u)
    r = c.post("/liquor/sell/", {"payments": "x"})
    assert r.status_code == 403


def test_hq_pages_read_the_real_csrf_cookie(settings):
    su = get_user_model().objects.create_superuser(username="csrf-su", email="csrf-su@example.com", password="Csrf-Check-2026!")
    c = Client(); c.force_login(su)
    html = c.get("/hq/subscriptions/", follow=True).content.decode()
    assert settings.CSRF_COOKIE_NAME in html and "startsWith('csrftoken=')" not in html


def test_app_fetch_shim_always_sends_current_token():
    from pathlib import Path
    base = Path("templates/base.html").read_text(encoding="utf-8")
    assert "init.headers = setHeader(init.headers || {}, 'X-CSRFToken', token);" in base
    assert "if (!hasHeader(init.headers, 'X-CSRFToken'))" not in base
