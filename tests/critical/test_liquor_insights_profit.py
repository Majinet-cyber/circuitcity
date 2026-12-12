"""Liquor insights: profit = revenue - cost of every sale, credit sales included."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_verticals import LiquorSale
from inventory.services import liquor_stock as S
from inventory.services.liquor_sale import create_liquor_sale_cart
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = pytest.mark.critical
D = Decimal


def test_credit_sale_cost_counts_in_profit(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    beer = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name="Castle Lite", category="beer",
                        bottles_per_crate=20, price_per_bottle=D("3000"), is_active=True, track_inventory=True)
    S.configure_product(beer)
    S.receive_stock(business=business, product_id=beer.pk, unit="crate", quantity=5,
                    cost_per_unit=D("40000"), user=user)
    create_liquor_sale_cart(business=business, user=user, client_txn_id="cash-1",
                            payments={"cash": "30000"},
                            lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 10}])
    create_liquor_sale_cart(business=business, user=user, client_txn_id="cred-1",
                            payments={"credit": "15000"}, customer_name="Kondwani Phiri",
                            lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 5}])
    sales = LiquorSale.objects.filter(business=business)
    assert sales.filter(is_credit=True).exists()
    revenue = sum(s.total_price for s in sales)
    cost = sum(s.total_cost for s in sales)
    assert cost > 0

    client = setup_authenticated_client(user, business, location)
    r = client.get(reverse("liquor:business_insights_api") + "?days=1")
    assert r.status_code == 200, r.content[:300]
    data = r.json()
    assert D(str(data["today_profit"])) == revenue - cost
