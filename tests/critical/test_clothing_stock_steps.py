"""Clothing stock-in as three picture steps (owner, 2026-12-18)."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_verticals import ClothingProductLog, ClothingVariant
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


@pytest.fixture
def steps_on(settings):
    settings.EMAJINET_CLOTHING_STOCK_STEPS = True


def _client():
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


URL = "verticals:clothing_quick_add_step1"


def test_off_by_default_the_classic_page_stays():
    c, _ = _client()
    html = c.get(reverse(URL)).content.decode()
    assert 'data-testid="clothing-stock-steps"' not in html


def test_steps_page_shows_real_pictures_for_items_and_jeans_styles(steps_on):
    c, _ = _client()
    r = c.get(reverse(URL))
    html = r.content.decode()
    assert 'data-testid="clothing-stock-steps"' in html
    assert "/static/img/assets/clothing/jeans.svg" in html
    assert "jeans-skinny.svg" in html and "jeans-bootcut.svg" in html  # style pictures for step 2
    items = r.context["items"]
    assert "Ripped" in [s["name"] for s in items["jeans"]["styles"]]
    assert items["jeans"]["sizes"][:2] == ["28", "30"]


def test_one_style_in_several_sizes_becomes_one_product_with_sizes(steps_on):
    c, b = _client()
    r = c.post(reverse(URL), {"category": "jeans", "style": "Skinny Jeans", "brand": "Levi's", "color": "Blue",
                              "qty__30": "3", "qty__32": "5", "qty__34": "", "selling_price": "18,000",
                              "cost_price": "9000"})
    assert r.status_code == 302
    p = MerchProduct.objects.get(business=b, kind=BusinessKind.CLOTHING)
    assert p.name == "Levi's Skinny Jeans" and p.has_sizes and p.selling_price == Decimal("18000")
    assert p.cost_price == Decimal("9000") and p.category == "jeans"
    sizes = dict(ClothingVariant.objects.filter(product=p).values_list("size", "quantity_in_stock"))
    assert sizes == {"30": 3, "32": 5}
    assert ClothingProductLog.objects.filter(product=p, action="stock_in").count() == 2  # every movement logged

    # Restocking the same style adds to the sizes and re-averages cost.
    c.post(reverse(URL), {"category": "jeans", "style": "Skinny Jeans", "brand": "Levi's", "color": "Blue",
                          "qty__32": "5", "selling_price": "18000", "cost_price": "11000"})
    p.refresh_from_db()
    assert ClothingVariant.objects.get(product=p, size="32").quantity_in_stock == 10
    assert p.cost_price == Decimal("9769.23")  # (8 x 9,000 + 5 x 11,000) / 13


def test_blank_cost_stays_unknown_not_zero(steps_on):
    c, b = _client()
    c.post(reverse(URL), {"category": "handbag", "style": "Clutch", "qty__": "4", "selling_price": "12000"})
    p = MerchProduct.objects.get(business=b)
    assert p.cost_price is None and p.quantity_in_stock == 4 and not p.has_sizes


@pytest.mark.parametrize("bad", [
    {"selling_price": ""}, {"selling_price": "0"}, {"selling_price": "abc"}, {"cost_price": "-5"},
    {"qty__30": "0"}, {"qty__30": "1.5"}, {"category": "rocket"},
])
def test_bad_input_saves_nothing(steps_on, bad):
    c, b = _client()
    data = {"category": "jeans", "style": "Slim Fit", "qty__30": "2", "selling_price": "15000"}
    data.update(bad)
    r = c.post(reverse(URL), data)
    assert r.status_code == 200
    assert not MerchProduct.objects.filter(business=b).exists()


def test_existing_product_without_sizes_is_not_converted(steps_on):
    c, b = _client()
    old = MerchProduct.objects.create(business=b, kind=BusinessKind.CLOTHING, name="Slim Fit", category="jeans",
                                      quantity_in_stock=7, selling_price=Decimal("10000"), cost_price=Decimal("5000"))
    c.post(reverse(URL), {"category": "jeans", "style": "Slim Fit", "qty__30": "2", "selling_price": "15000"})
    old.refresh_from_db()
    assert old.quantity_in_stock == 7 and old.selling_price == Decimal("10000") and not old.has_sizes
    assert not ClothingVariant.objects.filter(product=old).exists()


def test_other_type_uses_the_typed_name(steps_on):
    c, b = _client()
    c.post(reverse(URL), {"category": "jeans", "style": "__other", "style_custom": "Mom Jeans", "qty__28": "1",
                          "selling_price": "20000"})
    assert MerchProduct.objects.filter(business=b, name="Mom Jeans").exists()


def test_success_page_is_reachable_not_taken_for_a_category(steps_on):
    from django.urls import resolve

    assert resolve(reverse("verticals:clothing_quick_add_success")).url_name == "clothing_quick_add_success"
    c, b = _client()
    r = c.post(reverse(URL), {"category": "jeans", "style": "Slim Fit", "qty__30": "2", "selling_price": "15000"},
               follow=True)
    assert r.resolver_match.url_name == "clothing_quick_add_success"


def test_add_product_in_the_phone_menu_opens_the_steps_when_on(settings):
    c, _ = _client()
    settings.EMAJINET_CLOTHING_STOCK_STEPS = False
    assert "/verticals/clothing/add/" not in c.get(reverse("verticals:clothing_dashboard")).content.decode().split("cc-bottom-nav", 1)[-1][:4000]
    settings.EMAJINET_CLOTHING_STOCK_STEPS = True
    assert 'href="/verticals/clothing/add/"' in c.get(reverse("verticals:clothing_dashboard")).content.decode()


def test_sidebar_scan_in_uses_guided_stock_in_when_enabled(steps_on):
    c, _ = _client()
    response = c.get(reverse("verticals:clothing_scan_in"))
    assert response.status_code == 302
    assert response.url == reverse(URL)
    assert b'data-testid="clothing-stock-steps"' in c.get(response.url).content


def test_sidebar_scan_in_keeps_classic_mode_available(settings):
    c, _ = _client()
    settings.EMAJINET_CLOTHING_STOCK_STEPS = False
    assert c.get(reverse("verticals:clothing_scan_in")).status_code == 200
    settings.EMAJINET_CLOTHING_STOCK_STEPS = True
    guided = c.get(reverse(URL))
    assert b"?classic=1" in guided.content
    assert c.get(reverse("verticals:clothing_scan_in"), {"classic": "1"}).status_code == 200


def test_premium_till_keeps_exact_variants_and_barcode_scanner(steps_on):
    c, b = _client()
    c.post(reverse(URL), {"category": "jeans", "style": "Slim Fit", "qty__30": "2",
                         "qty__32": "3", "selling_price": "15000", "cost_price": "9000"})
    p = MerchProduct.objects.get(business=b)
    response = c.get(reverse("verticals:clothing_sell"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'data-testid="clothing-premium-till"' in html
    assert 'data-testid="camera-scan"' in html and "js/em-scan.js" in html
    assert 'id="categories"' in html and 'data-testid="record-sale"' in html
    assert "img/partners/airtel-logo.svg" in html and "img/partners/tnm-logo.svg" in html
    assert "img/assets/payments/cash.svg" in html
    assert "img/assets/payments/bank.svg" in html and "img/assets/payments/credit.svg" in html
    catalogue = response.context["catalogue"]
    assert {row["variant_id"] for row in catalogue} == set(p.clothing_variants.values_list("pk", flat=True))
    assert all(row["category"] == "jeans" and row["category_label"] == "Jeans" for row in catalogue)
    assert sorted(row["available"] for row in catalogue) == [2, 3]


def test_guided_jersey_picker_lists_team_specific_svgs(steps_on):
    from assetlib.jerseys import TEAMS
    c, b = _client()
    response = c.get(reverse(URL), {"item": "jersey"})
    assert response.status_code == 200
    html = response.content.decode()
    assert 'id="csTeamSearch"' in html and 'id="csTeamGroup"' in html
    styles = {row["name"]: row for row in response.context["items"]["jersey"]["styles"]}
    assert all(team.name in styles and styles[team.name]["art"].endswith("/" + team.slug + ".svg")
               for team in TEAMS)
    assert styles["Chelsea"]["art"] != styles["Arsenal"]["art"]
    assert styles["Chelsea"]["group"] == "Premier League"
    assert len([team for team in TEAMS if team.group == "premier_league"]) == 20
    assert len([team for team in TEAMS if team.group == "nba"]) == 30
    assert len([team for team in TEAMS if team.group == "nfl"]) == 32
    assert styles["Los Angeles Lakers"]["group"] == "NBA"
    assert styles["Kansas City Chiefs"]["group"] == "NFL"
    assert "Football Jersey" in styles
    result = c.post(reverse(URL), {"category": "jersey", "style": "Chelsea", "color": "Blue",
                                  "qty__M": "2", "selling_price": "25000", "cost_price": "12000"})
    assert result.status_code == 302
    p = MerchProduct.objects.get(business=b, category="jersey", name="Chelsea")
    assert p.clothing_variants.get(size="M", color="Blue").quantity_in_stock == 2
    till = c.get(reverse("verticals:clothing_sell"))
    assert till.context["catalogue"][0]["image"].endswith("/chelsea.svg")


# Individually labelled jerseys cannot share a barcode across pieces or sizes.
def _jersey_delivery(client, rows, **extra):
    import json
    return client.post(reverse(URL), {
        "category": "jersey", "style": "Chelsea", "selling_price": "25000",
        "cost_price": "12000", "rows_json": json.dumps(rows), **extra,
    })


@pytest.mark.parametrize("rows", [
    [{"color": "Blue", "size": "M", "qty": 4, "barcode": "JER001"}],
    [{"color": "Blue", "size": "M", "qty": 4, "barcodes": ["JER001"]}],
    [{"color": "Blue", "size": "M", "qty": 2, "barcodes": ["JER001", "jer001"]}],
    [{"color": "Blue", "size": "M", "qty": 1, "barcode": "JER001"},
     {"color": "Red", "size": "L", "qty": 1, "barcode": "jer001"}],
])
def test_duplicate_jersey_labels_roll_back_entire_stock_in(steps_on, rows):
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_receiving import StockReceipt

    c, b = _client()
    assert _jersey_delivery(c, rows).status_code == 200
    assert not MerchProduct.objects.filter(business=b).exists()
    assert not ClothingBarcodeUnit.objects.filter(business=b).exists()
    assert not StockReceipt.objects.filter(business=b).exists()


def test_four_unique_jersey_barcodes_are_four_individual_sellable_units(steps_on):
    import json
    from inventory.models_clothing_barcode import ClothingBarcodeUnit
    from inventory.models_receiving import StockReceipt

    c, b = _client()
    codes = ["000123", "JER002", "JER003", "JER004"]
    rows = [{"color": "Blue", "size": "M", "qty": 4, "barcodes": codes}]
    assert _jersey_delivery(c, rows).status_code == 302
    p = MerchProduct.objects.get(business=b, category="jersey")
    assert p.quantity_in_stock == 0
    assert set(ClothingBarcodeUnit.objects.filter(business=b, product=p).values_list("barcode", flat=True)) == set(codes)
    receipt = StockReceipt.objects.get(business=b)
    assert int(receipt.total_units) == 4
    assert set(receipt.lines.values_list("barcode", flat=True)) == set(codes)
    assert len(c.get(reverse("verticals:clothing_sell")).context["catalogue"]) == 4
    lookup = reverse("verticals:clothing_fast_sell_lookup_unified_api")
    sell = reverse("verticals:clothing_fast_sell_sell_unified_api")
    hit = c.get(lookup, {"code": codes[0]}).json()
    assert hit["found"] and hit["kind"] == "tracked_unit"
    payload = {"kind": "tracked_unit", "tracked_unit_id": hit["item"]["tracked_unit_id"], "payment_method": "cash"}
    assert c.post(sell, json.dumps(payload), content_type="application/json").json()["ok"]
    assert not c.get(lookup, {"code": codes[0]}).json()["found"]
    assert not c.post(sell, json.dumps(payload), content_type="application/json").json()["ok"]
    assert ClothingBarcodeUnit.objects.filter(business=b, status="IN_STOCK").count() == 3
    assert _jersey_delivery(c, [{"color": "Red", "size": "L", "qty": 1, "barcode": codes[0]}]).status_code == 200
    assert ClothingBarcodeUnit.objects.filter(business=b).count() == 4
    assert StockReceipt.objects.filter(business=b).count() == 1


def test_jerseys_can_still_be_received_without_individual_labels(steps_on):
    c, b = _client()
    assert _jersey_delivery(c, [{"color": "Blue", "size": "M", "qty": 4}]).status_code == 302
    assert ClothingVariant.objects.get(product__business=b, size="M").quantity_in_stock == 4


def test_fast_sell_uses_shared_camera_and_variant_resolver(steps_on):
    import json

    c, b = _client()
    c.post(reverse(URL), {"category": "jeans", "style": "Slim Fit", "selling_price": "15000",
                          "cost_price": "9000", "rows_json": json.dumps([
                              {"color": "Blue", "size": "30", "qty": 2, "barcode": "JEANS30"}])})
    variant = ClothingVariant.objects.get(product__business=b)
    hit = c.get(reverse("verticals:clothing_fast_sell_lookup_unified_api"), {"code": "JEANS30"}).json()
    assert hit["kind"] == "variant_item" and hit["item"]["variant_id"] == variant.pk
    payload = {"kind": "variant_item", "variant_id": variant.pk, "payment_method": "cash"}
    assert c.post(reverse("verticals:clothing_fast_sell_sell_unified_api"), json.dumps(payload),
                  content_type="application/json").json()["ok"]
    variant.refresh_from_db()
    assert variant.quantity_in_stock == 1
    html = c.get(reverse("verticals:clothing_fast_sell")).content.decode()
    assert 'data-testid="fast-sell-camera-scan"' in html
    assert "js/em-scan.js" in html and "EmScan.open(" in html
