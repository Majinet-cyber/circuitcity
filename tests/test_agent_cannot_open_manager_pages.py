"""An agent who types a manager-only address is refused, not just hidden from the menu."""
import pytest
from django.urls import NoReverseMatch, reverse

from inventory.business_kinds import BusinessKind
from inventory.utils_verticals import get_vertical_sidebar_items
from tests.critical.conftest import (
    bootstrap_business_with_user, create_membership, create_user, setup_authenticated_client,
)

MANAGER_ONLY_KEYS = {"reports", "simulator", "products", "admin_wallet", "costs", "agents",
                     "locations", "backups", "orders", "dealer_credit"}


@pytest.mark.django_db
def test_agent_is_refused_manager_only_pages():
    _owner, business, location = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    agent = create_user()  # a sales agent in the owner's shop (not its creator)
    create_membership(agent, business, role="AGENT", location=location)
    client = setup_authenticated_client(agent, business, location)
    opened = []
    for item in get_vertical_sidebar_items("phones"):
        if item.get("key") not in MANAGER_ONLY_KEYS:
            continue
        url = item.get("url") or ""
        try:
            path = reverse(url) if ":" in url and not url.startswith("/") else url
        except NoReverseMatch:
            continue
        r = client.get(path)
        if r.status_code == 200:
            opened.append((item["key"], path))
    assert opened == [], f"Agent could open manager-only pages: {opened}"
