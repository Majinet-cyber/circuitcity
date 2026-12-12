"""Milestone 2: merchant-aware registration through the real signup wizard.

Each case creates a business through /accounts/signup/manager/ (steps 1-3) with
EMAJINET_ONBOARDING_V2 on, then checks: only chosen activities are on, no
products or stock were created, the merchant lands on a dashboard.
"""
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from capabilities.models import BusinessProfile
from capabilities.resolver import resolve_capabilities
from tenants.models import Business

PW = "x9Kf!m2Pz#7Qw@vL"


@pytest.fixture
def v2(db, settings):
    from django.contrib.auth.models import Group

    Group.objects.get_or_create(name="Manager")
    settings.EMAJINET_ONBOARDING_V2 = True


def _signup(client, kind, *, describe="", activities=(), custom="", revenue=(), stock=""):
    url = reverse("accounts:signup_manager")
    email = f"m2-{uuid.uuid4().hex[:8]}@test.local"
    client.post(url, {"step": 1, "action": "next", "email": email, "full_name": "M2 Owner",
                      "password1": PW, "password2": PW})
    page = client.get(f"{url}?step=2").content.decode()
    assert 'data-testid="signup-activities"' in page and 'data-testid="signup-stock"' in page
    client.post(url, {"step": 2, "action": "next", "business_name": f"M2 {uuid.uuid4().hex[:6]}",
                      "business_kind": kind, "subdomain": "", "business_description": describe,
                      "activities": list(activities), "custom_offerings": custom,
                      "revenue_models": list(revenue), "keeps_stock": stock})
    done = client.post(url, {"step": 3, "action": "create", "agree": "on"}, follow=True)
    user = get_user_model().objects.get(email__iexact=email)
    biz = Business.objects.get(created_by=user)
    return biz, done


def _no_stock_created(biz):
    from inventory.models import InventoryItem, MerchProduct
    from inventory.models_mixed_retail import RetailProduct

    assert not RetailProduct.objects.filter(business=biz).exists()
    assert not InventoryItem.objects.filter(business=biz).exists()
    assert not MerchProduct.objects.filter(business=biz, quantity_in_stock__gt=0).exists()


def _depts(biz):
    from inventory.mixed_retail_seed import get_departments_for_business

    return {d.slug for d in get_departments_for_business(biz)}


def test_neutral_general_store_has_zero_departments(client, v2):
    biz, done = _signup(client, "mixed_retail")
    assert done.status_code == 200 and "dashboard" in done.request["PATH_INFO"]
    assert _depts(biz) == set()
    _no_stock_created(biz)
    # Can still create a custom product with no department.
    assert client.get(reverse("mixed_retail:product_add")).status_code == 200


def test_hardware_only(client, v2):
    biz, done = _signup(client, "hardware", activities=["hardware"], stock="yes")
    assert done.request["PATH_INFO"] == reverse("mixed_retail:dashboard")
    assert _depts(biz) == {"hardware-tools"}
    _no_stock_created(biz)
    assert "IMEI" not in client.get("/inventory/products/", follow=True).content.decode()


def test_stationery_without_barcodes(client, v2):
    biz, _ = _signup(client, "mixed_retail", activities=["stationery"], stock="yes")
    assert _depts(biz) == {"office-stationery"}
    assert BusinessProfile.objects.get(business=biz).activities == ["stationery"]
    _no_stock_created(biz)


def test_jersey_only(client, v2):
    biz, _ = _signup(client, "mixed_retail", describe="I sell football jerseys", activities=["jerseys"])
    assert _depts(biz) == {"sports-fitness"}
    assert "electronics" not in _depts(biz) and "clothing-fashion" not in _depts(biz)
    _no_stock_created(biz)


def test_consultancy_without_inventory(client, v2):
    biz, done = _signup(client, "consultancy", activities=["consultancy"], revenue=["consultancy", "hourly"],
                        stock="no")
    caps = resolve_capabilities(biz)
    assert "inventory" not in caps.enabled
    prof = BusinessProfile.objects.get(business=biz)
    assert prof.capability_overrides == {"inventory": False}
    assert prof.revenue_models == ["consultancy", "hourly"]
    assert "dashboard" in done.request["PATH_INFO"]


def test_mixed_retail_and_service(client, v2):
    biz, _ = _signup(client, "mixed_retail", activities=["stationery", "repairs"], revenue=["stocked_products", "labour"])
    assert _depts(biz) == {"office-stationery", "services-non-stock"}
    assert set(BusinessProfile.objects.get(business=biz).activities) == {"stationery", "repairs"}
    _no_stock_created(biz)


def test_custom_other_business(client, v2):
    biz, done = _signup(client, "mixed_retail", custom="handmade baskets, mats")
    prof = BusinessProfile.objects.get(business=biz)
    assert prof.custom_offerings == ["handmade baskets", "mats"]
    assert _depts(biz) == set()
    assert done.status_code == 200
    _no_stock_created(biz)


def test_unknown_keys_are_ignored(client, v2):
    biz, _ = _signup(client, "mixed_retail", activities=["not-a-thing", "stationery"], revenue=["bogus"])
    prof = BusinessProfile.objects.get(business=biz)
    assert prof.activities == ["stationery"] and prof.revenue_models == []


def test_existing_businesses_are_not_sent_through_onboarding(client, v2):
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, biz, loc = bootstrap_business_with_user("liquor", role="MANAGER")
    c = setup_authenticated_client(user, biz, loc)
    r = c.get("/dashboard/", follow=True)
    assert "signup" not in r.request["PATH_INFO"]
    assert not BusinessProfile.objects.filter(business=biz).exists()


def test_recommend_api_uses_ticks_and_stock(client, v2):
    j = client.get(reverse("capabilities:recommend"), {"acts": "consultancy", "stock": "no"}).json()
    assert j["home_kind"] == "consultancy" and j["stock_tools"] is False
    j = client.get(reverse("capabilities:recommend"), {"acts": "stationery,clothing"}).json()
    assert j["home_kind"] == "mixed_retail"
