"""One design across sign-up, the landing energy demo, Developers and HQ (2026-12-12).

These pin the fixes that were visible bugs: pages that left the HQ shell, broken chart data on
Stock Trends, "None" shown to staff, an unreadable Logout, and Developers copy that promised
things the code doesn't do."""
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse

TPL = Path(settings.BASE_DIR) / "templates"


def _read(*parts):
    return (Path(settings.BASE_DIR).joinpath(*parts)).read_text(encoding="utf-8")


@pytest.fixture
def staff(django_user_model, client):
    u = django_user_model.objects.create_user(username="hq-unify", password="x-Pass-12345", is_staff=True, is_superuser=True)
    client.force_login(u)
    return u


# ── Sign-up ─────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_signup_uses_the_shared_design_and_progress(client):
    html = client.get(reverse("accounts:signup_manager")).content.decode()
    assert "css/em-auth.css" in html and 'class="em-auth"' in html
    assert 'class="ea-prog"' in html and 'aria-current="step"' in html
    assert "Step 1 of 3" in html  # kept for anyone relying on the text
    for emoji in ("✉️", "👤", "🔒", "👁️"):
        assert emoji not in html
    assert 'aria-label="Show password"' in html
    for field in ("email", "full_name", "password1", "password2"):
        assert f'name="{field}"' in html


def test_signup_stylesheet_uses_brand_orange_not_blue():
    css = _read("static", "css", "em-auth.css")
    assert "#ea580c" in css and "#3b82f6" not in css


# ── Landing energy demo ─────────────────────────────────────────────────────

def test_energy_demo_uses_one_palette():
    html = _read("staticpages", "templates", "staticpages", "home.html")
    a = html.index('<section id="energy-demo-simulation"')
    b = html.index("playBtn.style.background", a)
    sec = html[a:b]
    for old in ("#059669", "#10b981", "#d97706", "#eff6ff", "#1e40af", "#7f1d1d", "#f0fdf9"):
        assert old not in sec, old
    assert "Solar (amber)" not in sec  # legend is drawn with swatches now, outside the canvas


# ── Developers ──────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_developers_page_is_accurate(client):
    import html as _h
    html = _h.unescape(client.get(reverse("staticpages:developers")).content.decode())
    assert "https://www.emajinet.africa/iot/webhook/" in html  # bare domain 301s and would drop POSTs
    assert 'webhookUrl = "https://www.emajinet.africa/iot/webhook/"' in html
    assert "Q3 2026" not in html and "Developer Preview" not in html
    assert "custom_fields" not in html and ">gps<" not in html  # non-numeric values are skipped by the webhook
    assert "Lend with confidence" not in html
    assert "Authorization: Bearer" in html and "readings_saved" in html


# ── HQ ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["hq/stock_trends.html", "support/hq_ticket_list.html",
                                  "support/hq_ticket_detail.html", "audit/audit_log_list.html"])
def test_hq_pages_use_the_hq_shell(name):
    assert (TPL / name).read_text(encoding="utf-8").startswith('{% extends "hq/base_hq.html" %}')


def test_stock_trends_chart_data_is_json_safe():
    t = (TPL / "hq" / "stock_trends.html").read_text(encoding="utf-8")
    assert 'json_script:"st-labels"' in t and "JSON.parse('{{" not in t


@pytest.mark.django_db
def test_stock_trends_renders_inside_hq(client, staff):
    r = client.get(reverse("hq:stock_trends"))
    assert r.status_code == 200
    html = r.content.decode()
    assert 'id="hqSidebar"' in html and 'id="st-labels"' in html and 'class="cc-shell"' not in html


@pytest.mark.django_db
def test_hq_tickets_search_never_shows_none(client, staff):
    html = client.get("/support/hq/tickets/").content.decode()
    assert 'id="hqSidebar"' in html
    assert 'value="None"' not in html


def test_business_directory_has_no_none_label():
    t = (TPL / "hq" / "business_directory.html").read_text(encoding="utf-8")
    assert 'default:"None"' not in t and "No subscription" in t and "get_business_kind_display" in t


def test_hq_accent_is_orange():
    css = _read("static", "css", "hq_layout.css")
    tail = css[css.index("ONE DESIGN WITH THE MERCHANT APP"):]
    assert "--bs-primary: #ea580c" in tail and "rgba(99, 102, 241" not in tail


def test_sidebar_logout_is_readable():
    t = (TPL / "partials" / "sidebar.html").read_text(encoding="utf-8")
    i = t.index('data-testid="sidebar-logout-btn"')
    assert "color:#fca5a5" in t[t.rindex("<button", 0, i):i]
