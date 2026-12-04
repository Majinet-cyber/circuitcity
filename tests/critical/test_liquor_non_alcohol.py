"""
Liquor bars also sell soft drinks, water and snacks: they must be offered in
stock-in and on the sell screen like any drink.
"""
import json

import pytest
from django.test import Client
from django.urls import reverse

from inventory.models import MerchProduct
from tests.critical.test_liquor_payments_credit import bar, bottles  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


def _client(user, business):
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    return c


def test_every_category_is_offered_on_stock_in_and_sell(bar):
    user, business, _, _beer = bar
    c = _client(user, business)
    page = c.get(reverse("liquor:v3_stock_in")).content.decode()
    for key in ("soft_drinks", "water", "snacks"):
        assert f"key: '{key}'" in page
    assert "+ Add first" in page and "NEW_PRODUCT_URL" in page
    pos = c.get(reverse("liquor:sell")).content.decode()
    assert "pos-ctile-empty" in pos and "NEW_PRODUCT_URL" in pos


def test_add_first_opens_form_with_category_chosen(bar):
    user, business, _, _beer = bar
    c = _client(user, business)
    form = c.get(reverse("liquor:v3_product_new") + "?category=soft_drinks").content.decode()
    assert 'value="soft_drinks" checked' in form


@pytest.mark.parametrize("group,name", [("soft_drinks", "Coca-Cola 500ml"), ("water", "Chombe Water 500ml"),
                                        ("snacks", "Simba Chips")])
def test_soft_drink_water_snack_received_and_sold(bar, group, name):
    user, business, _, _beer = bar
    c = _client(user, business)
    r = c.post(reverse("liquor:v3_product_new"), {"category": group, "name": name, "price_per_bottle": "1000",
                                                   "cost_per_container": "600"})
    assert r.status_code == 302, r.content.decode()[:500]
    p = MerchProduct.objects.get(business=business, name=name)
    assert p.category_group == group

    lines = [{"product_id": p.pk, "unit": "bottle", "quantity": "24", "cost_per_unit": "600"}]
    c.post(reverse("liquor:v3_stock_in"), {"lines": json.dumps(lines)})
    assert bottles(p) == 24

    pos = c.get(reverse("liquor:sell")).content.decode()
    assert name in pos and f'"category": "{group}"' in pos
