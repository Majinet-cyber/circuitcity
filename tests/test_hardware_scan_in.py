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
