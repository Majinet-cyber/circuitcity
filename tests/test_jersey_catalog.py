"""Jersey catalog in clothing Stock In: team list, jersey-only focus, pictures."""
import json

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def _cats(resp):
    return [c[0] for c in resp.context["categories"]]


def test_jersey_subtypes_include_teams(shop):
    c, _ = shop
    r = c.get(reverse("verticals:clothing_scan_in"))
    assert r.status_code == 200
    subtypes = json.loads(r.context["subtypes_json"])
    assert "Football Jersey" in subtypes["jersey"]
    assert "Chelsea" in subtypes["jersey"] and "Nyasa Big Bullets" in subtypes["jersey"]


def test_all_categories_by_default(shop):
    c, _ = shop
    cats = _cats(c.get(reverse("verticals:clothing_scan_in")))
    assert "dress" in cats and "bedsheet" in cats


def _profile(business, acts):
    from capabilities.models import BusinessProfile

    BusinessProfile.objects.update_or_create(business=business, defaults={"activities": acts})
    business.refresh_from_db()


def test_jersey_only_shop_sees_sportswear(shop, settings):
    settings.EMAJINET_MAKE_IT_YOURS = True
    c, business = shop
    _profile(business, ["jerseys"])
    cats = _cats(c.get(reverse("verticals:clothing_scan_in")))
    assert "jersey" in cats and "cap" in cats
    assert "dress" not in cats and "bedsheet" not in cats


def test_jersey_focus_keeps_stocked_categories(shop, settings):
    from inventory.models import MerchProduct

    settings.EMAJINET_MAKE_IT_YOURS = True
    c, business = shop
    MerchProduct.objects.create(business=business, kind=BusinessKind.CLOTHING, name="Old dress", category="dress",
                                quantity_in_stock=2, is_active=True)
    _profile(business, ["jerseys"])
    cats = _cats(c.get(reverse("verticals:clothing_scan_in")))
    assert "dress" in cats


def test_focus_off_without_flag_or_with_clothing(shop, settings):
    c, business = shop
    _profile(business, ["jerseys"])
    settings.EMAJINET_MAKE_IT_YOURS = False
    assert "dress" in _cats(c.get(reverse("verticals:clothing_scan_in")))
    settings.EMAJINET_MAKE_IT_YOURS = True
    _profile(business, ["clothing", "jerseys"])
    assert "dress" in _cats(c.get(reverse("verticals:clothing_scan_in")))


def test_stock_in_jersey_and_picture(shop):
    from inventory.models import MerchProduct

    c, business = shop
    r = c.post(reverse("verticals:clothing_scan_in"), {
        "category": "jersey", "item_subtype": "Chelsea", "size": "M", "color": "Home", "quantity": 3,
        "cost_price": "15000", "selling_price": "25000", "has_barcode": "no"})
    assert r.status_code in (200, 302)
    p = MerchProduct.objects.get(business=business, category="jersey")
    assert "Chelsea" in p.name
    r = c.get(reverse("verticals:clothing_scan_in"))
    assert b"img/assets/jerseys/chelsea.svg" in r.content
