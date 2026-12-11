"""General Store acceptance scenarios from the 2.0 mandate. Each runs the real
services end to end: department, product, stock in, sale, money."""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.mixed_retail_seed import seed_mixed_retail_catalog
from inventory.models_mixed_retail import RetailDepartment, RetailProduct
from inventory.services import mixed_retail as svc
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = pytest.mark.critical
D = Decimal


@pytest.fixture
def shop(db):
    seed_mixed_retail_catalog()
    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    client = setup_authenticated_client(user, business, location)
    return user, business, client


def _enable(client, **data):
    r = client.post(reverse("mixed_retail:api_department_enable"), data)
    assert r.status_code == 200, r.content
    return r.json()["department"]


def _product(business, dept_id, **kw):
    return RetailProduct.objects.create(business=business, department_id=dept_id, **kw)


def test_stationery_without_barcodes(shop):
    user, business, client = shop
    dept = _enable(client, slug="office-stationery")
    paper = _product(business, dept["id"], name="A4 paper 80gsm", unit="ream", sku="",
                     cost_price=D("9000"), selling_price=D("12000"))
    svc.receive_stock(business=business, product_id=paper.pk, quantity="20", unit_cost="9000")
    r = svc.sell(business=business, user=user, lines=[{"product_id": paper.pk, "quantity": "3"}])
    assert r["total"] == D("36000.00") and r["profit"] == D("9000.00")
    with pytest.raises(ValidationError):  # reams are whole
        svc.sell(business=business, user=user, lines=[{"product_id": paper.pk, "quantity": "0.5"}])
    paper.refresh_from_db()
    assert paper.stock_quantity == D("17")


def test_oil_and_motorcycle_parts_one_receipt(shop):
    user, business, client = shop
    oils = _enable(client, slug="motor-oils-lubricants")
    parts = _enable(client, slug="vehicle-motorcycle-parts")
    oil = _product(business, oils["id"], name="15W-40 engine oil 1L", unit="bottle",
                   cost_price=D("7000"), selling_price=D("9500"))
    pads = _product(business, parts["id"], name="Brake pads (Bajaj Boxer)", unit="pair",
                    cost_price=D("3500"), selling_price=D("6000"))
    svc.receive_stock(business=business, product_id=oil.pk, quantity="12", unit_cost="7000")
    svc.receive_stock(business=business, product_id=pads.pk, quantity="6", unit_cost="3500")
    r = svc.sell(business=business, user=user, lines=[
        {"product_id": oil.pk, "quantity": "2"}, {"product_id": pads.pk, "quantity": "1"}])
    assert r["total"] == D("25000.00") and r["cogs"] == D("17500.00")


def test_cable_sold_by_the_metre(shop):
    user, business, client = shop
    dept = _enable(client, slug="electrical-solar")
    cable = _product(business, dept["id"], name="2.5mm twin & earth cable", unit="m",
                     cost_price=D("1200"), selling_price=D("1800"))
    svc.receive_stock(business=business, product_id=cable.pk, quantity="100", unit_cost="1200")
    r = svc.sell(business=business, user=user, lines=[{"product_id": cable.pk, "quantity": "12.5"}])
    assert r["total"] == D("22500.00")
    cable.refresh_from_db()
    assert cable.stock_quantity == D("87.5")


def test_custom_department_and_custom_product(shop):
    user, business, client = shop
    dept = _enable(client, name="Fishing gear")
    assert RetailDepartment.objects.get(pk=dept["id"]).business_id == business.pk
    again = _enable(client, name="Fishing gear")
    assert again["id"] == dept["id"]  # reused, not duplicated
    net = _product(business, dept["id"], name="Gill net 50m", unit="pcs",
                   cost_price=D("25000"), selling_price=D("32000"))
    svc.receive_stock(business=business, product_id=net.pk, quantity="2", unit_cost="25000")
    assert svc.sell(business=business, user=user, lines=[{"product_id": net.pk, "quantity": "1"}])["ok"]


def test_custom_department_is_private_to_its_store(shop):
    _, business, client = shop
    mine = _enable(client, name="Fishing gear")
    other_user, other, loc = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    other_client = setup_authenticated_client(other_user, other, loc)
    r = other_client.post(reverse("mixed_retail:api_department_enable"), {"dept_id": mine["id"]})
    assert r.status_code in (400, 404)
