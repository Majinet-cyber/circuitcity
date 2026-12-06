"""Liquor 'Fix a mistake': managers undo a wrong sale or delivery; records are kept."""
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from inventory.models import LiquorStockMovement, MerchProduct
from inventory.models_verticals import LiquorSale, LiquorStockInTransaction
from inventory.services import liquor_stock as S
from inventory.services.liquor_sale import create_liquor_sale_cart
from tests.critical.test_liquor_payments_credit import bar, bottles, cash_in, cash_out  # noqa: F401

pytestmark = pytest.mark.critical
D = Decimal


def _client(user, business):
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    return c


def test_page_lists_sales_and_deliveries(bar):
    user, business, _, beer = bar
    create_liquor_sale_cart(business=business, user=user, client_txn_id="fx-1", payments={"cash": "6000"},
                            lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 2}])
    r = _client(user, business).get(reverse("liquor:fix_mistakes"))
    assert r.status_code == 200
    html = r.content.decode()
    assert "Undo sale" in html and "Undo delivery" in html and "Castle Lite" in html


def test_undo_sale_restores_stock_and_refunds(bar):
    user, business, _, beer = bar
    before = bottles(beer)
    res = create_liquor_sale_cart(business=business, user=user, client_txn_id="fx-2", payments={"cash": "9000"},
                                  lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 3}])
    sale = LiquorSale.objects.get(business=business, cart_ref=res["cart_ref"])
    assert bottles(beer) == before - 3
    c = _client(user, business)
    # A reason is required
    c.post(reverse("liquor:fix_undo_sale"), {"cart_ref": sale.cart_ref, "reason": ""})
    assert not LiquorSale.all_objects.get(pk=sale.pk).is_voided
    c.post(reverse("liquor:fix_undo_sale"), {"cart_ref": sale.cart_ref, "reason": "Wrong drink"})
    s = LiquorSale.all_objects.get(pk=sale.pk)
    assert s.is_voided and s.void_reason == "Wrong drink"
    assert bottles(beer) == before
    assert cash_in(business) - cash_out(business) == D("0")
    # Second undo is refused, nothing changes
    c.post(reverse("liquor:fix_undo_sale"), {"cart_ref": sale.cart_ref, "reason": "again"})
    assert bottles(beer) == before


def test_undo_delivery_offsets_and_keeps_history(bar):
    user, business, _, beer = bar
    avg_before = MerchProduct.objects.get(pk=beer.pk).cost_per_bottle
    S.receive_stock(business=business, product_id=beer.pk, unit="crate", quantity=2, cost_per_unit=D("50000"), user=user)
    mv = LiquorStockMovement.objects.filter(business=business, movement_type="receipt").order_by("-pk").first()
    stock = bottles(beer)
    c = _client(user, business)
    c.post(reverse("liquor:fix_undo_delivery", args=[mv.pk]), {"reason": "Entered twice"})
    assert bottles(beer) == stock - 40
    assert MerchProduct.objects.get(pk=beer.pk).cost_per_bottle == avg_before
    assert LiquorStockMovement.objects.filter(pk=mv.pk).exists()  # original kept
    from django.db.models import Sum
    spent = LiquorStockInTransaction.objects.filter(business=business).aggregate(t=Sum("total_cost"))["t"]
    assert spent == D("400000.00")  # only the first delivery (10 crates x 40,000) remains
    # Undoing twice is refused
    c.post(reverse("liquor:fix_undo_delivery", args=[mv.pk]), {"reason": "again"})
    assert bottles(beer) == stock - 40


def test_cannot_undo_delivery_already_sold(bar):
    user, business, _, beer = bar
    first = LiquorStockMovement.objects.filter(business=business, movement_type="receipt").first()
    create_liquor_sale_cart(business=business, user=user, client_txn_id="fx-3", payments={"cash": "3000"},
                            lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 1}])
    stock = bottles(beer)
    _client(user, business).post(reverse("liquor:fix_undo_delivery", args=[first.pk]), {"reason": "oops"})
    assert bottles(beer) == stock


def test_agents_cannot_open_fix_page(bar):
    from django.contrib.auth import get_user_model
    from tenants.models import Membership
    _user, business, location, _beer = bar
    agent = get_user_model().objects.create_user(username="agent@fx.test", email="agent@fx.test", password="x-pass-123")
    Membership.objects.create(user=agent, business=business, role="AGENT", status="ACTIVE", location=location)
    r = _client(agent, business).get(reverse("liquor:fix_mistakes"))
    assert r.status_code in (302, 403)
