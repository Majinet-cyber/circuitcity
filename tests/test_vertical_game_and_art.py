"""Sales game across verticals, the farm game layer, colour artwork and the store dashboard.

* game_summary runs against the real models for every supported vertical (field
  names and filters are checked by the database, not mocked) and uses the right
  unit words;
* farm sales recorded in the ledger count towards today's figure;
* the farm level, quests and achievements come only from recorded data;
* the {% art %} tag maps type codes and display labels to vendored artwork and
  falls back to a line icon, never to a broken image;
* the General Store dashboard and the sale strip render for a manager.
"""
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from inventory.services.dashboard_game import SUPPORTED, UNIT_WORDS, game_summary
from tenants.models import Business, Membership


def _business(kind, name=None):
    user = get_user_model().objects.create_user(username=f"g-{kind}", email=f"g-{kind}@example.com",
                                                password="Game-Check-2026!")
    business = Business.objects.create(name=name or f"Game {kind}", business_kind=kind, created_by=user)
    Membership.objects.create(user=user, business=business, role="MANAGER", status="ACTIVE")
    return business, user


@pytest.mark.django_db
@pytest.mark.parametrize("kind", SUPPORTED)
def test_game_summary_runs_on_every_supported_vertical(kind):
    business, _ = _business(kind)
    game = game_summary(business=business, vertical=kind)
    assert game is not None
    assert game["today"]["revenue"] == 0
    assert (game["unit_word"], game["unit_plural"]) == UNIT_WORDS[kind]


@pytest.mark.django_db
def test_farm_ledger_sales_count_in_the_game():
    from inventory.models_farm import FarmEntryType, FarmLedgerEntry

    business, user = _business("farm")
    today = timezone.localdate()
    FarmLedgerEntry.objects.create(business=business, date=today, entry_type=FarmEntryType.SALE,
                                   category="livestock_sale", amount_mwk=Decimal("60000"), created_by=user)
    FarmLedgerEntry.objects.create(business=business, date=today, entry_type=FarmEntryType.EXPENSE,
                                   category="feed", amount_mwk=Decimal("9000"), created_by=user)
    FarmLedgerEntry.objects.create(business=business, date=today - timedelta(days=1), entry_type=FarmEntryType.SALE,
                                   category="livestock_sale", amount_mwk=Decimal("40000"), created_by=user)
    game = game_summary(business=business, vertical="farm", today=today)
    assert game["today"]["revenue"] == Decimal("60000")  # expenses never count as sales
    assert game["streak"] == 2


def test_farm_level_ladder():
    from inventory.services.farm_play import level_for

    assert level_for(0)["name"] == "Struggling Farm"
    lv = level_for(78)
    assert lv["name"] == "Smart Farm" and lv["next"] == "Elite Farm" and lv["to_next"] == 7
    assert 0 <= lv["progress"] <= 100 and lv["xp"] == 780
    top = level_for(100)
    assert top["next"] is None and top["progress"] == 100


def test_achievements_mark_only_earned_badges():
    from inventory.services.farm_manager import FARM_ACHIEVEMENTS_DEFS
    from inventory.services.farm_play import achievements

    shelf = achievements(["Profitable Farm"])
    assert len(shelf) == len(FARM_ACHIEVEMENTS_DEFS)
    earned = [a["label"] for a in shelf if a["earned"]]
    assert earned == ["Profitable Farm"]
    assert all(a["how"] for a in shelf if not a["earned"])


@pytest.mark.django_db
def test_weekly_quests_reflect_this_weeks_records():
    from inventory.models_farm import FarmEntryType, FarmLedgerEntry, FarmLivestockEvent
    from inventory.services.farm_play import weekly_quests

    business, user = _business("farm")
    today = timezone.localdate()
    FarmLedgerEntry.objects.create(business=business, date=today, entry_type=FarmEntryType.SALE,
                                   category="crop_sale", amount_mwk=Decimal("1000"), created_by=user)
    urls = {k: "/x/" for k in ("sale", "expense", "event", "livestock", "crops", "market")}
    q = weekly_quests(today=today, ledger_qs=FarmLedgerEntry.objects.filter(business=business),
                      events_qs=FarmLivestockEvent.objects.none(), has_batches=False, has_crops=False,
                      missing_price=0, missing_yield=0, listings=0, is_manager=False, urls=urls)
    done = {i["key"]: i["done"] for i in q["items"]}
    assert done == {"sale": True, "spend": False}  # no animal/crop/market quests without them
    assert q["xp"] == 50 and q["done"] == 1 and q["resets"] > today


def test_art_tag_maps_codes_labels_and_falls_back():
    from core.templatetags.ui_icons import art, art_name

    assert art_name("maize") == "ear_of_corn"
    assert art_name("pigs") == "pig"
    assert art_name("Soya Beans") == "beans"
    assert art_name("Irish Potatoes") == "potato"
    assert art_name("tractor") == "tractor"
    assert art_name("\U0001f33d") == "ear_of_corn"  # stored emoji on older crop records
    assert art_name("unknown-thing") is None
    html = str(art("cattle", 40))
    assert 'src="/static/vendor/fluent-emoji/cow_flat.svg"' in html and 'alt=""' in html
    fallback = str(art("labour", 40))
    assert "<img" not in fallback and "bi-people" in fallback


def test_every_art_file_is_vendored_with_its_licence():
    from core.templatetags.ui_icons import ART_FILES

    folder = Path(settings.BASE_DIR) / "static" / "vendor" / "fluent-emoji"
    assert (folder / "LICENSE").read_text(encoding="utf-8").strip().startswith("MIT License")
    for name in ART_FILES:
        svg = (folder / f"{name}_flat.svg").read_text(encoding="utf-8")
        assert svg.lstrip().startswith("<svg") and "<script" not in svg.lower()


@pytest.mark.django_db
def test_general_store_dashboard_and_sale_strip_render(client):
    business, user = _business("mixed_retail", name="Corner Store")
    client.force_login(user)
    page = client.get("/mixed-retail/dashboard/")
    assert page.status_code == 200
    html = page.content.decode()
    for hook in ("store-kpis", "store-mix", "store-restock", "store-slow", "store-setup", "dashboard-game"):
        assert f'data-testid="{hook}"' in html, hook
    till = client.get("/mixed-retail/sell/")
    assert till.status_code == 200
    assert 'data-testid="sale-game-strip"' in till.content.decode()
