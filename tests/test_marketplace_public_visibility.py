"""HQ takedowns and suspended businesses must disappear from every public
marketplace surface, not just the home page."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.models_marketplace import ListingStatus, MarketplaceListing
from inventory.services.marketplace_checkout import can_checkout_listing
from inventory.services.marketplace_leads import contact_redirect_url
from tenants.models import Business

pytestmark = pytest.mark.django_db


def _biz(slug, status="ACTIVE"):
    b = Business.objects.create(name=f"Shop {slug}", slug=slug, business_kind="phones")
    if b.status != status:
        Business.objects.filter(pk=b.pk).update(status=status)
        b.refresh_from_db()
    return b


def _listing(biz, title, **kw):
    kw.setdefault("status", ListingStatus.LIVE)
    kw.setdefault("price", Decimal("1000"))
    return MarketplaceListing.objects.create(business=biz, title=title, **kw)


def test_hidden_listing_gone_from_business_page_detail_checkout(client):
    biz = _biz("vis-shop")
    shown = _listing(biz, "Shown Phone")
    hidden = _listing(biz, "Hidden Phone", is_visible_publicly=False)

    page = client.get(reverse("marketplace:business", args=[biz.slug])).content.decode()
    assert "Shown Phone" in page and "Hidden Phone" not in page

    assert client.get(reverse("marketplace:listing", args=[biz.slug, shown.listing_slug])).status_code == 200
    assert client.get(reverse("marketplace:listing", args=[biz.slug, hidden.listing_slug])).status_code == 404
    assert client.get(reverse("marketplace:checkout", args=[biz.slug, hidden.listing_slug])).status_code == 404
    assert not can_checkout_listing(hidden)
    assert can_checkout_listing(shown)


def test_suspended_business_listings_not_on_home(client):
    _listing(_biz("live-shop"), "Active Shop Item")
    _listing(_biz("gone-shop", status="SUSPENDED"), "Suspended Shop Item")
    page = client.get(reverse("marketplace:home")).content.decode()
    assert "Active Shop Item" in page
    assert "Suspended Shop Item" not in page


def test_enquiry_on_hidden_listing_404_and_no_offsite_redirect(client):
    biz = _biz("enq-shop")
    hidden = _listing(biz, "Hidden", is_visible_publicly=False)
    live = _listing(biz, "Live")
    url = reverse("inventory:submit_enquiry", args=[hidden.pk]) if _has("inventory:submit_enquiry") else None
    if url:
        assert client.post(url, {"email": "a@b.co"}).status_code == 404
        r = client.post(reverse("inventory:submit_enquiry", args=[live.pk]),
                        {"email": "a@b.co"}, HTTP_REFERER="https://evil.example/x")
        assert r.status_code == 302 and "evil.example" not in r["Location"]


def test_mailto_subject_is_encoded():
    biz = Business(name="S", slug="s")
    listing = MarketplaceListing(business=biz, title="Tom & Jerry", contact_email="s@x.co", listing_slug="t")
    url = contact_redirect_url(listing, "email")
    assert "&" not in url.split("?", 1)[1]


def _has(name):
    from django.urls import NoReverseMatch
    try:
        reverse(name, args=[1])
        return True
    except NoReverseMatch:
        return False
