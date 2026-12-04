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
