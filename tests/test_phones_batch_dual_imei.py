"""
Phone stock-in batches and dual-SIM devices.

- One physical phone with two IMEIs is ONE stock unit.
- A batch of phones of one model is saved all-or-nothing.
- Check digits, repeats inside a batch and devices already in stock are refused.
- A phone can be sold by either IMEI, and only once.
"""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory import imei as imei_lib
from inventory.models import InventoryItem

from tests.test_phones_scan_gamified import (  # noqa: F401  (fixtures)
    location, manager_user, other_business, phones_business, set_active_business, tecno_phone,
)

pytestmark = pytest.mark.django_db

A1, A2 = "490154203237518", "356938035643809"   # valid check digits
B1 = "352099001761481"
C1 = "359305071038723"


def _luhn_complete(prefix14):
    for d in "0123456789":
        if imei_lib.luhn_ok(prefix14 + d):
            return prefix14 + d


def test_parser_splits_dual_imei_label_into_one_device():
    line = imei_lib.parse_device_line(f"IMEI1: {A1}  IMEI2: {A2}")
    assert (line.imei1, line.imei2, line.errors) == (A1, A2, [])
    # Two IMEIs run together as 30 digits (common on box barcodes)
    line = imei_lib.parse_device_line(A1 + A2)
    assert (line.imei1, line.imei2) == (A1, A2)


def test_parser_flags_check_digit_and_batch_repeats():
    bad = A1[:-1] + str((int(A1[-1]) + 1) % 10)
    lines = imei_lib.parse_batch(f"{A1}\n{bad}\n{A1}\n1234")
    assert lines[0].ok
    assert "check digit" in lines[1].errors[0]
    assert "already on line 1" in lines[2].errors[0]
    assert "4 digits" in lines[3].errors[0]
    assert imei_lib.parse_batch(bad, allow_bad_checksum=True)[0].ok


def _post(client, business, catalog, **data):
    set_active_business(client, business)
    payload = {"brand": "tecno", "catalog_product_id": str(catalog.id), **data}
    return client.post(reverse("inventory:phone_scan_in"), payload, follow=True)


def test_batch_stock_in_creates_one_unit_per_phone(client, manager_user, phones_business, location, tecno_phone):
    client.force_login(manager_user)
    _post(client, phones_business, tecno_phone, imeis=f"{A1} {A2}\n{B1}\n{C1}",
          order_price="400,000", selling_price="520000")
    items = InventoryItem.objects.filter(business=phones_business).order_by("imei")
    assert items.count() == 3  # dual-SIM phone counted once
    dual = items.get(imei=A1)
    assert dual.imei2 == A2
    assert all(i.order_price == Decimal("400000") for i in items)
    tecno_phone.refresh_from_db()
    assert tecno_phone.default_selling_price == Decimal("520000")


def test_batch_is_all_or_nothing(client, manager_user, phones_business, location, tecno_phone):
    client.force_login(manager_user)
    InventoryItem.objects.create(business=phones_business, imei=B1, product=_product(tecno_phone),
                                 current_location=location, status="IN_STOCK")
    r = _post(client, phones_business, tecno_phone, imeis=f"{A1}\n{B1}\n{C1}")
    assert "Nothing was saved" in r.content.decode()
    assert not InventoryItem.objects.filter(imei__in=[A1, C1]).exists()
    # What the merchant scanned is kept for correction
    assert A1 in r.content.decode()


def test_second_imei_of_stocked_phone_is_not_a_new_phone(client, manager_user, phones_business, location, tecno_phone):
    client.force_login(manager_user)
    _post(client, phones_business, tecno_phone, imei=A1, imei2=A2)
    assert InventoryItem.objects.filter(business=phones_business).count() == 1
    r = _post(client, phones_business, tecno_phone, imei=A2)
    assert "already in your stock" in r.content.decode()
    assert InventoryItem.objects.filter(business=phones_business).count() == 1


def test_batch_refuses_bad_check_digit_unless_confirmed(client, manager_user, phones_business, location, tecno_phone):
    client.force_login(manager_user)
    bad = A1[:-1] + str((int(A1[-1]) + 1) % 10)
    _post(client, phones_business, tecno_phone, imeis=bad)
    assert not InventoryItem.objects.filter(imei=bad).exists()
    _post(client, phones_business, tecno_phone, imeis=bad, allow_bad_checksum="1")
    assert InventoryItem.objects.filter(imei=bad).exists()


def test_sell_by_second_imei_and_never_twice(client, manager_user, phones_business, location, tecno_phone):
    client.force_login(manager_user)
    _post(client, phones_business, tecno_phone, imei=A1, imei2=A2, order_price="400000")
    url = reverse("inventory:phone_scan_sell")
    data = {"brand": "tecno", "imei": A2, "selling_price": "550000", "payment_method": "CASH"}
    client.post(url, data, follow=True)
    item = InventoryItem.all_objects.get(imei=A1) if hasattr(InventoryItem, "all_objects") else InventoryItem.objects.get(imei=A1)
    assert item.status == "SOLD"
    r = client.post(url, data, follow=True)
    assert "already sold" in r.content.decode()


def _product(catalog):
    from inventory.models import Product
    p, _ = Product.objects.get_or_create(brand=catalog.brand, model=catalog.model_name, variant=catalog.variant_label,
                                         defaults={"code": "T-S40", "name": catalog.display_name})
    return p
