"""Hardware Scan In saves stock (it used to re-render without saving)."""
import pytest
from django.test import Client

from inventory.business_kinds import BusinessKind
from inventory.models import InventoryItem, Product
from tests.critical.conftest import bootstrap_business_with_user


@pytest.fixture
def hw(db):
    user, biz, loc = bootstrap_business_with_user(BusinessKind.HARDWARE, role="MANAGER")
    product = Product.objects.create(business=biz, name="Bosch drill")
    # These legacy scan pages serve hardware businesses that already hold legacy
    # stock; new hardware businesses use the shared store (tenants/services/engine.py).
    from inventory.models import MerchProduct

    MerchProduct.objects.create(business=biz, name="Legacy nails", kind=BusinessKind.HARDWARE, is_active=True)
    c = Client()
    c.force_login(user)
    s = c.session
    s["active_business_id"] = biz.id
    s.save()
    return c, biz, loc, product


def test_page_offers_a_product_picker(hw):
    c, biz, loc, product = hw
    body = c.get("/inventory/scan-in/", follow=True).content.decode()
    assert 'name="product"' in body
    assert "Bosch drill" in body


def test_stock_in_saves_the_item(hw):
    c, biz, loc, product = hw
    c.post("/inventory/scan-in/", {"imei": "356789012345671", "product": product.pk, "location": loc.pk,
                                   "order_price": "60000", "received_at": "2026-12-11"}, follow=True)
    item = InventoryItem.objects.get(business=biz, imei="356789012345671")
    assert item.product_id == product.pk
    assert str(item.order_price) in ("60000", "60000.00")


def test_same_code_is_not_stocked_twice(hw):
    c, biz, loc, product = hw
    data = {"imei": "356789012345672", "product": product.pk, "location": loc.pk,
            "order_price": "60000", "received_at": "2026-12-11"}
    c.post("/inventory/scan-in/", data, follow=True)
    c.post("/inventory/scan-in/", data, follow=True)
    assert InventoryItem.objects.filter(business=biz, imei="356789012345672").count() == 1


# --- Barcode / SKU for goods without an IMEI (Dec 2026) ---------------------

def _stock(c, loc, product, code, qty=None):
    data = {"imei": code, "product": product.pk, "location": loc.pk, "order_price": "60000",
            "received_at": "2026-12-11"}
    if qty is not None:
        data["quantity"] = str(qty)
    return c.post("/inventory/scan-in/", data, follow=True)


def test_barcode_stocks_several_units(hw):
    c, biz, loc, product = hw
    _stock(c, loc, product, "BOSCH-GSB-500", qty=3)
    units = InventoryItem.objects.filter(business=biz, sku="BOSCH-GSB-500")
    assert units.count() == 3
    assert all(u.imei is None and u.product_id == product.pk and u.status == "IN_STOCK" for u in units)


def test_short_numeric_barcode_is_a_code_not_an_imei(hw):
    c, biz, loc, product = hw
    _stock(c, loc, product, "6001234567890")  # EAN-13
    assert InventoryItem.objects.filter(business=biz, sku="6001234567890").count() == 1


def test_quantity_is_ignored_for_an_imei(hw):
    c, biz, loc, product = hw
    _stock(c, loc, product, "356789012345673", qty=5)
    assert InventoryItem.objects.filter(business=biz, imei="356789012345673").count() == 1


def test_invalid_code_is_refused(hw):
    c, biz, loc, product = hw
    _stock(c, loc, product, "x!")
    assert not InventoryItem.objects.filter(business=biz).exists()


def test_selling_a_barcode_takes_one_unit_and_matches_exactly(hw):
    import json

    c, biz, loc, product = hw
    _stock(c, loc, product, "DRILL-500", qty=2)
    _stock(c, loc, product, "DRILL-5000", qty=1)
    r = c.post("/inventory/api/mark-sold/", data=json.dumps({"code": "DRILL-500", "price": "90000"}),
               content_type="application/json")
    assert r.status_code == 200, r.content
    assert InventoryItem.objects.filter(business=biz, sku="DRILL-500", status="IN_STOCK").count() == 1
    assert InventoryItem.objects.filter(business=biz, sku="DRILL-5000", status="IN_STOCK").count() == 1
    from sales.models import Sale

    assert Sale.objects.filter(item__sku="DRILL-500").count() == 1


def test_unknown_barcode_does_not_partially_match(hw):
    import json

    c, biz, loc, product = hw
    _stock(c, loc, product, "DRILL-5000", qty=1)
    r = c.post("/inventory/api/mark-sold/", data=json.dumps({"code": "DRILL-500", "price": "90000"}),
               content_type="application/json")
    assert r.status_code == 400
    assert InventoryItem.objects.get(business=biz, sku="DRILL-5000").status == "IN_STOCK"


def test_hardware_pages_are_in_code_mode(hw):
    c, *_ = hw
    scan_in = c.get("/inventory/scan-in/", follow=True).content.decode()
    assert "const CODE_MODE = true" in scan_in and 'name="quantity"' in scan_in
    sell = c.get("/inventory/scan-sold/", follow=True).content.decode()
    assert "const CODE_MODE = true" in sell


def test_phones_still_require_an_imei(db):
    from tests.critical.conftest import bootstrap_business_with_user
    from inventory.forms import ScanInForm

    form = ScanInForm({"imei": "BOSCH-GSB-500"})
    form.is_valid()
    assert "imei" in form.errors  # allow_code is off by default (phones)
