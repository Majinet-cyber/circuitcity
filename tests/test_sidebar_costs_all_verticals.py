"""Costs is on the main sidebar of every vertical, once, for managers (owner request, Dec 2026)."""
import pytest

from inventory.utils_verticals import get_vertical_sidebar_items

VERTICALS = ["phones", "liquor", "pharmacy", "grocery", "clothing", "gym", "farm", "welding",
             "car_hire", "car_dealer", "energy", "general", "hardware", "laptops"]


@pytest.mark.parametrize("kind", VERTICALS)
def test_costs_in_main_sidebar(kind):
    items = get_vertical_sidebar_items(kind)
    costs = [i for i in items if i.get("key") == "costs"]
    assert len(costs) == 1, kind
    item = costs[0]
    assert item["section"] == "MAIN" and not item.get("hub_only")
    assert item["url"] == "wallet:admin_cost_list"
    assert item["require_manager"] is True
