import pytest
from django.urls import reverse

from catalog import seed, services as S
from catalog.models import BusinessCatalogFocus, CatalogContribution, Category, Template, TemplateUse
from inventory.business_kinds import BusinessKind

pytestmark = pytest.mark.django_db


def test_seed_data_is_consistent():
    assert seed.validate() == []


def test_seed_is_idempotent_and_loaded():
    n = Template.objects.count()
    assert n > 700
    stats = seed.seed_catalog()
    assert stats["templates_created"] == 0 and Template.objects.count() == n
    assert seed.seed_vehicles() == {"makes": 0, "models": 0, "aliases_added": 0}


def test_templates_carry_no_prices_or_stock():
    for f in Template._meta.get_fields():
        assert "price" not in f.name and "stock" not in f.name and "barcode" not in f.name


def test_every_template_and_category_has_a_picture():
    from assetlib import registry

    for t in Template.objects.all():
        assert t.asset_id and registry.resolve(t.asset_id), t.slug
    for c in Category.objects.all():
        assert c.asset_id and registry.resolve(c.asset_id), c.slug


def test_reviewed_entries_are_never_overwritten():
    t = Template.objects.get(slug="printing-paper-printing-paper")
    t.name, t.review, t.seed_version = "HQ renamed", "reviewed", 0
    t.save()
    seed.seed_catalog(version=99)
    t.refresh_from_db()
    assert t.name == "HQ renamed"


@pytest.mark.parametrize("q,expected", [
    ("a4 paper", "A4 printing paper 80gsm"), ("15w-40", "Diesel engine oil"), ("brake pads", "Brake pads"),
    ("biro", "Ballpoint pen"), ("malata", "Iron sheet"), ("chimanga", "Maize (grain)"),
    ("photocopy", "Photocopying"), ("jersey", "Football jersey"), ("solar panel", "Solar panel"),
])
def test_search_finds_common_items(q, expected):
    rows, _ = S.search(None, q, scope="all", limit=30)
    assert expected in [r.name for r in rows], [r.name for r in rows][:10]


def test_units_allow_piece_packet_box_and_sheet_ream_carton():
    pen = Template.objects.get(name="Ballpoint pen")
    assert [u["code"] for u in pen.units] == ["piece", "packet", "box"]
    paper = Template.objects.get(name="Printing paper")
    codes = {u["code"]: u for u in paper.units}
    assert codes["ream"]["contains"] == 500 and codes["carton"]["of"] == "ream" and "sheet" in codes


def test_lubricant_grades_and_packs():
    t = Template.objects.get(name="Diesel engine oil")
    assert "15W-40" in t.attributes["grade"]["options"] and "20 litres" in t.attributes["pack"]["options"]
    assert {"container", "litre"} <= {u["code"] for u in t.units}
    gear = Template.objects.get(name="Gear oil")
    assert {"75W-90", "80W-90", "85W-140"} <= set(gear.attributes["grade"]["options"])


def test_vehicle_library():
    from inventory.models_car_dealer import CarMake, CarModel

    for make, model in [("Honda", "Fit"), ("Subaru", "Impreza"), ("Ford", "Ranger"), ("Mazda", "Bongo"),
                        ("Toyota", "Fortuner"), ("Mitsubishi", "L200"), ("Nissan", "X-Trail")]:
        assert CarModel.objects.filter(make__name=make, name=model).exists(), (make, model)
    assert CarModel.objects.count() >= 250
    make, model = S.find_vehicle("Honda Jazz 2012 1.3")
    assert make.name == "Honda" and model.name == "Fit"
    make, model = S.find_vehicle("Mitsubishi Triton double cab")
    assert model.name == "L200"
    assert not CarModel.objects.filter(make__name="Honda", name="Jazz").exists()  # alias, not a duplicate


def test_vehicle_seed_merges_existing_model_instead_of_duplicating():
    from inventory.models_car_dealer import CarMake, CarModel

    toyota = CarMake.objects.get(name="Toyota")
    CarModel.objects.filter(make=toyota, name="Land Cruiser").delete()
    CarModel.objects.create(make=toyota, name="Land Cruiser 200", body_type="suv")
    seed.seed_vehicles()
    assert not CarModel.objects.filter(make=toyota, name="Land Cruiser").exists()
    assert "Land Cruiser" in CarModel.objects.get(make=toyota, name="Land Cruiser 200").aliases


@pytest.fixture
def shop():
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.HARDWARE, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def test_focus_from_business_kind_and_ranking(shop):
    _, business = shop
    focus = S.effective_focus(business)
    assert "hardware" in focus["departments"] and not focus["explicit"]
    rows, _ = S.search(business, "", limit=30)
    assert rows and all(r.department in focus["departments"] for r in rows)


def test_explicit_focus_jerseys_only(shop):
    _, business = shop
    BusinessCatalogFocus.objects.create(business=business, categories=["football-jerseys"])
    rows, _ = S.search(business, "", limit=60)
    assert rows and {r.category.slug for r in rows} == {"football-jerseys"}
    # search outside focus still finds things
    rows, _ = S.search(business, "cement", limit=10)
    assert any(r.name == "Cement" for r in rows)


def test_used_templates_come_first(shop):
    _, business = shop
    pen = Template.objects.get(name="Ballpoint pen")
    S.record_use(business, pen)
    S.record_use(business, pen)
    assert TemplateUse.objects.get(business=business, template=pen).count == 2
    rows, _ = S.search(business, "", limit=5)
    assert rows[0] == pen


def test_api_flag_off_404(shop):
    c, _ = shop
    assert c.get(reverse("catalog:search") + "?q=paper").status_code == 404
    assert c.get(reverse("catalog:browse")).status_code == 404


def test_api_and_pages(shop, settings):
    settings.EMAJINET_CATALOG = True
    c, business = shop
    r = c.get(reverse("catalog:search") + "?q=engine+oil&scope=all")
    data = r.json()
    assert r.status_code == 200 and data["results"] and data["results"][0]["picture"].endswith(".svg")
    tid = data["results"][0]["id"]
    assert c.post(reverse("catalog:use", args=[tid])).status_code == 200
    r = c.get(reverse("catalog:vehicle_makes"))
    honda = next(m for m in r.json()["makes"] if m["name"] == "Honda")
    r = c.get(reverse("catalog:vehicle_models") + f"?make={honda['id']}&q=jazz")
    assert [m["name"] for m in r.json()["models"]] == ["Fit"]
    assert c.post(reverse("catalog:contribute"), {"name": "Kamuzu Barracks scarf"}).json()["ok"]
    assert CatalogContribution.objects.filter(business=business, status="pending").count() == 1
    r = c.get(reverse("catalog:browse") + "?department=stationery")
    assert r.status_code == 200 and b"Exercise book" in r.content
    r = c.post(reverse("catalog:browse"), {"departments": ["stationery", "bogus"], "vehicle_makes": ["honda"]})
    assert r.status_code == 302
    f = BusinessCatalogFocus.objects.get(business=business)
    assert f.departments == ["stationery"] and f.vehicle_makes == ["honda"]


def test_picker_on_general_store_form(settings):
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    c = setup_authenticated_client(user, business, location)
    url = reverse("mixed_retail:product_add")
    assert b"data-catalog-picker" not in c.get(url).content
    settings.EMAJINET_CATALOG = True
    # Catalog on: Add product is the one Pick item -> Set prices -> Done flow (no second picker).
    r = c.get(url)
    assert r.status_code == 200 and b'data-testid="add-product"' in r.content
    assert b"data-catalog-picker" not in r.content and b"Step 3" not in r.content
    # The classic form stays reachable as a fallback, with the shared picker.
    assert b"data-catalog-picker" in c.get(url + "?classic=1").content
