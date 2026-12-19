"""Farm audit (owner brief 2026-12-18, phase 1): one regression test per confirmed bug."""
import re

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]

# Bug: every farm page showed "Dashboard" as its header (base.html default).
PAGES = {
    "farm_dashboard": "Farm", "farm_sales": "Sales", "farm_sales_crops": "Crop sales",
    "farm_sales_livestock": "Livestock sales", "farm_sales_record": "Record sale", "farm_expenses": "Expenses",
    "farm_expenses_record": "Record expense", "farm_assets": "Assets", "farm_locations": "Fields and locations",
    "farm_ledger_list": "Ledger", "farm_livestock_list": "Livestock", "farm_livestock_create": "New livestock batch",
    "farm_egg_tracking": "Eggs", "farm_egg_record": "Record eggs", "farm_business_health": "Farm health",
    "farm_crops_list": "Crops", "farm_crop_create": "New crop season", "farm_reports": "Reports",
}


def _client():
    user, business, location = bootstrap_business_with_user(BusinessKind.FARM)
    return setup_authenticated_client(user, business, location), business


def _header(html: str) -> str:
    m = re.search(r'<header class="cc-header">.*?<h1[^>]*>\s*(.*?)\s*<', html, re.S)
    return m.group(1).strip() if m else ""


@pytest.mark.parametrize("name,header", sorted(PAGES.items()))
def test_every_farm_page_opens_with_its_own_header(name, header):
    c, _ = _client()
    r = c.get(reverse(f"verticals:{name}"), follow=True)
    assert r.status_code == 200, name
    assert _header(r.content.decode()) == header, (name, r.redirect_chain)


def test_profit_change_is_not_invented_when_last_month_is_empty():
    from datetime import date
    from decimal import Decimal

    from inventory.services.farm_manager import get_farm_dashboard_snapshot

    today = date(2026, 12, 18)
    entries = [{"id": 1, "date": date(2026, 12, 5), "entry_type": "sale", "enterprise_type": "crops",
                "category": "maize", "amount_mwk": Decimal("40000"), "quantity": None, "unit": ""}]
    snap = get_farm_dashboard_snapshot(entries, [], 0, Decimal("0"), None, today)
    assert snap.profit_change_pct is None  # was +100%


def test_profit_change_still_computed_against_a_real_previous_month():
    from datetime import date
    from decimal import Decimal

    from inventory.services.farm_manager import get_farm_dashboard_snapshot

    today = date(2026, 12, 18)
    entries = [
        {"id": 1, "date": date(2026, 11, 5), "entry_type": "sale", "enterprise_type": "crops", "category": "maize",
         "amount_mwk": Decimal("20000"), "quantity": None, "unit": ""},
        {"id": 2, "date": date(2026, 12, 5), "entry_type": "sale", "enterprise_type": "crops", "category": "maize",
         "amount_mwk": Decimal("30000"), "quantity": None, "unit": ""},
    ]
    snap = get_farm_dashboard_snapshot(entries, [], 0, Decimal("0"), None, today)
    assert snap.profit_change_pct == Decimal("50")


def test_empty_farm_gets_no_score_or_rank():
    c, _ = _client()
    r = c.get(reverse("verticals:farm_dashboard"))
    assert r.status_code == 200
    assert r.context["farm_score"] is None  # was ~34/100 with a rank, from no activity
    assert "farm score</span>" not in r.content.decode()


def test_farm_with_real_records_gets_a_score():
    from decimal import Decimal

    from django.utils import timezone

    from inventory.models_farm import FarmLedgerEntry

    c, b = _client()
    FarmLedgerEntry.objects.create(business=b, entry_type="sale", amount_mwk=Decimal("40000"), date=timezone.localdate())
    r = c.get(reverse("verticals:farm_dashboard"))
    assert r.context["farm_score"] is not None


def test_smart_agronomy_saves_a_plan_not_zero_cost_expenses():
    from inventory.models_farm import FarmCropSeason, FarmLedgerEntry

    c, b = _client()
    r = c.post(reverse("verticals:farm_crop_create"), {
        "crop_type": "maize", "name": "Maize 2026/27", "start_date": "2026-11-20",
        "area_value": "2", "area_unit": "acre", "status": "planning", "apply_recommendations": "true",
    })
    assert r.status_code == 302
    season = FarmCropSeason.objects.get(business=b)
    # Unknown cost is not zero cost: no MWK 0 "draft" expenses any more.
    assert not FarmLedgerEntry.objects.filter(business=b).exists()
    plan_saved = "Fertiliser plan" in season.notes
    from inventory.services.farm_agronomy import create_draft_expense_items
    from decimal import Decimal
    assert plan_saved == bool(create_draft_expense_items("maize", Decimal("2")))


def _batch(b, count=10):
    from inventory.models_farm import FarmLivestockBatch

    return FarmLivestockBatch.objects.create(business=b, name="Broilers A", animal_type="chickens",
                                             count_current=count)


@pytest.mark.parametrize("event_type,count", [("death", 50), ("sale", 11), ("death", -3), ("death", 0), ("nonsense", 1)])
def test_livestock_events_never_make_counts_wrong(event_type, count):
    from inventory.models_farm import FarmLivestockEvent

    c, b = _client()
    batch = _batch(b)
    c.post(reverse("verticals:farm_livestock_add_event"), {"batch_id": batch.pk, "event_type": event_type, "count": count})
    batch.refresh_from_db()
    assert batch.count_current == 10 and not FarmLivestockEvent.objects.filter(batch=batch).exists()


def test_valid_livestock_events_change_the_count():
    c, b = _client()
    batch = _batch(b)
    url = reverse("verticals:farm_livestock_add_event")
    c.post(url, {"batch_id": batch.pk, "event_type": "death", "count": 3})
    c.post(url, {"batch_id": batch.pk, "event_type": "birth", "count": 2})
    c.post(url, {"batch_id": batch.pk, "event_type": "sale", "count": 9})
    batch.refresh_from_db()
    assert batch.count_current == 0


def test_achievements_are_compact_and_hidden_for_an_empty_farm():
    c, _ = _client()
    html = c.get(reverse("verticals:farm_dashboard")).content.decode()
    assert 'data-testid="farm-achievements"' not in html  # nothing earned, nothing to show
    assert 'class="fd-trophy' not in html  # the oversized trophy tiles are gone


@pytest.mark.parametrize("name,header", [("farm_livestock_simulate", "Profit planner"),
                                         ("farm_livestock_housing_planner", "Housing planner")])
def test_batch_planner_pages_have_their_own_header(name, header):
    c, b = _client()
    batch = _batch(b)
    r = c.get(reverse(f"verticals:{name}", args=[batch.pk]), follow=True)
    assert r.status_code == 200 and _header(r.content.decode()) == header
