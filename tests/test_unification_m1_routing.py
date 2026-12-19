"""Unification mandate milestone 1: one authoritative engine decision.

- A new Hardware business runs on the shared store engine: no IMEI stock list,
  no scan-sold, no phone sidebar.
- A Hardware business with legacy records keeps its screens (nothing moved).
- Phones keep serialised-device screens.
- A new General Store starts with zero departments, and a department the
  merchant switched off is never switched back on.
"""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from tenants.services import engine

pytestmark = pytest.mark.django_db


def _client(kind):
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(kind, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def _fresh(business):
    return type(business).objects.get(pk=business.pk)


def test_new_hardware_uses_shared_store_everywhere():
    client, biz = _client(BusinessKind.HARDWARE)
    assert engine.engine_kind(biz) == "mixed_retail"

    for legacy, shared in (("/inventory/scan-sold/", "mixed_retail:sell"),
                           ("/inventory/products/", "mixed_retail:products"),
                           ("/inventory/scan-in/", "mixed_retail:stock_in"),
                           (reverse("cement:dashboard"), "mixed_retail:dashboard")):
        r = client.get(legacy)
        assert r.status_code == 302 and r["Location"].startswith(reverse(shared)), legacy

    html = client.get(reverse("mixed_retail:dashboard")).content.decode()
    assert "Scan IMEI" not in html and "/inventory/scan-sold/" not in html
    assert reverse("mixed_retail:sell") in html

    # The shared Sell page asks for a serial only for products that need one;
    # none of the legacy phone controls appear.
    sell = client.get(reverse("mixed_retail:sell")).content.decode()
    for legacy in ("Check IMEI", "Mark item as SOLD", "15-digit", "Scan IMEI"):
        assert legacy not in sell, legacy


def test_hardware_starts_with_its_own_departments_only():
    from inventory.mixed_retail_seed import ensure_mixed_retail_defaults, get_departments_for_business

    _, biz = _client(BusinessKind.HARDWARE)
    ensure_mixed_retail_defaults(biz)
    slugs = {d.slug for d in get_departments_for_business(biz)}
    assert slugs == {"hardware-tools", "building-materials"}


def test_hardware_with_legacy_records_keeps_its_screens():
    from inventory.models import MerchProduct

    client, biz = _client(BusinessKind.HARDWARE)
    MerchProduct.objects.create(business=biz, name="Cement 50kg", kind=BusinessKind.CEMENT,
                                cost_price=Decimal("10"), selling_price=Decimal("12"),
                                quantity_in_stock=5, is_active=True)
    biz = _fresh(biz)
    assert engine.engine_kind(biz) == "hardware"
    r = client.get(reverse("cement:dashboard"))
    assert r.status_code == 200


def test_phones_keep_device_screens():
    client, biz = _client(BusinessKind.PHONES)
    assert engine.engine_kind(biz) == "phones"
    r = client.get("/inventory/scan-sold/")
    assert not (r.status_code == 302 and "/mixed-retail/" in r.get("Location", ""))


def test_general_store_starts_neutral_and_respects_switched_off():
    from inventory.mixed_retail_seed import ensure_mixed_retail_defaults, get_departments_for_business
    from inventory.models_mixed_retail import RetailBusinessDepartment

    client, biz = _client(BusinessKind.MIXED_RETAIL)
    ensure_mixed_retail_defaults(biz)
    assert get_departments_for_business(biz) == []
    assert client.get(reverse("mixed_retail:dashboard")).status_code == 200

    # Merchant switches Clothing on, then off: opening Departments must not undo it.
    row = RetailBusinessDepartment.objects.get(business=biz, department__slug="clothing-fashion")
    row.is_enabled = True
    row.save()
    row.is_enabled = False
    row.save()
    client.get(reverse("mixed_retail:departments"))
    ensure_mixed_retail_defaults(biz)
    assert not RetailBusinessDepartment.objects.get(pk=row.pk).is_enabled
    assert get_departments_for_business(biz) == []


def test_blank_kind_is_not_phones():
    assert engine.engine_kind(None) == ""

    class B:
        pk = 0
        business_kind = ""
    assert engine.engine_kind(B()) == ""


def test_consultancy_has_no_stock_or_scanning():
    client, biz = _client(BusinessKind.CONSULTANCY)
    r = client.get(reverse("consultancy:dashboard"))
    assert r.status_code == 200
    html = r.content.decode()
    nav = html[html.find("<aside"):html.find("</aside>")] if "<aside" in html else html
    for word in ("Stock In", "Scan IN", "Scan IMEI", "IMEI", "/inventory/scan-in/", "/inventory/scan-sold/"):
        assert word not in nav, word
    assert "IMEI" not in html


def test_blank_kind_analytics_are_generic_not_phones():
    class B:
        pk = 0
        business_kind = None
    assert engine.analytics_kind(B()) == "generic"
