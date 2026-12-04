"""
Liquor stock-in: a whole delivery (several products) in one step, recorded
all-or-nothing, with supplier, and "Repeat last delivery".
"""
import json
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from inventory.models import LiquorStockMovement
from inventory.views_liquor_v3 import _last_delivery
from tests.critical.test_liquor_payments_credit import _spirit, bar, bottles  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


def _client(user, business):
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    return c


def test_delivery_of_several_products_in_one_submit(bar):
    user, business, _, beer = bar  # Castle Lite, 20 per crate, 200 bottles in stock
    gin = _spirit(business, "Malawi Gin", user)
    c = _client(user, business)
    lines = [
        {"product_id": beer.pk, "unit": "crate", "quantity": "3", "cost_per_unit": "42,000", "price_per_bottle": "3500"},
        {"product_id": gin.pk, "unit": "bottle", "quantity": "6", "cost_per_unit": "18000"},
    ]
    r = c.post(reverse("liquor:v3_stock_in"), {"lines": json.dumps(lines), "supplier": "Southern Bottlers"}, follow=True)
    assert "Delivery recorded: 2 products, MK 234,000" in r.content.decode()
    assert bottles(beer) == 200 + 60
    beer.refresh_from_db(); assert beer.price_per_bottle == D("3500")
    notes = set(LiquorStockMovement.objects.filter(business=business, movement_type="receipt",
                                                   product__in=[beer, gin], notes__startswith="Supplier").values_list("notes", flat=True))
    assert notes == {"Supplier: Southern Bottlers"}


def test_delivery_is_all_or_nothing(bar):
    user, business, _, beer = bar
    c = _client(user, business)
    lines = [
        {"product_id": beer.pk, "unit": "crate", "quantity": "3", "cost_per_unit": "42000"},
        {"product_id": beer.pk, "unit": "shot", "quantity": "1", "cost_per_unit": "100"},  # beer has no shots
    ]
    before = bottles(beer)
    r = c.post(reverse("liquor:v3_stock_in"), {"lines": json.dumps(lines)})
    assert r.status_code == 200
    assert bottles(beer) == before


def test_missing_cost_is_refused_with_a_clear_message(bar):
    user, business, _, beer = bar
    c = _client(user, business)
    r = c.post(reverse("liquor:v3_stock_in"),
               {"lines": json.dumps([{"product_id": beer.pk, "unit": "crate", "quantity": "2", "cost_per_unit": ""}])})
    assert "Line 1: enter a quantity and the cost." in r.content.decode()


def test_repeat_last_delivery_offers_the_last_batch(bar):
    user, business, _, beer = bar
    gin = _spirit(business, "Malawi Gin", user)
    c = _client(user, business)
    lines = [{"product_id": beer.pk, "unit": "crate", "quantity": "4", "cost_per_unit": "41000"},
             {"product_id": gin.pk, "unit": "bottle", "quantity": "2", "cost_per_unit": "18000"}]
    c.post(reverse("liquor:v3_stock_in"), {"lines": json.dumps(lines), "supplier": "Kwacha Traders"})
    last = _last_delivery(business)
    assert last["supplier"] == "Kwacha Traders"
    got = {(l["product_id"], l["unit"], l["quantity"], l["cost_per_unit"]) for l in last["lines"]}
    assert got == {(beer.pk, "crate", 4, "41000.00"), (gin.pk, "bottle", 2, "18000.00")}
    page = c.get(reverse("liquor:v3_stock_in")).content.decode()
    assert "Repeat last delivery" in page


def test_dashboard_bottles_in_stock_comes_from_the_stock_ledger(bar):
    user, business, _, beer = bar  # 10 crates x 20 = 200 bottles received
    c = _client(user, business)
    r = c.get("/verticals/liquor/dashboard/")
    assert r.status_code == 200
    assert r.context["total_bottles_in_stock"] == bottles(beer) == 200


def test_stock_in_sets_shots_per_bottle_and_shot_price(bar):
    """Tap-to-add stock-in: the merchant can set shots per bottle and the shot
    price while receiving. Stock already on the shelf is kept in bottles + ml,
    so it is unaffected."""
    user, business, _, _ = bar
    gin = _spirit(business, "Malawi Gin", user)  # 750 ml, 25 ml shots = 30 shots
    c = _client(user, business)
    lines = [{"product_id": gin.pk, "unit": "bottle", "quantity": "2", "cost_per_unit": "18000",
              "servings": "25", "price_per_serving": "1800"}]
    r = c.post(reverse("liquor:v3_stock_in"), {"lines": json.dumps(lines), "supplier": "Kwacha Traders"}, follow=True)
    page = r.content.decode()
    assert "Delivery recorded: 1 product, MK 36,000" in page
    assert 'data-testid="delivery-done"' in page and "Kwacha Traders" in page
    gin.refresh_from_db()
    assert gin.serving_size_ml == 30 and gin.shots_per_bottle == 25
    assert gin.price_per_shot == D("1800")
    # the success card shows once
    assert 'data-testid="delivery-done"' not in c.get(reverse("liquor:v3_stock_in")).content.decode()


def test_stock_in_refuses_impossible_shots_per_bottle(bar):
    user, business, _, _ = bar
    gin = _spirit(business, "Malawi Gin", user)
    c = _client(user, business)
    lines = [{"product_id": gin.pk, "unit": "bottle", "quantity": "1", "cost_per_unit": "18000", "servings": "5000"}]
    r = c.post(reverse("liquor:v3_stock_in"), {"lines": json.dumps(lines)})
    assert r.status_code == 200 and "too many shots" in r.content.decode()
    gin.refresh_from_db(); assert gin.serving_size_ml == 25


def test_stock_in_page_lists_categories_for_tap_to_add(bar):
    user, business, _, beer = bar
    _spirit(business, "Malawi Gin", user)
    page = _client(user, business).get(reverse("liquor:v3_stock_in")).content.decode()
    assert 'id="tiles"' in page and "Tap + on a drink" in page
    assert '"serving_label"' in page and '"color"' in page
