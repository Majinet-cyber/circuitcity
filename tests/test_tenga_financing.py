"""Tenga financing links on the public site and Marketplace (staticpages/tenga.py).

Emajinet only links to Tenga: no orders, enquiries, leads or payment records are
created, nothing about the visitor or listing is added to the URL, and only
reliably identified handsets get an item-level link.
"""
import re
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.models_marketplace import ListingStatus, MarketplaceListing
from staticpages import tenga as T
from tenants.models import Business

pytestmark = pytest.mark.django_db

PHONES_URL = "https://tenga.emajinet.africa/#phones"
SOLAR_URL = "https://tenga.emajinet.africa/#solar"
GENERAL_URL = "https://tenga.emajinet.africa/"
BANNED = ("instant approval", "guaranteed", "zero deposit", "0% deposit", "no deposit", "approved in")


def _imei(prefix14: str) -> str:
    total = 0
    for i, ch in enumerate(prefix14):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return prefix14 + str((10 - total % 10) % 10)


def _biz(slug, kind="phones"):
    return Business.objects.create(name=f"Shop {slug}", slug=slug, business_kind=kind, status="ACTIVE")


def _item(biz, code):
    from inventory.models import InventoryItem, Product
    from tenants.models import Location

    loc = Location.objects.filter(business=biz).first() or Location.objects.create(business=biz, name="Main")
    product, _ = Product.objects.get_or_create(brand="TECNO", model=f"Spark {code[-4:]}")
    return InventoryItem.objects.create(business=biz, product=product, current_location=loc, imei=code,
                                       order_price=0, selling_price=0, status="IN_STOCK")


def _listing(biz, title, **kw):
    kw.setdefault("status", ListingStatus.LIVE)
    kw.setdefault("price", Decimal("250000"))
    return MarketplaceListing.objects.create(business=biz, title=title, **kw)


def _tenga_links(html):
    return re.findall(r'<a[^>]*href="(https://tenga\.emajinet\.africa[^"]*)"[^>]*>', html)


def _no_side_effects():
    from inventory.models_marketplace import MarketplaceEnquiry, MarketplaceLead

    assert not MarketplaceEnquiry.objects.exists()
    assert not MarketplaceLead.objects.exists()


# ── homepage, navigation, footer ────────────────────────────────────────────

def test_homepage_phone_financing_row_sits_inside_marketplace(client):
    """Landing brief (Dec 2026): one compact Majinet Phone Financing row inside
    the Marketplace section, beneath the shopping actions; the solar link stays
    in the renewable energy band."""
    html = client.get(reverse("staticpages:home")).content.decode()
    assert html.count('id="financing"') == 1
    mp = html[html.index('id="marketplace"'):html.index('id="renewable-energy"')]
    assert 'id="financing"' in mp
    assert mp.index("Browse Marketplace") < mp.index('id="financing"')
    row = mp[mp.index('id="financing"'):]
    row = row[:row.index("</a>") + 4]
    assert "<b>Majinet Phone Financing</b>" in row
    assert "<span>Choose a smartphone and pay over time with mobile money.</span>" in row
    assert f'href="{PHONES_URL}"' in row and "View phone plans on Tenga <span aria-hidden=\"true\">&rarr;</span>" in row
    assert PHONES_URL == "https://tenga.emajinet.africa/#phones"
    assert html.count(f'href="{PHONES_URL}"') == 1  # the phone destination appears once
    assert SOLAR_URL not in mp
    energy = html[html.index('id="renewable-energy"'):]
    energy = energy[:energy.index("</section>")]
    assert 'data-testid="tenga-home-energy-solar"' in energy and SOLAR_URL in energy
    assert "coming soon" not in energy.lower()  # solar PayGo is available (owner, 2026-12-12)
    hero = html[html.index('id="hero"'):html.index('id="marketplace"')]
    assert "tenga.emajinet.africa" not in hero  # no third hero button or banner
    low = html.lower()
    assert not any(b in low for b in BANNED)
    assert "Know your real profit every day" in html
    assert reverse("accounts:signup_manager") in html


def test_homepage_nav_and_footer(client):
    html = client.get(reverse("staticpages:home")).content.decode()
    nav = html[html.index('class="nav-links"'):html.index('class="nav-actions"')]
    mobile = html[html.index('id="mobileMenu"'):html.index("</nav>")]
    assert nav.count('href="#financing"') == 1 and mobile.count('href="#financing"') == 1
    footer = html[html.index('<footer class="footer"'):]
    assert footer.count(f'href="{GENERAL_URL}"') == 1 and "Financing with Tenga" in footer
    assert "#financing { scroll-margin-top" in html


def test_other_public_pages_link_to_homepage_section_and_tenga(client):
    html = client.get(reverse("staticpages:energy")).content.decode()
    nav = html[html.index('id="sn-nav"'):html.index("</header>")]
    assert nav.count(reverse("staticpages:home") + "#financing") == 1
    footer = html[html.index('class="sf"'):]
    assert footer.count(f'href="{GENERAL_URL}"') == 1


def test_energy_page_has_one_quiet_solar_line(client):
    html = client.get(reverse("staticpages:energy")).content.decode()
    assert html.count('data-testid="tenga-energy-solar"') == 1
    line = html[html.index('data-testid="tenga-energy-solar"'):]
    line = line[:line.index("</p>")]
    assert "Tenga solar PayGo" in line and SOLAR_URL in line and "coming soon" not in line.lower()
    assert PHONES_URL not in html


def test_links_are_plain_same_tab_and_carry_nothing(client):
    for url in (reverse("staticpages:home"), reverse("staticpages:energy"), "/marketplace/"):
        html = client.get(url).content.decode()
        for tag in re.findall(r'<a[^>]*href="https://tenga\.emajinet\.africa[^"]*"[^>]*>', html):
            assert 'target="_blank"' not in tag
            assert 'referrerpolicy="strict-origin"' in tag
            href = re.search(r'href="([^"]+)"', tag).group(1)
            assert "?" not in href and href in (GENERAL_URL, PHONES_URL, SOLAR_URL)


# ── Marketplace home and categories ─────────────────────────────────────────

def test_marketplace_home_shows_one_general_row(client):
    b = _biz("tg-home")
    _listing(b, "Plain item")
    html = client.get("/marketplace/").content.decode()
    assert html.count('data-testid="tenga-marketplace-financing"') == 1
    assert 'data-tenga-variant="general"' in html
    row = html[html.index('data-testid="tenga-marketplace-financing"'):]
    row = row[:row.index("</aside>")]
    assert PHONES_URL in row and SOLAR_URL in row and "Coming soon" not in row
    assert "Smartphone and solar financing" in row
    # outside the results and before them
    assert html.index("tenga-marketplace-financing") < html.index('class="mp-grid"')
    assert '<span class="mp-count">1</span>' in html  # the row is not counted as a result


@pytest.mark.parametrize("query,variant,present,absent", [
    ("vertical=phones", "phones", PHONES_URL, SOLAR_URL),
    ("vertical=energy", "solar", SOLAR_URL, PHONES_URL),
])
def test_marketplace_category_rows(client, query, variant, present, absent):
    html = client.get(f"/marketplace/?{query}").content.decode()
    assert html.count('data-testid="tenga-marketplace-financing"') == 1
    assert f'data-tenga-variant="{variant}"' in html
    links = _tenga_links(html)
    assert present in links and absent not in links


def test_phones_category_copy(client):
    html = client.get("/marketplace/?vertical=phones").content.decode()
    assert "Looking for a smartphone?" in html and "Explore phone plans" in html
    html = client.get("/marketplace/?vertical=energy").content.decode()
    assert "Solar home financing with Tenga" in html and "coming soon" not in html.lower()


@pytest.mark.parametrize("query", ["vertical=clothing", "vertical=electronics", "q=samsung", "min_price=1000",
                                   "location=Lilongwe", "vertical=liquor"])
def test_marketplace_unrelated_or_unclear_results_have_no_row(client, query):
    html = client.get(f"/marketplace/?{query}").content.decode()
    assert "tenga-marketplace-financing" not in html


# ── Listing detail classification ───────────────────────────────────────────

def _detail(client, listing):
    return client.get(reverse("marketplace:listing", args=[listing.business.slug, listing.listing_slug])).content.decode()


def test_handset_with_valid_imei_gets_secondary_link(client):
    b = _biz("tg-phone")
    phone = _listing(b, "Tecno Spark 20", vertical="phones", inventory_item=_item(b, _imei("35670000000001")))
    html = _detail(client, phone)
    assert html.count('data-testid="tenga-listing-financing"') == 1
    assert "Explore Tenga phone plans" in html
    assert "Models and prices on Tenga may differ from this listing" in html
    assert "Finance this phone" not in html
    # seller's own price and checkout stay first and unchanged
    assert html.index("Buy Now / Checkout") < html.index("tenga-listing-financing")
    _no_side_effects()


@pytest.mark.parametrize("case", ["no_stock_unit", "barcode_accessory", "laptop_with_imei", "bad_check_digit",
                                  "other_business_unit"])
def test_non_handsets_get_no_item_link(client, case):
    b = _biz(f"tg-{case.replace('_', '-')}", kind="phones")
    if case == "no_stock_unit":
        lst = _listing(b, "Smartphone Samsung A15 brand new", vertical="phones")
    elif case == "barcode_accessory":
        lst = _listing(b, "Phone charger", vertical="phones", inventory_item=_item(b, "6001234567890"))
    elif case == "laptop_with_imei":
        lst = _listing(b, "Laptop", vertical="electronics", inventory_item=_item(b, _imei("35670000000002")))
    elif case == "bad_check_digit":
        good = _imei("35670000000003")
        bad = good[:-1] + str((int(good[-1]) + 1) % 10)
        lst = _listing(b, "Phone", vertical="phones", inventory_item=_item(b, bad))
    else:
        other = _biz("tg-other-owner")
        lst = _listing(b, "Phone", vertical="phones", inventory_item=_item(other, _imei("35670000000004")))
    assert T.listing_kind(lst) is None
    if case != "other_business_unit":  # that listing is (correctly) not public at all
        assert "tenga-listing-financing" not in _detail(client, lst)


def test_solar_listing_gets_no_item_link_without_structured_data(client):
    b = _biz("tg-solar", kind="energy")
    lst = _listing(b, "Solar home system 200W", vertical="energy", vertical_metadata={"category": "Solar kit"})
    assert T.listing_kind(lst) is None
    assert "tenga-listing-financing" not in _detail(client, lst)


def test_checkout_and_return_pages_have_no_financing(client):
    b = _biz("tg-checkout")
    phone = _listing(b, "Tecno", vertical="phones", inventory_item=_item(b, _imei("35670000000005")))
    r = client.get(reverse("marketplace:checkout", args=[b.slug, phone.listing_slug]))
    assert "tenga.emajinet.africa" not in r.content.decode()
    r = client.get(reverse("marketplace:checkout_return", args=["nope-123"]))
    assert "tenga.emajinet.africa" not in r.content.decode()


def test_storefront_cards_stay_plain_links(client):
    b = _biz("tg-store")
    _listing(b, "Tecno", vertical="phones", inventory_item=_item(b, _imei("35670000000006")))
    html = client.get(reverse("marketplace:business", args=[b.slug])).content.decode()
    # No financing inside or beside listing cards; only the shared footer link remains.
    assert "tenga-listing-financing" not in html and 'data-tenga="phones"' not in html
    assert html.count("tenga.emajinet.africa") == 1 and 'data-tenga="general"' in html


# ── one availability setting ────────────────────────────────────────────────

def test_one_setting_switches_every_placement_to_coming_soon(client, settings):
    settings.TENGA_SOLAR_STATUS = "coming_soon"
    expected = {
        reverse("staticpages:home"): "Tenga solar financing is coming soon",  # energy band line
        reverse("staticpages:energy"): "Tenga solar financing is coming soon",
        "/marketplace/": "Coming soon",
        "/marketplace/?vertical=energy": "Solar home financing is coming soon",
    }
    for url, text in expected.items():
        assert text in client.get(url).content.decode(), url


def test_unknown_status_value_means_available(settings):
    settings.TENGA_SOLAR_STATUS = "soon-ish"
    assert T.solar_status() == T.AVAILABLE


@pytest.mark.parametrize("bad", ["http://tenga.emajinet.africa", "javascript:alert(1)", "https://x.test/?next=evil", ""])
def test_base_url_must_be_plain_https(settings, bad):
    settings.TENGA_BASE_URL = bad
    assert T.base_url() == T.DEFAULT_BASE


def test_variant_rule():
    assert T.marketplace_variant() == T.GENERAL
    assert T.marketplace_variant(has_filters=True) is None
    assert T.marketplace_variant(vertical="phones", has_filters=True) == T.PHONES
    assert T.marketplace_variant(vertical="energy") == T.SOLAR
    assert T.marketplace_variant(vertical="clothing") is None
