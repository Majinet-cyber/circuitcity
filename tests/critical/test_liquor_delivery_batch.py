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
