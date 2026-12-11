"""Nav hides only tools a merchant explicitly switched off, only when enabled."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from capabilities.models import BusinessProfile
from capabilities.nav import filter_nav_items
from tenants.models import Business, Membership


def test_filter_keeps_everything_without_switched_off_tools():
    items = [{"key": "sell"}, {"key": "marketplace"}]
    assert filter_nav_items(items, set()) == items


def test_filter_drops_switched_off_tool_but_never_core_or_money_owed():
    items = [{"key": "sell"}, {"key": "marketplace"}, {"key": "credits"}, {"key": "layby"}, {"key": "dashboard"}]
    kept = [i["key"] for i in filter_nav_items(items, {"marketplace", "credit_sales", "layby", "sales"})]
    assert kept == ["sell", "credits", "layby", "dashboard"]


@pytest.fixture
def liquor(db):
    biz = Business.objects.create(name="Nav Liquor", business_kind="liquor", status="ACTIVE")
    user = get_user_model().objects.create_user("nav_mgr", "nav_mgr@example.com", "pw-12345!")
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    BusinessProfile.objects.create(business=biz, activities=["liquor"], capability_overrides={"marketplace": False})
    c = Client()
    c.force_login(user)
    s = c.session
    s["active_business_id"] = biz.id
    s.save()
    return biz, c


def _sidebar_keys(c):
    r = c.get("/settings/make-it-yours/")
    ctx = r.context
    assert ctx is not None
    return [i.get("key") for i in ctx.get("sidebar_items") or []]


def test_sidebar_hides_marketplace_when_switched_off_and_enabled(liquor, settings):
    biz, c = liquor
    settings.EMAJINET_MAKE_IT_YOURS = True
    keys = _sidebar_keys(c)
    assert "sell" in keys and "marketplace" not in keys


def test_sidebar_unchanged_when_feature_off(liquor, settings):
    biz, c = liquor
    settings.EMAJINET_MAKE_IT_YOURS = False
    settings.EMAJINET_PILOT_BUSINESS_IDS = frozenset()
    r = c.get("/accounts/settings/", follow=True)
    keys = [i.get("key") for i in (r.context.get("sidebar_items") or [])] if r.context else []
    assert "marketplace" in keys
