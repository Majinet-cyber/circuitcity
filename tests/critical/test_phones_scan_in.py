"""Phones scan-in: a new shop gets the standard model list (no prices), can add
its own model with any RAM/ROM, records its own cost and selling price (remembered
per model), and can restock a device it sold before without losing its history."""
from decimal import Decimal

import pytest
from django.test import Client

from inventory.business_kinds import BusinessKind
from inventory.models import InventoryItem
from inventory.models_phone_products import PhoneProductCatalog
from tests.critical.conftest import bootstrap_business_with_user

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
URL = "/inventory/phones/scan-in/"


def _client(user, business):
    c = Client()
    c.force_login(user)
    s = c.session
    s["active_business_id"] = business.pk
    s.save()
    return c


@pytest.fixture
def shop():
    user, business, _ = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    return user, business, _client(user, business)


def test_new_shop_gets_models_without_prices_and_can_add_its_own(shop):
    user, business, c = shop
    assert c.get(URL).status_code == 200
    seeded = PhoneProductCatalog.objects.filter(business=business)
    assert seeded.exists() and not seeded.exclude(default_cost_price__isnull=True).exclude(default_cost_price=0).exists()
    r = c.post("/inventory/api/phone-models/add/", {"brand": "tecno", "model_name": "Spark  Go 2", "ram_gb": "3", "rom_gb": "64"})
    data = r.json()
    assert data["ok"] and data["created"]
    m = PhoneProductCatalog.objects.get(pk=data["model"]["id"])
    assert (m.business_id, m.brand, m.model_name, m.ram_gb, m.rom_gb) == (business.pk, "TECNO", "Spark Go 2", 3, 64)
    bad = c.post("/inventory/api/phone-models/add/", {"brand": "TECNO", "model_name": "X", "ram_gb": "0", "rom_gb": "64"})
    assert bad.status_code == 400


def test_scan_in_records_merchant_prices_and_remembers_them(shop):
    user, business, c = shop
    c.get(URL)
    model = PhoneProductCatalog.objects.filter(business=business, brand="TECNO").first()
    r = c.post(URL, {"brand": "TECNO", "catalog_product_id": model.pk, "imei": "356938035643809",
                     "order_price": "450,000", "selling_price": "520000", "has_barcode": "no"})
    assert r.status_code == 302
    item = InventoryItem.objects.get(imei="356938035643809")
    assert item.business_id == business.pk and item.order_price == Decimal("450000") and item.status == "IN_STOCK"
    model.refresh_from_db()
    assert model.default_cost_price == Decimal("450000") and model.default_selling_price == Decimal("520000")


def test_same_imei_cannot_be_in_stock_twice_but_a_sold_device_can_be_restocked(shop):
    user, business, c = shop
    c.get(URL)
    model = PhoneProductCatalog.objects.filter(business=business).first()
    post = {"brand": model.brand, "catalog_product_id": model.pk, "imei": "490154203237518", "order_price": "300000",
            "has_barcode": "no"}
    c.post(URL, post)
    c.post(URL, post)
    assert InventoryItem.objects.filter(imei="490154203237518").count() == 1
    item = InventoryItem.objects.get(imei="490154203237518")
    InventoryItem.objects.filter(pk=item.pk).update(status="SOLD")  # sold earlier, now bought back / returned
    c.post(URL, dict(post, order_price="280000"))
    item.refresh_from_db()
    assert item.status == "IN_STOCK" and item.order_price == Decimal("280000")
    assert InventoryItem.objects.filter(imei="490154203237518").count() == 1


def test_imei_of_another_business_is_refused_without_leaking_it(shop):
    user, business, c = shop
    other_user, other, _ = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    _client(other_user, other).get(URL)
    om = PhoneProductCatalog.objects.filter(business=other).first()
    _client(other_user, other).post(URL, {"brand": om.brand, "catalog_product_id": om.pk, "imei": "352099001761481",
                                          "order_price": "1", "has_barcode": "no"})
    c.get(URL)
    m = PhoneProductCatalog.objects.filter(business=business).first()
    r = c.post(URL, {"brand": m.brand, "catalog_product_id": m.pk, "imei": "352099001761481", "order_price": "1",
                     "has_barcode": "no"}, follow=True)
    html = r.content.decode()
    assert "registered to another business" in html and other.name not in html
    assert InventoryItem.all_objects.get(imei="352099001761481").business_id == other.pk


def test_imei_lookup_identifies_phone_and_sale_completes_once(shop):
    user, business, c = shop
    c.get(URL)
    model = PhoneProductCatalog.objects.filter(business=business, brand="TECNO").first()
    c.post(URL, {"brand": "TECNO", "catalog_product_id": model.pk, "imei": "356938035643817",
                 "order_price": "300000", "selling_price": "375000", "has_barcode": "no"})
    info = c.get("/inventory/api/phone-cost-by-imei/?imei=356938035643817").json()
    assert info["ok"] and info["in_stock"] and info["suggested_price"] == 375000 and info["cost_price"] == 300000
    r = c.post("/inventory/scan-sold/", {"brand": "tecno", "imei": "356938035643817", "selling_price": "380000",
                                        "payment_method": "CASH"})
    assert r.status_code == 302
    item = InventoryItem.objects.get(imei="356938035643817")
    assert item.status == "SOLD"
    c.post("/inventory/scan-sold/", {"brand": "tecno", "imei": "356938035643817", "selling_price": "380000",
                                    "payment_method": "CASH"})
    from sales.models import Sale
    assert Sale.objects.filter(item=item).count() == 1
    assert c.get("/inventory/api/phone-cost-by-imei/?imei=356938035643817").json()["in_stock"] is False
