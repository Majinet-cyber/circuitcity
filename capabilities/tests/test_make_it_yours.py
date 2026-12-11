import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from capabilities.models import BusinessProfile
from tenants.models import Business, Membership

User = get_user_model()
URL = "/settings/make-it-yours/"


@pytest.fixture
def shop(db):
    biz = Business.objects.create(name="Duncity Liquor", business_kind="liquor", status="ACTIVE")
    mgr = User.objects.create_user("miy_mgr", "miy_mgr@example.com", "pw-12345!")
    agent = User.objects.create_user("miy_agent", "miy_agent@example.com", "pw-12345!")
    Membership.objects.create(user=mgr, business=biz, role="MANAGER", status="ACTIVE")
    Membership.objects.create(user=agent, business=biz, role="AGENT", status="ACTIVE")
    return biz, mgr, agent


def _client(user):
    c = Client()
    c.force_login(user)
    return c


def test_url_name_resolves():
    assert reverse("capabilities:make_it_yours") == URL


def test_page_is_hidden_when_flag_off(shop, settings):
    settings.EMAJINET_MAKE_IT_YOURS = False
    settings.EMAJINET_PILOT_BUSINESS_IDS = frozenset()
    biz, mgr, _ = shop
    assert _client(mgr).get(URL).status_code == 404


def test_pilot_business_sees_page_with_flag_off(shop, settings):
    biz, mgr, _ = shop
    settings.EMAJINET_MAKE_IT_YOURS = False
    settings.EMAJINET_PILOT_BUSINESS_IDS = frozenset({biz.pk})
    r = _client(mgr).get(URL)
    assert r.status_code == 200
    assert b'data-testid="make-it-yours"' in r.content


def test_agent_cannot_change_setup(shop, settings):
    settings.EMAJINET_MAKE_IT_YOURS = True
    biz, _, agent = shop
    c = _client(agent)
    assert c.get(URL).status_code == 403
    assert c.post(URL, {"activities": ["liquor", "phones_electronics"]}).status_code == 403
    assert not BusinessProfile.objects.filter(business=biz).exists()


def test_manager_adds_phones_to_liquor_without_changing_records(shop, settings):
    settings.EMAJINET_MAKE_IT_YOURS = True
    biz, mgr, _ = shop
    c = _client(mgr)
    page = c.get(URL)
    assert page.status_code == 200
    # Liquor is pre-selected as the main business for a legacy liquor shop.
    assert b'value="liquor" checked' in page.content

    from capabilities.resolver import compute_capabilities
    defaults = compute_capabilities("liquor", ["liquor", "phones_electronics"], {})
    wanted = sorted(defaults - {"layby"})  # merchant switches layby off
    r = c.post(URL, {"activities": ["phones_electronics", "liquor"], "capabilities": wanted})
    assert r.status_code == 302

    prof = BusinessProfile.objects.get(business=biz)
    assert prof.activities == ["liquor", "phones_electronics"]  # home activity stays first
    assert prof.capability_overrides == {"layby": False}  # only the explicit choice is stored
    assert prof.updated_by == mgr
    biz.refresh_from_db()
    assert biz.business_kind == "liquor"


def test_saving_with_no_activity_is_refused(shop, settings):
    settings.EMAJINET_MAKE_IT_YOURS = True
    biz, mgr, _ = shop
    r = _client(mgr).post(URL, {"capabilities": ["inventory"]})
    assert r.status_code == 302
    assert not BusinessProfile.objects.filter(business=biz).exists()


def test_settings_hub_links_only_when_enabled(shop, settings):
    biz, mgr, agent = shop
    settings.EMAJINET_MAKE_IT_YOURS = False
    settings.EMAJINET_PILOT_BUSINESS_IDS = frozenset()
    hub_url = reverse("accounts:settings_unified")
    assert b"settings-make-it-yours" not in _client(mgr).get(hub_url).content
    settings.EMAJINET_MAKE_IT_YOURS = True
    assert b"settings-make-it-yours" in _client(mgr).get(hub_url).content
    assert b"settings-make-it-yours" not in _client(agent).get(hub_url).content
