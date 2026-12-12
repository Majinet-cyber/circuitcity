"""
Phone stock page charts (inventory/list): after a real sale, every period
the page offers must return that sale (never "No data").
"""
import pytest
from django.urls import reverse

from tests.test_phones_scan_gamified import (  # noqa: F401  (fixtures)
    agent_user, location, manager_user, other_business, phones_business, set_active_business, tecno_phone,
)

pytestmark = pytest.mark.django_db

IMEI = "490154203237518"


@pytest.fixture
def one_sale(client, manager_user, phones_business, location, tecno_phone):
    client.force_login(manager_user)
    set_active_business(client, phones_business)
    client.post(reverse("inventory:phone_scan_in"),
                {"brand": "tecno", "catalog_product_id": tecno_phone.id, "imei": IMEI, "order_price": "400000"})
    client.post(reverse("inventory:phone_scan_sell"),
                {"brand": "tecno", "imei": IMEI, "selling_price": "550000", "payment_method": "CASH"})
    return client


@pytest.mark.parametrize("period", ["month", "7d", "today"])
def test_sales_trend_shows_the_sale(one_sale, period):
    count = one_sale.get(f"/inventory/api/sales-trend/?period={period}&metric=count").json()
    assert sum(count["values"]) == 1, count
    amount = one_sale.get(f"/inventory/api/sales-trend/?period={period}&metric=amount").json()
    assert sum(amount["values"]) == 550000, amount


@pytest.mark.parametrize("period", ["today", "month", "7d"])
def test_top_models_shows_the_sale(one_sale, period):
    data = one_sale.get(f"/inventory/api/top-models/?period={period}").json()
    assert data["labels"] and sum(data["values"]) == 1, data


def test_month_means_this_calendar_month(one_sale):
    from django.utils import timezone
    data = one_sale.get("/inventory/api/sales-trend/?period=month&metric=count").json()
    assert len(data["labels"]) == timezone.localdate().day


def test_other_business_sees_nothing(client, one_sale, other_business, django_user_model):
    from tenants.models import Membership
    u = django_user_model.objects.create_user(username="other", password="x")
    Membership.objects.create(user=u, business=other_business, role="MANAGER", status="ACTIVE")
    client.force_login(u)
    set_active_business(client, other_business)
    data = client.get("/inventory/api/sales-trend/?period=month&metric=count").json()
    assert sum(data["values"]) == 0
    data = client.get("/inventory/api/top-models/?period=month").json()
    assert sum(data.get("values") or [0]) == 0
