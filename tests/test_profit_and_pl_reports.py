"""
Profit chart and P&L report read phone sales from sales.Sale, whose sold_at is
a date. They used datetime-only lookups (500 / silently empty).
"""
from decimal import Decimal

import pytest
from django.utils import timezone

pytestmark = pytest.mark.django_db


@pytest.fixture
def sold_phone(django_user_model):
    from inventory.models import InventoryItem, Location, Product
    from sales.models import Sale
    from tenants.models import Business, Membership

    biz = Business.objects.create(name="PL Phones", slug="pl-phones", business_kind="phones")
    mgr = django_user_model.objects.create_user(username="plmgr", password="x", is_staff=True)
    Membership.objects.create(user=mgr, business=biz, role="MANAGER", status="ACTIVE")
    loc = Location.objects.create(business=biz, name="Main")
    product = Product.objects.create(code="PL-1", brand="Tecno", model="Spark 20")
    item = InventoryItem.objects.create(business=biz, product=product, current_location=loc,
                                        order_price=Decimal("400000"), status="SOLD")
    Sale.objects.create(item=item, agent=mgr, location=loc, sold_at=timezone.localdate(), price=Decimal("550000"))
    return biz, mgr


def test_profit_data_api_counts_the_sale(client, sold_phone):
    biz, mgr = sold_phone
    client.force_login(mgr)
    s = client.session; s["active_business_id"] = biz.pk; s.save()
    r = client.get("/dashboard/api/profit-data/")
    assert r.status_code == 200
    assert sum(r.json()["data"]) == 150000
    r = client.get("/dashboard/api/profit-data/?group_by=model")
    assert r.status_code == 200


def test_pl_report_data_uses_phone_sales(sold_phone):
    from ccreports.views import _pl_data
    today = timezone.localdate()
    data = _pl_data(sold_phone[0], today.replace(day=1), today)
    assert data["revenue"] == Decimal("550000") and data["cogs"] == Decimal("400000")
    assert data["top_products"][0]["item__product__name"] == "Tecno Spark 20"
