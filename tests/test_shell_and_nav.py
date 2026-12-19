"""Application shell: long business names and the bottom bar for General Store,
butchery and consultancy (previously fell back to the phones bar)."""
import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind

pytestmark = pytest.mark.django_db

LONG = "International Agricultural Development and Consultancy Services Limited"


def _client(kind, name=None):
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(kind, role="MANAGER")
    if name:
        business.name = name
        business.save(update_fields=["name"])
    return setup_authenticated_client(user, business, location), business


def test_long_name_rendered_whole_with_tooltip_and_menu_header():
    c, business = _client(BusinessKind.MIXED_RETAIL, LONG)
    html = c.get(reverse("mixed_retail:dashboard")).content.decode()
    assert f'title="{LONG}"' in html                      # tooltip on the pill
    assert 'data-testid="tenant-current"' in html and f"<strong>{LONG}</strong>" in html
    assert "css/em-shell.css" in html
    business.refresh_from_db()
    assert business.name == LONG                          # stored name never shortened


@pytest.mark.parametrize("kind,home", [
    (BusinessKind.MIXED_RETAIL, "mixed_retail:dashboard"),
    (BusinessKind.BUTCHERY, "butchery:dashboard"),
    (BusinessKind.CONSULTANCY, "consultancy:dashboard"),
])
def test_bottom_bar_matches_business_kind(rf, kind, home):
    from inventory.mobile_nav import get_mobile_nav_items

    c, business = _client(kind)
    request = rf.get("/")
    request.user = business.memberships.first().user if hasattr(business, "memberships") else None
    request.business = business
    request.session = {}
    items = get_mobile_nav_items(request)
    assert items[0]["url"] == reverse(home)
    assert all("/phones" not in (i["url"] or "") for i in items)


def test_phones_bar_unchanged(rf):
    from inventory.mobile_nav import get_mobile_nav_items

    c, business = _client(BusinessKind.PHONES)
    request = rf.get("/")
    request.business = business
    request.session = {}
    request.user = None
    assert "/phones" in get_mobile_nav_items(request)[0]["url"]
