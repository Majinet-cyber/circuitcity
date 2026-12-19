"""Public product pages show specifications, never the merchant's costs, margins or internal ids."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.models_marketplace import ListingStatus, MarketplaceListing
from tenants.models import Business

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def test_listing_page_hides_costs_margins_and_internal_ids(client):
    b = Business.objects.create(name="Green Farm", slug="green-farm", business_kind="farm")
    Business.objects.filter(pk=b.pk).update(status="ACTIVE")
    listing = MarketplaceListing.objects.create(
        business=b, title="Boer goats", price=Decimal("150000"), status=ListingStatus.LIVE,
        vertical_metadata={"breed": "Boer", "quantity": "12", "cost_per_head_mwk": "98765",
                           "margin_band": "high-margin", "stock_ref": "INT-7731", "source_id": "4455",
                           "supplier_price": "11111"},
    )
    html = client.get(reverse("marketplace:listing", args=[b.slug, listing.listing_slug])).content.decode()
    assert "Boer" in html and "Quantity" in html
    for secret in ("98765", "high-margin", "INT-7731", "4455", "11111", "Cost per head", "Margin band"):
        assert secret not in html, secret
