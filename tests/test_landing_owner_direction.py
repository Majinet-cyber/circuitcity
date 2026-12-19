"""Owner direction for the public homepage (5 Dec 2026).

The homepage keeps the original Emajinet design, but the owner asked for the
testimonials, the industry verticals strip and the Business Health Score
section to be removed, and for no emoji decoration. The detailed sections
remain available on the explore pages, which share one navigation and footer.
"""
import re

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u2712\u2714-\u27BF]")


def _home(client):
    response = client.get(reverse("staticpages:home"))
    assert response.status_code == 200
    return response.content.decode()


def test_homepage_omits_sections_the_owner_removed(client):
    html = _home(client)
    for marker in ('id="testimonials"', 'id="industry-solutions"', 'id="business-health"', "Yohane Kajanga", "See all verticals",
                   'id="trusted-infrastructure"', "PayChangu", 'id="impact-stories"', "Real businesses. Real proof."):
        assert marker not in html, marker


def test_homepage_keeps_the_original_story(client):
    html = _home(client)
    assert "Stop losing money blindly" in html
    for anchor in ("product-demo", "features", "business-simulator", "marketplace", "renewable-energy",
                   "energy-demo-simulation", "pricing-snapshot", "team"):
        assert f'id="{anchor}"' in html, anchor


def test_homepage_has_no_emoji_decoration(client):
    found = sorted(set(EMOJI.findall(_home(client))))
    assert not found, found


@pytest.mark.parametrize("name", ["product", "energy", "solutions", "stories", "team", "demo"])
def test_explore_pages_share_navigation_and_footer(client, name):
    response = client.get(reverse(f"staticpages:{name}"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'class="sn"' in html and 'class="sf"' in html
    assert not EMOJI.findall(html)
    assert reverse("accounts:signup_manager") in html


def test_product_page_omits_trusted_infrastructure(client):
    html = client.get(reverse("staticpages:product")).content.decode()
    assert 'id="trusted-infrastructure"' not in html and "PayChangu" not in html


# ---- Search visibility -------------------------------------------------------

def test_homepage_search_metadata(client):
    html = _home(client)
    title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    assert "Emajinet" in title and "Malawi" in title and len(title) <= 80
    desc = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
    assert 70 <= len(desc) <= 180
    assert 'rel="canonical"' in html
    assert "img/og-emajinet.png" in html
    assert '"@type": "WebSite"' in html and '"@type": "Organization"' in html
    assert html.count("<h1") == 1


def test_share_image_is_1200_by_630():
    from pathlib import Path
    from PIL import Image
    from django.conf import settings
    path = Path(settings.BASE_DIR) / "static" / "img" / "og-emajinet.png"
    with Image.open(path) as im:
        assert im.size == (1200, 630)


def test_explore_pages_have_distinct_descriptions(client):
    descs = set()
    for name in ["product", "energy", "solutions", "stories", "team", "demo"]:
        html = client.get(reverse(f"staticpages:{name}")).content.decode()
        descs.add(re.search(r'<meta name="description" content="([^"]*)"', html).group(1))
    assert len(descs) == 6


def test_robots_lets_google_load_assets(client):
    body = client.get("/robots.txt").content.decode()
    assert "Disallow: /static/" not in body
    assert "Disallow: /admin/" in body and "Sitemap:" in body


def test_sitemap_lists_only_final_urls(client):
    body = client.get("/sitemap.xml").content.decode()
    locs = re.findall(r"<loc>https?://[^/]+(/[^<]*)</loc>", body)
    assert "/" not in locs  # "/" redirects to /landing/
    for path in ["/landing/", "/landing/product/", "/landing/energy/", "/landing/pricing/", "/marketplace/"]:
        assert path in locs, path
    for path in locs:
        assert client.get(path).status_code == 200, path
