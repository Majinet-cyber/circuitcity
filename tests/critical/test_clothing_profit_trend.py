"""Profit overlay on the existing clothing sales chart."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models_verticals import ClothingSale
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
URL = "verticals:clothing_sales_trend_json"


def sale(business, price, cost, *, days_ago=0, voided=False):
    return ClothingSale.objects.create(
        business=business, quantity=1,
        unit_price=Decimal(price), total_price=Decimal(price),
        unit_cost=Decimal(cost), total_cost=Decimal(cost),
        sold_at=timezone.now() - timedelta(days=days_ago), is_voided=voided,
    )


def test_profit_uses_recorded_costs_and_excludes_other_tenants_and_voids(settings):
    settings.EMAJINET_CLOTHING_PROFIT_TREND = True
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    other_user, other_business, _ = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    assert business.pk != other_business.pk
    c = setup_authenticated_client(user, business, location)
    sale(business, "90000", "50000")
    sale(business, "60000", "75000")
    sale(business, "100000", "5000", voided=True)
    sale(other_business, "400000", "1000")
    r = c.get(reverse(URL), {"range": "today"})
    assert r.status_code == 200
    data = r.json()
    assert data["revenue"] == [150000]
    assert data["profit"] == [25000]
    assert data["count"] == [2]
    assert data["has_data"] is True


def test_profit_gaps_for_unknown_cost_and_loss_and_empty_days(settings):
    settings.EMAJINET_CLOTHING_PROFIT_TREND = True
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    c = setup_authenticated_client(user, business, location)
    sale(business, "10000", "0")
    sale(business, "10000", "2000")
    sale(business, "10000", "12000", days_ago=1)
    r = c.get(reverse(URL), {"range": "7d"})
    assert r.status_code == 200
    data = r.json()
    assert len(data["profit"]) == len(data["labels"]) == 7
    assert data["profit"] == [0, 0, 0, 0, 0, -2000, None]
    assert data["revenue"][-1] == 20000


def test_profit_feature_off_preserves_chart_contract(settings):
    settings.EMAJINET_CLOTHING_PROFIT_TREND = False
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    c = setup_authenticated_client(user, business, location)
    sale(business, "10000", "5000")
    data = c.get(reverse(URL), {"range": "today"}).json()
    assert "profit" not in data
    assert data["revenue"] == [10000]
    assert data["count"] == [1]
