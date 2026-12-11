"""Hardware Sell (/inventory/api/mark-sold/) records a sale and its money.

Before Dec 2026 the endpoint only flipped the item to SOLD: no Sale row, so
hardware revenue never reached reports or Cash & Bank.
"""
import json
from decimal import Decimal

import pytest
from django.test import Client

from inventory.business_kinds import BusinessKind
from inventory.models import InventoryItem, Location, Product
from sales.models import Sale
from tests.critical.conftest import bootstrap_business_with_user
from tenants.models import Business

URL = "/inventory/api/mark-sold/"


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.HARDWARE, role="MANAGER")
    product = Product.objects.create(business=business, name="Bosch drill")
    item = InventoryItem.objects.create(
        business=business, product=product, current_location=location, imei="HW-DRILL-0001",
        order_price=Decimal("60000"), selling_price=Decimal("85000"), status="IN_STOCK",
    )
    c = Client()
    c.force_login(user)
    s = c.session
    s["active_business_id"] = business.id
    s.save()
    return c, business, location, item


def _sell(c, payload):
    return c.post(URL, data=json.dumps(payload), content_type="application/json")


def test_sale_and_cash_are_recorded(shop, django_capture_on_commit_callbacks):
    from wallet.models import CashBankTransaction

    c, business, location, item = shop
    with django_capture_on_commit_callbacks(execute=True):
        r = _sell(c, {"code": item.imei, "price": "90000", "location_id": location.pk})
    assert r.status_code == 200, r.content
    sale = Sale.objects.get(item=item)
    assert sale.price == Decimal("90000")
    assert sale.location_id == location.pk
    assert r.json().get("sale_id") == sale.pk
    cash = CashBankTransaction.objects.filter(business=business, related_sale_reference=f"sale:Sale:{sale.pk}")
    assert cash.count() == 1
    assert cash.get().amount == Decimal("90000")


def test_price_defaults_to_selling_price(shop):
    c, business, location, item = shop
    assert _sell(c, {"code": item.imei}).status_code == 200
    assert Sale.objects.get(item=item).price == Decimal("85000")


def test_selling_twice_records_one_sale(shop):
    c, business, location, item = shop
    assert _sell(c, {"code": item.imei, "price": "90000"}).status_code == 200
    second = _sell(c, {"code": item.imei, "price": "90000"})
    assert second.status_code in (400, 409)
    assert Sale.objects.filter(item=item).count() == 1


def test_another_business_location_is_ignored(shop):
    c, business, location, item = shop
    other = Business.objects.create(name="Elsewhere", business_kind="hardware", status="ACTIVE")
    foreign = Location.objects.create(business=other, name="Their shop")
    assert _sell(c, {"code": item.imei, "location_id": foreign.pk}).status_code == 200
    assert Sale.objects.get(item=item).location_id == location.pk


def test_commission_amount_does_not_break_the_sale(shop):
    c, business, location, item = shop
    assert _sell(c, {"code": item.imei, "price": "90000", "commission": "5000"}).status_code == 200
    assert Sale.objects.get(item=item).commission_pct == Decimal("0")
