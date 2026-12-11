import pytest

from capabilities import registry as R
from capabilities.resolver import compute_capabilities, derived_activities, resolve_capabilities
from capabilities.taxonomy import recommend


# ---------------------------------------------------------------------------
# Registry integrity
# ---------------------------------------------------------------------------

def test_registry_is_consistent():
    R.validate_registry()


def test_every_legacy_business_kind_has_default_activities():
    from inventory.business_kinds import BusinessKind

    for code in BusinessKind.values:
        assert code in R.KIND_DEFAULT_ACTIVITIES, f"{code} has no default activities"


# ---------------------------------------------------------------------------
# Onboarding recommendations (mandate scenarios)
# ---------------------------------------------------------------------------

def test_jersey_only_seller_gets_focused_experience_without_barcodes():
    rec = recommend("I sell football jerseys", answers={"uses_barcodes": False})
    assert rec.activities[0] == "jerseys"
    assert "clothing" not in rec.activities  # not a whole clothing supermarket
    assert "variants" in rec.capabilities
    assert "barcode" not in rec.capabilities


def test_electronics_description_recommends_electronics():
    rec = recommend("We sell televisions, speakers and chargers")
    assert rec.activities[0] == "phones_electronics"
    assert rec.home_kind == "phones"


def test_consultant_without_stock_sees_no_inventory():
    rec = recommend("Business consultancy and training", revenue_models=["consultancy"],
                    answers={"keeps_stock": False})
    assert rec.activities[0] == "consultancy"
    assert "inventory" not in rec.capabilities
    assert "imei" not in rec.capabilities
    assert {"services", "billable_hours", "invoicing"} <= set(rec.capabilities)


def test_solar_installer_inherits_retail_services_and_projects():
    rec = recommend("Solar panels and inverters, installation and energy consultancy",
                    revenue_models=["stocked_products", "labour", "consultancy"])
    assert rec.activities[0] == "energy"
    assert rec.home_kind == "energy"
    assert {"inventory", "labour", "projects", "services"} <= set(rec.capabilities)


def test_cake_maker_gets_orders_production_and_deposits():
    rec = recommend("I bake birthday cakes and cupcakes to order")
    assert rec.activities[0] == "bakery"
    assert {"production", "custom_orders", "deposits"} <= set(rec.capabilities)


def test_salon_combines_services_and_products():
    rec = recommend("Hair salon, braiding and we also sell hair products")
    assert "hair_beauty" in rec.activities
    assert "beauty_products" in rec.activities
    assert {"services", "appointments", "inventory"} <= set(rec.capabilities)


def test_unknown_business_still_gets_a_complete_setup():
    rec = recommend("We breed ornamental koi fish")
    assert rec.activities == ["other"]
    assert rec.unmatched_text
    assert "sales" in rec.capabilities


def test_merchant_choice_leads_and_mixed_choices_get_general_store_home():
    rec = recommend("", offerings=["motor_oils", "moto_spares"])
    assert rec.activities[:2] == ["motor_oils", "moto_spares"]
    rec2 = recommend("", offerings=["liquor", "phones_electronics"])
    assert rec2.home_kind == "mixed_retail"


def test_custom_other_offering_text_is_matched():
    rec = recommend("", offerings=["electrical cable by the metre"])
    assert rec.activities[0] == "electrical"
    assert "measured_units" in rec.capabilities


# ---------------------------------------------------------------------------
# Pure capability computation
# ---------------------------------------------------------------------------

def test_core_capability_cannot_be_switched_off():
    caps = compute_capabilities("liquor", ["liquor"], {"sales": False})
    assert "sales" in caps


def test_switching_inventory_off_drops_dependent_tools():
    caps = compute_capabilities("phones", ["phones_electronics"], {"inventory": False})
    assert "inventory" not in caps
    assert "imei" not in caps and "barcode" not in caps


def test_unknown_override_keys_are_ignored():
    caps = compute_capabilities("gym", ["gym"], {"teleport": True})
    assert "teleport" not in caps


# ---------------------------------------------------------------------------
# Existing businesses inherit their configuration (no profile, no writes)
# ---------------------------------------------------------------------------

def _biz(name, kind, **kw):
    from tenants.models import Business

    return Business.objects.create(name=name, business_kind=kind, **kw)


@pytest.mark.django_db
@pytest.mark.parametrize("kind,activity,must_have,must_not", [
    ("phones", "phones_electronics", {"imei", "inventory", "layby"}, {"memberships"}),
    ("liquor", "liquor", {"inventory", "unit_conversions"}, {"barcode", "imei"}),
    ("gym", "gym", {"memberships", "attendance"}, {"inventory"}),
    ("mobile_money", "mobile_money", {"mobile_money_ops"}, {"inventory"}),
    ("consultancy", "consultancy", {"services", "invoicing"}, {"inventory"}),
    ("clothing", "clothing", {"variants", "inventory"}, {"imei"}),
])
def test_legacy_business_resolves_from_its_kind(kind, activity, must_have, must_not):
    from capabilities.models import BusinessProfile

    biz = _biz(f"Legacy {kind}", kind)
    caps = resolve_capabilities(biz)
    assert caps.source == "derived"
    assert caps.activities[0] == activity
    assert must_have <= caps.enabled
    assert not (must_not & caps.enabled)
    assert not BusinessProfile.objects.filter(business=biz).exists()  # read-only


@pytest.mark.django_db
def test_pharmacy_with_cosmetics_and_grocery_sections():
    biz = _biz("Legacy pharmacy", "pharmacy", has_groceries_section=True)
    acts = derived_activities(biz)
    assert acts[:2] == ["pharmacy", "beauty_products"]
    assert "groceries" in acts


@pytest.mark.django_db
def test_liquor_business_can_add_phones_without_touching_its_kind():
    from capabilities.models import BusinessProfile

    biz = _biz("Duncity Liquor", "liquor")
    BusinessProfile.objects.create(business=biz, activities=["liquor", "phones_electronics"])
    caps = resolve_capabilities(biz, use_cache=False)
    biz.refresh_from_db()
    assert biz.business_kind == "liquor"  # home experience unchanged
    assert caps.has_activity("liquor") and caps.has_activity("phones_electronics")
    assert caps.has("imei") and caps.has("unit_conversions")


@pytest.mark.django_db
def test_overrides_only_change_tools_and_are_reversible():
    from capabilities.models import BusinessProfile

    biz = _biz("Toggle shop", "phones")
    prof = BusinessProfile.objects.create(business=biz, capability_overrides={"layby": False})
    assert not resolve_capabilities(biz, use_cache=False).has("layby")
    prof.capability_overrides = {}
    prof.save()
    biz = type(biz).objects.get(pk=biz.pk)
    caps = resolve_capabilities(biz)
    assert caps.has("layby")
    assert caps.activities[0] == "phones_electronics"


def test_signup_offers_every_business_kind():
    from inventory.business_kinds import BusinessKind
    from tenants.services.business_kind import CANONICAL_BUSINESS_KINDS, validate_business_kind

    for code in BusinessKind.values:
        assert code in CANONICAL_BUSINESS_KINDS, f"signup grid is missing {code}"
        assert validate_business_kind(code)
    from django.urls import reverse

    for code, info in CANONICAL_BUSINESS_KINDS.items():
        reverse(info["dashboard_route"])  # every card leads somewhere real


def test_recommend_endpoint_is_off_by_default(client, settings):
    settings.EMAJINET_ONBOARDING_V2 = False
    assert client.get("/settings/make-it-yours/recommend/?q=phones").status_code == 404


def test_recommend_endpoint_suggests_a_signup_kind(client, settings):
    settings.EMAJINET_ONBOARDING_V2 = True
    r = client.get("/settings/make-it-yours/recommend/?q=we+sell+phones+and+chargers")
    assert r.status_code == 200
    j = r.json()
    assert j["home_kind"] == "phones"
    r = client.get("/settings/make-it-yours/recommend/?q=zzqx")
    assert r.json()["home_kind"] is None


def test_signup_step2_shows_describe_box_only_when_enabled(client, settings, db):
    from circuitcity.accounts.views import MANAGER_WIZARD_SESSION_KEY

    url = "/accounts/signup/manager/?step=2"
    sess = client.session
    sess[MANAGER_WIZARD_SESSION_KEY] = {"step1": {"username": "newshop", "email": "new@example.com"}}
    sess.save()
    settings.EMAJINET_ONBOARDING_V2 = False
    assert b"signup-describe" not in client.get(url, follow=True).content
    settings.EMAJINET_ONBOARDING_V2 = True
    body = client.get(url, follow=True).content
    assert b"signup-describe" in body
