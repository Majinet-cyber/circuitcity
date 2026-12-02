"""
Phones: a returned device can be sold again; a device can never have two
active sales. (Previously Sale.item was one-to-one, so a phone returned to
stock could never be sold again: IntegrityError on resale.)
"""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models import InventoryItem, Product
from inventory.services.sales import mark_item_sold
from sales.models import RollbackReason, Sale
from sales.services.rollback import RollbackService
from tests.critical.conftest import bootstrap_business_with_user

pytestmark = pytest.mark.critical


@pytest.fixture
def phone(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    product = Product.objects.create(business=business, name="Tecno Spark 20")
    item = InventoryItem.objects.create(
        business=business, product=product, current_location=location, imei="356789012345678",
        order_price=Decimal("150000"), status="IN_STOCK",
    )
    return user, business, location, item


def _return(sale, user, business):
    return RollbackService.rollback_sale(sale, user, business, reason=RollbackReason.RETURNED, return_to_stock=True)


def test_returned_phone_can_be_resold_and_history_is_kept(phone):
    user, business, location, item = phone
    mark_item_sold(code=item.imei, price=Decimal("200000"), location_id=location.id, user=user)
    first = Sale.objects.get(item=item)
    _return(first, user, business)
    item.refresh_from_db()
    assert item.status == "IN_STOCK"

    mark_item_sold(code=item.imei, price=Decimal("190000"), location_id=location.id, user=user)
    history = list(Sale.objects.filter(item=item).order_by("created_at", "pk"))
    assert [s.price for s in history] == [Decimal("200000.00"), Decimal("190000.00")]
    assert history[0].is_rolled_back and not history[1].is_rolled_back
    assert history[0].rollbacks.count() == 1
    assert item.sale == history[1]  # current sale
    item.refresh_from_db()
    assert item.status == "SOLD"

    # Only the active sale counts as revenue
    active = Sale.objects.filter(item__business=business, is_rolled_back=False)
    assert sum(s.price for s in active) == Decimal("190000.00")


def test_cannot_sell_a_device_twice(phone):
    user, business, location, item = phone
    mark_item_sold(code=item.imei, price=Decimal("200000"), location_id=location.id, user=user)
    with pytest.raises(ValidationError):
        mark_item_sold(code=item.imei, price=Decimal("200000"), location_id=location.id, user=user)
    assert Sale.objects.filter(item=item).count() == 1


def test_database_rejects_two_active_sales(phone):
    user, business, location, item = phone
    Sale.objects.create(item=item, location=location, sold_at=timezone.localdate(), price=Decimal("1"))
    with pytest.raises(IntegrityError), transaction.atomic():
        Sale.objects.create(item=item, location=location, sold_at=timezone.localdate(), price=Decimal("1"))


def test_item_sale_accessor_compatibility(phone):
    user, business, location, item = phone
    assert not hasattr(item, "sale")
    with pytest.raises(Sale.DoesNotExist):
        item.sale
    mark_item_sold(code=item.imei, price=Decimal("200000"), location_id=location.id, user=user)
    assert item.sale.price == Decimal("200000.00")
