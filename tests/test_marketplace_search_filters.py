"""Marketplace discovery: word-order-free search, price range, area and sort."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.models_marketplace import ListingStatus, MarketplaceListing
from tenants.models import Business

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop():
    b = Business.objects.create(name="Kanjedza Phones", slug="kanjedza", business_kind="phones")
    Business.objects.filter(pk=b.pk).update(status="ACTIVE")
    for title, price, where in (("Tecno Spark 40 4+128", "350000", "Lilongwe"),
                                ("Infinix Hot 50", "420000", "Blantyre"),
                                ("Oraimo Powerbank 20000mAh", "45000", "Lilongwe")):
        MarketplaceListing.objects.create(business=b, title=title, price=Decimal(price),
                                          location_text=where, status=ListingStatus.LIVE)
    return b


def _titles(client, **params):
    r = client.get(reverse("marketplace:home"), params)
    assert r.status_code == 200
    return [l.title for l in r.context["page_obj"]]


def test_words_in_any_order(client, shop):
    assert _titles(client, q="spark tecno") == ["Tecno Spark 40 4+128"]


def test_search_by_merchant(client, shop):
    assert len(_titles(client, q="kanjedza")) == 3


def test_price_range_and_sort(client, shop):
    assert _titles(client, min_price="100000", max_price="400000") == ["Tecno Spark 40 4+128"]
    assert _titles(client, sort="price_low")[0] == "Oraimo Powerbank 20000mAh"
    assert _titles(client, sort="price_high")[0] == "Infinix Hot 50"


def test_area_filter(client, shop):
    assert set(_titles(client, location="lilongwe")) == {"Tecno Spark 40 4+128", "Oraimo Powerbank 20000mAh"}


def test_bad_inputs_are_ignored(client, shop):
    assert len(_titles(client, min_price="abc", max_price="-5", sort="drop table")) == 3


def test_empty_filter_result_says_so(client, shop):
    html = client.get(reverse("marketplace:home"), {"min_price": "9999999"}).content.decode()
    assert "Nothing matches those filters" in html


def test_page_links_keep_filters_encoded(client, shop):
    for i in range(30):
        MarketplaceListing.objects.create(business=shop, title=f"Case {i}", price=Decimal("1000"),
                                          status=ListingStatus.LIVE)
    html = client.get(reverse("marketplace:home"), {"q": "case", "sort": "price_low"}).content.decode()
    assert "?page=2&amp;q=case&amp;sort=price_low" in html
    for i in range(30):
        MarketplaceListing.objects.create(business=shop, title=f"Tom & Co case {i}", price=Decimal("1000"),
                                          status=ListingStatus.LIVE)
    html = client.get(reverse("marketplace:home"), {"q": "tom & co"}).content.decode()
    assert "?page=2&amp;q=tom+%26+co" in html  # the "&" in the search stays encoded
