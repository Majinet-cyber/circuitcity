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


@pytest.mark.parametrize("method,sale_method", [
    ("cash", "CASH"), ("bank", "BANK"), ("airtel_money", "MOBILE_MONEY"), ("mpamba", "MOBILE_MONEY"),
])
def test_payment_method_books_money_to_that_account(shop, django_capture_on_commit_callbacks, method, sale_method):
    from wallet.models import CashBankTransaction, SalePayment

    c, business, location, item = shop
    with django_capture_on_commit_callbacks(execute=True):
        r = _sell(c, {"code": item.imei, "price": "90000", "payment_method": method})
    assert r.status_code == 200, r.content
    sale = Sale.objects.get(item=item)
    assert sale.payment_method == sale_method
    pay = SalePayment.objects.get(business=business, reference=f"sale:Sale:{sale.pk}")
    assert (pay.method, pay.amount) == (method, Decimal("90000"))
    cash = CashBankTransaction.objects.filter(business=business, related_sale_reference__startswith=f"sale:Sale:{sale.pk}")
    assert cash.count() == 1  # posted once, by the payment step, not again by the signal
    assert cash.get().payment_method == method
    assert cash.get().amount == Decimal("90000")


def test_unknown_payment_method_is_refused_and_nothing_sold(shop):
    c, business, location, item = shop
    r = _sell(c, {"code": item.imei, "price": "90000", "payment_method": "bitcoin"})
    assert r.status_code == 400
    item.refresh_from_db()
    assert str(item.status).upper() != "SOLD"
    assert not Sale.objects.filter(item=item).exists()


def test_hardware_sell_page_offers_payment_methods(shop):
    """Hardware's Sell entry is scan-sold (quick-sell redirects there)."""
    c, *_ = shop
    r = c.get("/inventory/sell/quick/", follow=True)
    body = r.content.decode()
    assert "scan-sold-paid-by" in body
    for v in ("cash", "bank", "airtel_money", "mpamba"):
        assert f'value="{v}"' in body
    assert "payment_method:" in body


def test_already_sold_reply_is_recognised_by_the_page(shop):
    c, business, location, item = shop
    assert _sell(c, {"code": item.imei, "price": "90000"}).status_code == 200
    j = _sell(c, {"code": item.imei, "price": "90000"}).json()
    assert j.get("error_code") == "ALREADY_SOLD" or "not in stock" in (j.get("error") or "").lower()
