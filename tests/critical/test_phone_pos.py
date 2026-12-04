"""
Phones one-screen Sell page: stock is visible, several phones per sale,
liquor-style split payments, real game stats, and a starter catalog for
new phone shops.
"""
import json
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models import InventoryItem, Location, Product
from inventory.models_phone_products import PhoneProductCatalog
from sales.models import Sale
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import SalePayment

pytestmark = pytest.mark.critical


def _phone(business, location, imei, model="SPARK 40", price="300000"):
    product, _ = Product.objects.get_or_create(brand="TECNO", model=model, variant="4+128",
                                               defaults={"name": f"TECNO {model}"})
    return InventoryItem.objects.create(
        business=business, product=product, current_location=location, imei=imei,
        order_price=Decimal("200000"), selling_price=Decimal(price), status="IN_STOCK",
    )


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    client = setup_authenticated_client(user, business, location)
    return user, business, location, client


def test_sell_page_shows_stock_grouped_by_model(shop):
    user, business, location, client = shop
    _phone(business, location, "356789012345671")
    _phone(business, location, "356789012345672")
    _phone(business, location, "356789012345673", model="POP 10")
    r = client.get(reverse("inventory:phone_pos"))
    assert r.status_code == 200
    groups = {g["model"]: g["count"] for g in r.context["groups"]}
    assert groups == {"SPARK 40": 2, "POP 10": 1}
    assert r.context["in_stock"] == 3
    assert b'data-testid="phone-pos"' in r.content


def test_sell_two_phones_with_split_payment(shop):
    user, business, location, client = shop
    a = _phone(business, location, "356789012345681")
    b = _phone(business, location, "356789012345682")
    r = client.post(reverse("inventory:phone_pos"), {
        "lines": json.dumps([{"id": a.pk, "price": "300000"}, {"id": b.pk, "price": "320000"}]),
        "split": "1", "pay_cash": "400000", "pay_airtel_money": "220000",
    })
    assert r.status_code == 302
    a.refresh_from_db(); b.refresh_from_db()
    assert a.status == b.status == "SOLD"
    sales = Sale.objects.filter(item__in=[a, b])
    assert sorted(s.price for s in sales) == [Decimal("300000.00"), Decimal("320000.00")]
    paid = SalePayment.objects.filter(business=business, is_reversed=False)
    totals = {}
    for p in paid:
        totals[p.method] = totals.get(p.method, Decimal("0")) + p.amount
    assert totals == {"cash": Decimal("400000.00"), "airtel_money": Decimal("220000.00")}
    # every sale's own split adds up to its price
    for s in sales:
        assert sum(p.amount for p in paid.filter(reference=f"sale:Sale:{s.pk}")) == s.price


def test_split_must_match_total_and_nothing_is_sold(shop):
    user, business, location, client = shop
    a = _phone(business, location, "356789012345691")
    client.post(reverse("inventory:phone_pos"), {
        "lines": json.dumps([{"id": a.pk, "price": "300000"}]), "split": "1", "pay_cash": "100000",
    })
    a.refresh_from_db()
    assert a.status == "IN_STOCK"
    assert not Sale.objects.filter(item=a).exists()


def test_already_sold_phone_cannot_be_sold_again(shop):
    user, business, location, client = shop
    a = _phone(business, location, "356789012345701")
    payload = {"lines": json.dumps([{"id": a.pk, "price": "300000"}]), "payment_method": "cash"}
    client.post(reverse("inventory:phone_pos"), payload)
    client.post(reverse("inventory:phone_pos"), payload)
    assert Sale.objects.filter(item=a).count() == 1


def test_agent_sees_only_their_shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.PHONES, role="AGENT")
    other = Location.objects.create(business=business, name="Other shop")
    _phone(business, location, "356789012345711")
    _phone(business, other, "356789012345712")
    client = setup_authenticated_client(user, business, location)
    r = client.get(reverse("inventory:phone_pos"))
    assert r.context["in_stock"] == 1


def test_game_stats_count_real_sales(shop):
    user, business, location, client = shop
    a = _phone(business, location, "356789012345721")
    client.post(reverse("inventory:phone_pos"),
                {"lines": json.dumps([{"id": a.pk, "price": "300000"}]), "payment_method": "mpamba"})
    r = client.get(reverse("inventory:phone_pos"))
    assert r.context["game"]["today"] == 1
    assert r.context["game"]["streak"] == 1
    assert r.context["last_sale"]["count"] == 1


def test_new_phone_shop_gets_starter_catalog(db, django_capture_on_commit_callbacks):
    from tests.critical.conftest import create_business, create_user

    with django_capture_on_commit_callbacks(execute=True):
        business = create_business(kind=BusinessKind.PHONES, created_by=create_user())
    models = PhoneProductCatalog.objects.filter(business=business)
    assert models.count() > 20
    assert models.filter(brand="INFINIX").exists()
    # names and sizes only: no invented prices
    assert not models.exclude(default_selling_price__isnull=True).exists()


def test_scan_in_shows_stock_per_brand_and_model(shop):
    user, business, location, client = shop
    PhoneProductCatalog.objects.create(business=business, brand="TECNO", model_name="SPARK 40",
                                       ram_gb=4, rom_gb=128, variant_label="4+128")
    _phone(business, location, "356789012345731")
    _phone(business, location, "356789012345732")
    r = client.get(reverse("inventory:scan_in"))
    assert r.status_code == 200
    tecno = [b for b in r.context["brands"] if b["name"].upper() == "TECNO"][0]
    assert tecno["in_stock"] == 2
    models = client.get(reverse("inventory:api_phone_models"), {"brand": "TECNO"}).json()["models"]
    spark = [m for m in models if m["model_name"] == "SPARK 40"][0]
    assert spark["in_stock"] == 2


def test_dashboard_payment_mix_uses_split_parts(shop):
    from inventory.verticals.phones import phones_payment_mix

    user, business, location, client = shop
    a = _phone(business, location, "356789012345741")
    b = _phone(business, location, "356789012345742")
    client.post(reverse("inventory:phone_pos"), {
        "lines": json.dumps([{"id": a.pk, "price": "300000"}]), "split": "1",
        "pay_cash": "100000", "pay_mpamba": "200000",
    })
    client.post(reverse("inventory:phone_pos"),
                {"lines": json.dumps([{"id": b.pk, "price": "250000"}]), "payment_method": "airtel_money"})
    mix = {m["method_code"]: m["amount"] for m in
           phones_payment_mix(InventoryItem.objects.filter(business=business, status="SOLD"))}
    assert mix == {"cash": Decimal("100000.00"), "mpamba": Decimal("200000.00"),
                   "airtel_money": Decimal("250000.00")}
    r = client.get(reverse("inventory_verticals:phones_dashboard"))
    assert r.status_code == 200
    assert b"TNM Mpamba" in r.content and b"Airtel Money" in r.content


def _laptop(business, location, serial, price="900000"):
    from inventory.models_phone_products import ElectronicsCategory, ElectronicsStockItem

    cat, _ = PhoneProductCatalog.objects.get_or_create(
        business=business, category=ElectronicsCategory.LAPTOP, brand="HP", model_name="250 G9",
        ram_gb=0, rom_gb=0, ram_str="8GB", storage_str="256GB SSD")
    return ElectronicsStockItem.objects.create(
        business=business, catalog_product=cat, serial_number=serial, current_location=location,
        order_price=Decimal("700000"), selling_price=Decimal(price), status="IN_STOCK", is_active=True)


def test_sell_page_sells_a_phone_and_a_laptop_together(shop):
    user, business, location, client = shop
    phone = _phone(business, location, "356789012345751")
    lap = _laptop(business, location, "5CD1234XYZ")
    r = client.get(reverse("inventory:phone_pos"))
    cats = {g["cat"] for g in r.context["groups"]}
    assert cats == {"phones", "laptops"}
    assert r.context["cats"]["laptops"] == 1
    laptop_group = [g for g in r.context["groups"] if g["cat"] == "laptops"][0]
    assert laptop_group["logo"].endswith("img/brands/hp.svg")
    r = client.post(reverse("inventory:phone_pos"), {
        "lines": json.dumps([{"id": phone.pk, "price": "300000"}, {"id": f"e{lap.pk}", "price": "950000"}]),
        "split": "1", "pay_cash": "500000", "pay_bank": "750000",
    })
    assert r.status_code == 302
    phone.refresh_from_db(); lap.refresh_from_db()
    assert phone.status == "SOLD" and lap.status == "SOLD"
    assert lap.selling_price == Decimal("950000.00") and lap.sold_by == user
    paid = SalePayment.objects.filter(business=business, is_reversed=False)
    assert sum(p.amount for p in paid) == Decimal("1250000.00")
    assert sum(p.amount for p in paid.filter(reference=f"sale:ElectronicsStockItem:{lap.pk}")) == Decimal("950000.00")
    # sold laptop cannot be sold again
    client.post(reverse("inventory:phone_pos"), {"lines": json.dumps([{"id": f"e{lap.pk}", "price": "950000"}]),
                                                 "payment_method": "cash"})
    assert SalePayment.objects.filter(reference=f"sale:ElectronicsStockItem:{lap.pk}").count() == 2


def test_laptop_stock_in_shows_counts_and_stocks_many(shop):
    user, business, location, client = shop
    _laptop(business, location, "SN-EXISTING-1")
    url = reverse("inventory:scan_in") + "?category=laptops"
    r = client.get(url)
    assert r.status_code == 200
    hp = [m for m in r.context["models_data"] if m["model"] == "250 G9"][0]
    assert hp["in_stock"] == 1 and hp["logo"].endswith("hp.svg")
    assert r.context["cat_counts"]["laptops"] == 1
    assert len(r.context["models_data"]) > 20  # starter laptop models are there
    r = client.post(url, {"catalog_id": hp["id"], "serial_numbers": "SN-A1\nSN-A2\nSN-A3",
                          "order_price": "700000", "selling_price": "900000", "location_id": location.pk})
    assert r.status_code == 302
    r = client.get(url)
    hp = [m for m in r.context["models_data"] if m["model"] == "250 G9"][0]
    assert hp["in_stock"] == 4
    assert r.context["last_stock"]["count"] == 3
    assert r.context["stocked_today"] == 4


def test_existing_shop_gets_new_starter_models_without_touching_its_own(shop):
    from django.core.cache import cache

    from inventory.phone_catalog_seed import top_up_phone_catalog

    user, business, location, client = shop
    mine = PhoneProductCatalog.objects.create(business=business, brand="TECNO", model_name="SPARK 40",
                                              ram_gb=4, rom_gb=128, variant_label="4+128",
                                              default_selling_price=Decimal("310000"), is_active=False)
    from inventory.phone_catalog_seed import topup_cache_key

    cache.delete(topup_cache_key(business))
    added = top_up_phone_catalog(business)
    assert added > 50
    mine.refresh_from_db()
    assert mine.is_active is False and mine.default_selling_price == Decimal("310000")
    assert PhoneProductCatalog.objects.filter(business=business, brand="OPPO").exists()
    assert top_up_phone_catalog(business) == 0  # once a day
