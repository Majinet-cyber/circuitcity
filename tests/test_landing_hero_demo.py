"""Landing brief (Dec 2026): hero copy, the one-sale laptop demonstration,
Majinet Phone Financing and the signup path.

The laptop shows demo data only. These tests pin what a visitor sees and what
the page must never do (write records, poll live data into the example,
rotate to Energy on a timer, call itself net profit).
"""
import re

import pytest
from django.test import override_settings
from django.urls import reverse

pytestmark = pytest.mark.django_db


def _home(client):
    response = client.get(reverse("staticpages:home"))
    assert response.status_code == 200
    return response.content.decode()


def _hero(html):
    a = html.index('<section class="hero" id="hero">')
    return html[a:html.index("CREDIBILITY STRIP", a)]


def _demo_script(html):
    a = html.index("Hero product demonstration: one example sale")
    return html[a:html.index("}());", a)]


def test_hero_copy_and_actions(client):
    html = _home(client)
    hero = _hero(html)
    assert html.count("<h1") == 1
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S).group(1)
    assert "Stop losing money blindly." in h1 and "Know your real profit every day." in h1
    assert "Record sales, track stock and see what you earn after costs, all in one place." in hero
    start = re.search(r'<a href="([^"]+)"[^>]*data-testid="hero-start-trial">Start free trial</a>', hero)
    assert start and start.group(1) == reverse("accounts:signup_manager")
    assert '<a href="#how-it-works" class="btn btn-secondary btn-lg">See how it works</a>' in hero
    assert 'id="how-it-works"' in html
    assert hero.count("tenga.emajinet.africa") == 0  # no third hero action


def test_trial_line_matches_what_signup_grants(client):
    from django.conf import settings

    hero = _hero(_home(client))
    assert f"{settings.BILLING_TRIAL_DAYS}-day free trial &middot; No credit card required" in hero
    with override_settings(BILLING_TRIAL_DAYS=14):
        assert "14-day free trial" in _hero(_home(client))


def test_signup_page_behind_the_primary_action_loads(client):
    assert client.get(reverse("accounts:signup_manager")).status_code == 200


def test_demo_storyboard_is_server_rendered_with_the_final_result(client):
    hero = _hero(_home(client))
    # Without JavaScript (or with reduced motion) the final state is shown.
    assert 'id="heroDemo" data-step="3"' in hero
    assert "prefers-reduced-motion: reduce" in hero
    assert "Emajinet Ops" in hero and ">Example sale<" in hero
    shop = hero[hero.index('id="dashPanel0"'):hero.index('id="dashPanel1"')]
    for text in ("Football jersey", "8</span>", "MWK 18,000", "MWK 30,000", "Sale recorded",
                 "7 left in stock", "MWK 12,000", "gross profit", "40% margin"):
        assert text in shop, text
    assert "before business expenses" in hero
    low = hero.lower()
    assert "net profit" not in low and "daily profit" not in low


def test_demo_uses_the_asset_registry_jersey(client):
    from assetlib import registry

    hero = _hero(_home(client))
    assert registry.url("jersey") in hero


def test_demo_controls_are_real_buttons_outside_any_image_role(client):
    hero = _hero(_home(client))
    assert 'role="img"' not in hero[:hero.index('id="heroDemoControls"')].replace(
        'class="demo-chart" role="img"', "")
    controls = hero[hero.index('id="heroDemoControls"'):]
    controls = controls[:controls.index("</div>\n      </div>")]
    assert " hidden>" in controls.split("\n")[0]  # no dead buttons without JavaScript
    assert controls.count('<button type="button"') == 3
    assert 'aria-pressed="true" aria-controls="dashPanel0"' in controls
    assert "Replay sale" in controls


def test_demo_script_never_touches_the_network_or_rotates(client):
    js = _demo_script(_home(client))
    for forbidden in ("fetch(", "XMLHttpRequest", "sendBeacon", "gtag(", "dataLayer", "setInterval"):
        assert forbidden not in js, forbidden
    assert "IntersectionObserver" in js and "visibilitychange" in js


def test_old_laptop_decoration_is_gone(client):
    hero = _hero(_home(client))
    for marker in ("laptop-frame", "dash-dot", "Command Center", "Samsung A05", "liveMetricsContainer"):
        assert marker not in hero, marker


def test_energy_preview_is_labelled_sample(client):
    html = _home(client)
    energy = html[html.index('id="dashPanel1"'):html.index('id="heroDemoControls"')]
    assert 'aria-hidden="true"' in energy.split(">")[0]
    assert "Generation Forecast" in energy and "12.4 kWh" in energy
    assert "Sample figures" in _demo_script(html)
    assert 'id="energy-demo-simulation"' in html  # the full simulation further down stays


def test_majinet_phone_financing_exact_copy_and_link(client):
    html = _home(client)
    row = html[html.index('data-testid="home-phone-financing"'):]
    row = row[:row.index("</a>") + 4]
    assert "<b>Majinet Phone Financing</b>" in row
    assert "Choose a smartphone and pay over time with mobile money." in row
    link = re.search(r'<a class="mp-finance-link" href="([^"]+)"([^>]*)>(.*?)</a>', row, re.S)
    assert link.group(1) == "https://tenga.emajinet.africa/#phones"
    assert 'target="_blank"' not in link.group(2) and "onclick" not in link.group(2)
    assert link.group(3).startswith("View phone plans on Tenga")


def test_split_screen_widths_use_the_menu_button(client):
    html = _home(client)
    assert "@media (max-width: 1023px)" in html
    block = html[html.index("@media (max-width: 1023px)"):]
    block = block[:block.index("}\n    }") + 1]
    assert ".nav-links" in block and ".mobile-menu-toggle { display: flex; }" in block
