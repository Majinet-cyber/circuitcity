"""The marketplace follows the inventory: a sold, archived or foreign stock item
cannot be browsed or ordered, and a rolled-back sale puts its listing back."""
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from inventory.models import InventoryItem, Location, Product
from inventory.models_marketplace import ListingStatus, MarketplaceListing
from inventory.views_marketplace import public_listings
from tenants.models import Business

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _shop(slug):
    b = Business.objects.create(name=f"Shop {slug}", slug=slug, business_kind="phones")
    Business.objects.filter(pk=b.pk).update(status="ACTIVE")
    b.refresh_from_db()
    loc = Location.objects.filter(business=b).first() or Location.objects.create(business=b, name="Main")
    return b, loc


def _item(biz, loc, imei):
    product, _ = Product.objects.get_or_create(brand="TECNO", model="Spark 40", variant="4+128")
    return InventoryItem.objects.create(business=biz, product=product, imei=imei, current_location=loc,
                                        order_price=Decimal("400000"), selling_price=Decimal("500000"))


def _listing(biz, item, title="Tecno Spark 40"):
    return MarketplaceListing.objects.create(business=biz, title=title, price=Decimal("500000"),
                                             status=ListingStatus.LIVE, inventory_item=item)


def test_sold_item_leaves_the_marketplace_and_rollback_brings_it_back(client):
    biz, loc = _shop("sync-shop")
    item = _item(biz, loc, "352099001761501")
    listing = _listing(biz, item)
    page = reverse("marketplace:listing", args=[biz.slug, listing.listing_slug])
    assert listing in public_listings()
    assert client.get(page).status_code == 200

    item.status = "SOLD"
    item.sold_at = timezone.now()
    item.save()
    listing.refresh_from_db()
    assert listing.status == ListingStatus.SOLD               # the merchant sees it as sold
    assert listing not in public_listings()
    assert client.get(page).status_code == 404
    assert client.get(reverse("marketplace:checkout", args=[biz.slug, listing.listing_slug])).status_code == 404

    item = InventoryItem.objects.get(pk=item.pk)              # a rolled-back sale
    item.status = "IN_STOCK"
    item.sold_at = None
    item.save()
    listing.refresh_from_db()
    assert listing.status == ListingStatus.LIVE
    assert listing in public_listings()


def test_sold_by_bulk_update_is_still_hidden():
    """Code that marks items sold with .update() skips signals; the public query still checks stock."""
    biz, loc = _shop("bulk-shop")
    item = _item(biz, loc, "352099001761502")
    listing = _listing(biz, item)
    InventoryItem.objects.filter(pk=item.pk).update(status="SOLD")
    assert listing not in public_listings()


def test_archived_item_is_hidden():
    biz, loc = _shop("arch-shop")
    item = _item(biz, loc, "352099001761503")
    listing = _listing(biz, item)
    InventoryItem.objects.filter(pk=item.pk).update(archived_at=timezone.now())
    assert listing not in public_listings()


def test_listing_linked_to_another_business_item_is_hidden():
    mine, _ = _shop("mine-shop")
    other, other_loc = _shop("other-shop")
    foreign = _item(other, other_loc, "352099001761504")
    listing = _listing(mine, foreign)
    assert listing not in public_listings()


def test_hand_marked_sold_listing_stays_sold_on_stock_edits():
    biz, loc = _shop("hand-shop")
    item = _item(biz, loc, "352099001761505")
    listing = _listing(biz, item)
    MarketplaceListing.objects.filter(pk=listing.pk).update(status=ListingStatus.SOLD)
    item.selling_price = Decimal("480000")
    item.save()
    listing.refresh_from_db()
    assert listing.status == ListingStatus.SOLD


def test_listing_without_stock_link_is_unaffected():
    biz, _ = _shop("plain-shop")
    listing = MarketplaceListing.objects.create(business=biz, title="Repair service", price=Decimal("5000"),
                                                status=ListingStatus.LIVE)
    assert listing in public_listings()


def test_featured_shops_count_only_public_listings(client):
    biz, loc = _shop("count-shop")
    _listing(biz, _item(biz, loc, "352099001761506"), title="Phone A")
    sold = _item(biz, loc, "352099001761507")
    _listing(biz, sold, title="Phone B")
    InventoryItem.objects.filter(pk=sold.pk).update(status="SOLD")
    featured = list(client.get(reverse("marketplace:home")).context["featured_businesses"])
    assert [(b.pk, b.listing_count) for b in featured] == [(biz.pk, 1)]
