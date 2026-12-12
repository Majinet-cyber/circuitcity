"""Liquor My Stock: the staff member's held stock, today's own sales and return controls."""
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from inventory.models_liquor_assignment import LiquorStockAssignment
from inventory.services.liquor_sale import create_liquor_sale_cart
from tests.critical.test_liquor_payments_credit import bar  # noqa: F401

pytestmark = pytest.mark.critical


def test_my_stock_shows_holdings_and_today(bar):
    user, business, _, beer = bar
    LiquorStockAssignment.objects.create(business=business, agent=user, product=beer, bottles_assigned=10,
                                         bottles_sold=8, unit_cost_price=Decimal("2000"),
                                         unit_sell_price=Decimal("3000"), assigned_by=user)
    create_liquor_sale_cart(business=business, user=user, client_txn_id="ms-1", payments={"cash": "6000"},
                            lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 2}])
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    r = c.get(reverse("liquor:my_stock"))
    assert r.status_code == 200
    html = r.content.decode()
    assert 'data-testid="liquor-my-stock"' in html
    assert "Castle Lite" in html and "Return to bar" in html and "Running low" in html
    assert r.context["sold_today_total"] == Decimal("6000.00")
    assert r.context["drinks_today"] == 2
    assert r.context["my_assignments"][0].sold_pct == 80
