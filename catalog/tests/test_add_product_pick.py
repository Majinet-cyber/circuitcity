"""General Store Add product: Pick item -> Set prices -> Done.

Synthetic local businesses only. Covers the brief's acceptance run (Arsenal Home L,
K18,000 / K30,000, receive 3, sell 1), department first screens, aliases, duplicate
saves, sizes, custom items, permissions and the "browsing writes nothing" rule.
"""
import json
from decimal import Decimal

import pytest
from django.urls import reverse

from catalog import pick
from inventory.business_kinds import BusinessKind
from inventory.mixed_retail_seed import seed_mixed_retail_catalog
from inventory.models_mixed_retail import RetailBusinessDepartment, RetailDepartment, RetailProduct, RetailSale

pytestmark = pytest.mark.django_db

ADD = "mixed_retail:product_add"


def _shop(depts=()):
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    seed_mixed_retail_catalog()
    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    RetailBusinessDepartment.objects.filter(business=business).update(is_enabled=False)
    for slug in depts:
        d = RetailDepartment.objects.get(business__isnull=True, slug=slug)
        RetailBusinessDepartment.objects.update_or_create(business=business, department=d,
                                                          defaults={"is_enabled": True})
    return setup_authenticated_client(user, business, location), business


def _dept(slug):
    return RetailDepartment.objects.get(business__isnull=True, slug=slug)


def _items(c, dept, **params):
    r = c.get(reverse("mixed_retail:pick_items"), {"dept": dept.pk, **params})
    assert r.status_code == 200, r.content
    return r.json()


def _save(c, dept, item, attrs=None, cost="18000", sell="30000", **extra):
    data = {"dept": dept.pk, "template": item.get("template_id") or "", "preset": json.dumps(item.get("preset") or {}),
            "attrs": json.dumps(attrs or {}), "more": "{}", "cost": cost, "sell": sell, **extra}
    return c.post(reverse("mixed_retail:pick_save"), data)


@pytest.fixture
def on(settings):
    settings.EMAJINET_CATALOG = True
    return settings


def _arsenal(c, dept):
    return next(i for i in _items(c, dept, collection="jerseys", limit=48)["items"] if i["name"] == "Arsenal")


# ------------------------------------------------------------------ flag + page
def test_flag_off_keeps_classic_form():
    c, _ = _shop(["clothing-fashion"])
    html = c.get(reverse(ADD)).content.decode()
    assert "Step 3" in html and 'data-testid="add-product"' not in html
    assert c.get(reverse("mixed_retail:pick_items"), {"dept": _dept("clothing-fashion").pk}).status_code == 404


def test_pilot_business_gets_new_flow(settings):
    c, business = _shop(["clothing-fashion"])
    settings.EMAJINET_CATALOG = False
    settings.EMAJINET_PILOT_BUSINESS_IDS = frozenset({business.pk})
    html = c.get(reverse(ADD)).content.decode()
    assert 'data-testid="add-product"' in html and "<h1>Add product</h1>" in html
    assert "Product Name" not in html and "Step 4" not in html


def test_single_department_opens_immediately_and_direct_link(on):
    c, _ = _shop(["clothing-fashion"])
    html = c.get(reverse(ADD)).content.decode()
    assert f'data-start-dept="{_dept("clothing-fashion").pk}"' in html
    c2, _ = _shop(["general-goods", "office-stationery"])
    assert 'data-start-dept=""' in c2.get(reverse(ADD)).content.decode()
    linked = c2.get(reverse(ADD), {"dept": _dept("office-stationery").pk}).content.decode()
    assert f'data-start-dept="{_dept("office-stationery").pk}"' in linked


def test_empty_store_starts_neutral_and_switches_nothing_on(on):
    c, business = _shop([])
    html = c.get(reverse(ADD)).content.decode()
    assert 'data-start-dept=""' in html and "Grocery &amp; General" in html
    assert not RetailBusinessDepartment.objects.filter(business=business, is_enabled=True).exists()


# ------------------------------------------------------------------ first screens
def test_jerseys_lead_clothing_and_sports(on):
    c, _ = _shop(["clothing-fashion", "sports-fitness"])
    for slug in ("clothing-fashion", "sports-fitness"):
        assert _items(c, _dept(slug))["items"][0]["key"] == "collection:jerseys"


def test_jersey_grid_order_filters_and_aliases(on):
    c, _ = _shop(["clothing-fashion"])
    d = _dept("clothing-fashion")
    first = [i["name"] for i in _items(c, d, collection="jerseys")["items"]]
    assert first == ["Malawi Flames", "Nyasa Big Bullets", "Mighty Wanderers", "Silver Strikers",
                     "Arsenal", "Manchester United", "Liverpool", "Chelsea"]
    for q, team in (("Bullets", "Nyasa Big Bullets"), ("Nomads", "Mighty Wanderers"), ("Man Utd", "Manchester United")):
        assert team in [i["name"] for i in _items(c, d, collection="jerseys", q=q)["items"]], q
    malawi = _items(c, d, collection="jerseys", group="malawi", limit=48)["items"]
    assert malawi and all(i["group"] == "malawi" for i in malawi)
    national = _items(c, d, collection="jerseys", group="national", limit=48)["items"]
    assert "Malawi Flames" in [i["name"] for i in national] and "Arsenal" not in [i["name"] for i in national]
    # Unverified Malawi club colours are not invented: neutral artwork.
    from assetlib import jerseys

    for i in malawi:
        team = jerseys.TEAMS_BY_SLUG[i["key"].split(":")[1]]
        assert not team.colours_verified and "#cbd5e1" in jerseys.team_jersey_svg(team).lower()


def test_jersey_first_when_merchant_chose_jerseys(on):
    from catalog.models import BusinessCatalogFocus

    c, business = _shop(["clothing-fashion"])
    assert 'data-jersey-first="0"' in c.get(reverse(ADD)).content.decode()
    BusinessCatalogFocus.objects.create(business=business, categories=["football-jerseys"])
    assert 'data-jersey-first="1"' in c.get(reverse(ADD)).content.decode()


@pytest.mark.parametrize("slug,expected", [
    ("office-stationery", ["A4 printing paper 80gsm", "Ballpoint pen · Blue", "Exercise book"]),
    ("general-goods", ["Sugar · 1 kg", "Sugar · 2 kg", "Rice · 5 kg", "Cooking oil · 2 litres"]),
    ("shoes", ["Sneakers", "School shoes"]),
    ("motor-oils-lubricants", ["Petrol engine oil · 5W-30", "Petrol engine oil · 10W-40", "Diesel engine oil · 20W-50"]),
    ("vehicle-motorcycle-parts", ["Oil filter", "Brake pads", "Spark plug"]),
    ("building-materials", ["Cement · 50 kg", "Wire nails"]),
    ("electrical-solar", ["Solar panel", "Deep-cycle battery", "Inverter", "LED bulb"]),
])
def test_department_first_screens(on, slug, expected):
    c, _ = _shop([slug])
    names = [i["name"] for i in _items(c, _dept(slug))["items"]]
    for e in expected:
        assert e in names, (slug, names)


def test_phones_department_shows_models_and_accessories(on):
    c, _ = _shop(["electronics"])
    names = [i["name"] for i in _items(c, _dept("electronics"))["items"]]
    assert any(n.startswith("TECNO ") for n in names) and any(n.startswith("itel ") for n in names)
    assert any(n.startswith("Samsung ") for n in names)
    assert "Phone charger · Type-C" in names and "USB cable · Type-C" in names


def test_every_standard_department_has_a_first_screen(on):
    c, _ = _shop([])
    empty = []
    for d in RetailDepartment.objects.filter(business__isnull=True, is_seeded=True):
        if d.slug in ("other-custom",):
            continue
        if not _items(c, d)["items"]:
            empty.append(d.slug)
    assert empty == []


def test_unrelated_department_never_shows_jerseys(on):
    c, _ = _shop(["general-goods"])
    d = _dept("general-goods")
    data = _items(c, d, limit=48)
    assert not any(i["kind"] in ("team", "collection") for i in data["items"])
    sugar = next(i for i in data["items"] if i["name"] == "Sugar · 2 kg")
    m = c.get(reverse("mixed_retail:pick_match"), {"template": sugar["template_id"],
                                                   "preset": json.dumps(sugar["preset"])}).json()
    keys = [q["key"] for q in m["options"]["quick"] + m["options"]["more"]]
    assert "kit" not in keys and "team" not in keys and m["name"] == "Sugar · 2 kg"
    assert m["options"]["default_unit"] == "pack"


# ------------------------------------------------------------------ browsing writes nothing
def test_browsing_creates_nothing_and_seed_is_idempotent(on):
    from catalog.models import Template
    from catalog.seed import seed_catalog

    c, business = _shop(["clothing-fashion", "general-goods"])
    before = (RetailProduct.objects.count(), RetailSale.objects.count(), Template.objects.count())
    for d in (_dept("clothing-fashion"), _dept("general-goods")):
        _items(c, d); _items(c, d, q="sugar"); _items(c, d, collection="jerseys")
    c.get(reverse(ADD))
    c.get(reverse("mixed_retail:pick_match"), {"template": _arsenal(c, _dept("clothing-fashion"))["template_id"],
                                               "preset": json.dumps({"team": "Arsenal"})})
    seed_catalog(); seed_catalog()
    assert (RetailProduct.objects.count(), RetailSale.objects.count(), Template.objects.count()) == before


# ------------------------------------------------------------------ save
def test_acceptance_arsenal_home_l_stock_and_sale(on):
    from inventory.services import mixed_retail as svc

    c, business = _shop(["clothing-fashion"])
    d = _dept("clothing-fashion")
    r = _save(c, d, _arsenal(c, d), {"kit": "Home", "size": "L"}, token="t1").json()
    assert r["ok"] and r["created"] and r["product"]["name"] == "Arsenal · Home jersey · L"
    p = RetailProduct.objects.get(pk=r["product"]["id"])
    assert p.business == business and p.variant == {"kit": "Home", "size": "L", "team": "Arsenal"}
    assert p.cost_price == Decimal("18000") and p.selling_price == Decimal("30000") and p.stock_quantity == 0
    assert r["product"]["stock_in_url"].endswith(f"?product={p.pk}")
    # Stock in opens that exact variant.
    assert f'value="{p.pk}" data-serial="0" selected' in c.get(r["product"]["stock_in_url"]).content.decode()

    svc.receive_stock(business=business, product_id=p.pk, quantity="3", unit_cost="18000", user=None)
    res = svc.sell(business=business, user=None, lines=[{"product_id": p.pk, "quantity": "1"}], payment_method="cash")
    p.refresh_from_db()
    assert p.stock_quantity == Decimal("2")
    sale = RetailSale.objects.get(business=business, product=p)
    assert sale.profit == Decimal("12000") and sale.total_amount == Decimal("30000")
    report = c.get(reverse("mixed_retail:reports")).content.decode()
    assert "12,000" in report
    assert res["receipt_ref"]


def test_one_price_for_all_variants(on):
    c, _ = _shop(["clothing-fashion"])
    d = _dept("clothing-fashion")
    r = _save(c, d, _arsenal(c, d)).json()
    assert r["product"]["name"] == "Arsenal jersey"


def test_double_tap_and_duplicates(on):
    c, business = _shop(["clothing-fashion"])
    d = _dept("clothing-fashion")
    a = _arsenal(c, d)
    r1 = _save(c, d, a, {"kit": "Home", "size": "L"}, token="same").json()
    r2 = _save(c, d, a, {"kit": "Home", "size": "L"}, token="same").json()
    assert r1 == r2 and RetailProduct.objects.filter(business=business).count() == 1
    r3 = _save(c, d, a, {"kit": "Home", "size": "L"}, token="other").json()
    assert r3["exists"] and r3["product"]["id"] == r1["product"]["id"]
    # Update prices on the exact match only when asked.
    r4 = _save(c, d, a, {"kit": "Home", "size": "L"}, sell="32000", token="u", update=r1["product"]["id"]).json()
    assert r4["ok"] and not r4["created"] and RetailProduct.objects.get(pk=r1["product"]["id"]).selling_price == 32000
    # A different size or kit stays distinct.
    _save(c, d, a, {"kit": "Home", "size": "XL"}, token="xl")
    _save(c, d, a, {"kit": "Away", "size": "L"}, token="away")
    assert RetailProduct.objects.filter(business=business).count() == 3


def test_same_jersey_from_either_department_is_one_product(on):
    c, business = _shop(["clothing-fashion", "sports-fitness"])
    a = _arsenal(c, _dept("clothing-fashion"))
    _save(c, _dept("clothing-fashion"), a, {"kit": "Home", "size": "M"}, token="a")
    r = _save(c, _dept("sports-fitness"), _arsenal(c, _dept("sports-fitness")), {"kit": "Home", "size": "M"}, token="b").json()
    assert r["exists"] and RetailProduct.objects.filter(business=business).count() == 1


def test_more_sizes_only_what_is_confirmed(on):
    c, business = _shop(["clothing-fashion"])
    d = _dept("clothing-fashion")
    r = _save(c, d, _arsenal(c, d), {"kit": "Home", "size": "L"}).json()
    out = c.post(reverse("mixed_retail:pick_sizes"), {"product": r["product"]["id"],
                                                     "sizes": json.dumps(["M", "XL", "L", "Bogus"])}).json()
    names = sorted(p["name"] for p in out["created"])
    assert names == ["Arsenal · Home jersey · M", "Arsenal · Home jersey · XL"]
    assert all(p["sell"] == "30000.00" and p["stock"] == "0" for p in out["created"])
    assert RetailProduct.objects.filter(business=business).count() == 3


def test_failed_save_then_retry(on):
    c, business = _shop(["general-goods"])
    d = _dept("general-goods")
    sugar = next(i for i in _items(c, d)["items"] if i["name"] == "Sugar · 2 kg")
    bad = _save(c, d, sugar, cost="", sell="2000", token="r")
    assert bad.status_code == 200 and bad.json()["ok"] is False
    assert "cost" in bad.json()["fields"]  # unknown cost is not zero cost
    assert "cost" in _save(c, d, sugar, cost="abc", sell="2000", token="r").json()["fields"]
    assert not RetailProduct.objects.filter(business=business).exists()
    ok = _save(c, d, sugar, cost="1500", sell="2000", token="r").json()
    assert ok["ok"] and ok["product"]["name"] == "Sugar · 2 kg" and ok["product"]["unit"] == "pack"


def test_below_cost_is_allowed_but_flagged(on):
    c, _ = _shop(["general-goods"])
    d = _dept("general-goods")
    sugar = next(i for i in _items(c, d)["items"] if i["name"] == "Sugar · 1 kg")
    r = _save(c, d, sugar, cost="2000", sell="1800").json()
    assert r["ok"] and r["below_cost"] is True


def test_opening_stock_is_optional_and_recorded_through_stock_in(on):
    c, _ = _shop(["office-stationery"])
    d = _dept("office-stationery")
    pen = next(i for i in _items(c, d)["items"] if i["name"] == "Ballpoint pen · Blue")
    r = _save(c, d, pen, cost="150", sell="300", opening="24").json()
    p = RetailProduct.objects.get(pk=r["product"]["id"])
    assert p.stock_quantity == 24 and p.cost_price == 150


def test_custom_item_legacy_suggestion_and_service(on):
    c, business = _shop(["kitchenware", "services-non-stock"])
    k = _dept("kitchenware")
    plate = next(i for i in _items(c, k)["items"] if i["name"] == "Plate")
    r = _save(c, k, plate, cost="500", sell="900", name="Plate").json()
    assert r["product"]["name"] == "Plate"
    own = _save(c, k, {"template_id": None, "preset": {}}, cost="100", sell="200", name="Wooden spoon").json()
    assert own["product"]["name"] == "Wooden spoon"
    s = _dept("services-non-stock")
    repair = next(i for i in _items(c, s)["items"] if i["name"] == "Phone repair")
    svc_r = _save(c, s, repair, cost="", sell="5000", opening="9").json()
    p = RetailProduct.objects.get(pk=svc_r["product"]["id"])
    assert p.unit == "service" and p.stock_quantity == 0


def test_recent_items_come_first(on):
    c, _ = _shop(["general-goods"])
    d = _dept("general-goods")
    rice = next(i for i in _items(c, d)["items"] if i["name"] == "Rice · 5 kg")
    _save(c, d, rice, cost="9000", sell="11000")
    first = _items(c, d)["items"][0]
    assert first["recent"] and first["name"] == "Rice · 5 kg"
    # The lead tile for the same item steps aside (no duplicate tile).
    assert [i["name"] for i in _items(c, d, limit=48)["items"]].count("Rice · 5 kg") == 1


def test_cross_business_access_is_refused(on):
    c, business = _shop(["general-goods"])
    other_c, other = _shop(["general-goods"])
    d = _dept("general-goods")
    sugar = next(i for i in _items(c, d)["items"] if i["name"] == "Sugar · 1 kg")
    theirs = _save(other_c, d, sugar, cost="1", sell="2").json()["product"]["id"]
    # Their product never appears as my match and I cannot add sizes to it.
    m = c.get(reverse("mixed_retail:pick_match"), {"template": sugar["template_id"],
                                                   "preset": json.dumps(sugar["preset"])}).json()
    assert m["match"] is None
    assert c.post(reverse("mixed_retail:pick_sizes"), {"product": theirs, "sizes": "[]"}).status_code == 404
    # A department this business has not enabled cannot be saved into.
    private = RetailDepartment.objects.create(business=other, name="Secret", slug="secret", is_enabled=True)
    assert "dept" in _save(c, private, sugar).json()["fields"]


def test_compose_name_rules():
    from catalog.models import Template

    j = pick.jersey_template()
    assert pick.compose_name(j, {"team": "Arsenal"}, {"kit": "Home", "size": "L"}) == "Arsenal · Home jersey · L"
    assert pick.compose_name(j, {"team": "Arsenal"}, {}) == "Arsenal jersey"
    # A size letter is never mistaken for part of a team name.
    assert pick.compose_name(j, {"team": "Liverpool"}, {"kit": "Home", "size": "L"}) == "Liverpool · Home jersey · L"
    assert pick.compose_name(j, {"team": "Silver Strikers"}, {"size": "S"}) == "Silver Strikers jersey · S"
    a4 = Template.objects.get(name="A4 printing paper 80gsm")
    assert pick.compose_name(a4, {"gsm": "80"}, {}) == "A4 printing paper 80gsm"


@pytest.mark.critical
def test_every_device_configuration_is_browsable_and_searchable(on):
    from inventory.phone_catalog_seed import FLAGSHIP_PHONES
    from inventory.electronics_catalog_seed import LAPTOP_TEMPLATES
    from inventory.retail_suggestions import devices
    from inventory.models_mixed_retail import RetailProductTemplate

    c, business = _shop(["electronics", "furniture"])
    d = _dept("electronics")
    actual = []
    for kind in ("phones", "laptops"):
        offset = 0
        while True:
            page = _items(c, d, collection=kind, limit=48, offset=offset)
            assert page["brands"] and all(i["kind"] == kind[:-1] and i["template_id"] for i in page["items"])
            actual.extend(page["items"])
            if not page["has_more"]:
                break
            offset += 48
    assert len(set(i["key"] for i in actual)) == len(actual) == len(devices())
    for phone in FLAGSHIP_PHONES:
        assert any(i["kind"] == "phone" and phone["model"].casefold() in i["name"].casefold()
                   and i["preset"].get("ram") == f'{phone["ram"]}GB'
                   and i["preset"].get("storage") == f'{phone["rom"]}GB' for i in actual), phone
    for laptop in LAPTOP_TEMPLATES:
        assert any(i["kind"] == "laptop" and laptop["model_name"] in i["name"] and
                   i["preset"]["cpu"] == laptop["cpu"] and i["preset"]["ram"] == laptop["ram_str"]
                   and i["preset"]["storage"] == laptop["storage_str"] for i in actual), laptop
    assert not _items(c, _dept("furniture"), collection="phones")["items"]
    assert _items(c, d, q="Samsung", offset=8)["items"]
    assert {i["group"] for i in _items(c, d, collection="laptops", group="Dell")["items"]} == {"Dell"}
    assert set(devices()).issubset(set(RetailProductTemplate.objects.filter(department=d).values_list("name", flat=True)))
    assert not RetailProduct.objects.filter(business=business).exists()
    laptop = _items(c, d, q="Latitude 5420 512GB")["items"][0]
    saved = _save(c, d, laptop, cost="500000", sell="700000").json()
    p = RetailProduct.objects.get(business=business, pk=saved["product"]["id"])
    assert p.brand == "Dell" and p.model_number == "Latitude 5420" and p.track_serials
    assert p.stock_quantity == 0 and p.cost_price == 500000 and p.variant["ram"] == "16GB"


@pytest.mark.critical
def test_legacy_picker_and_department_expansion_are_store_safe():
    from inventory.retail_suggestions import SUGGESTIONS, templates_for
    from inventory.models_mixed_retail import RetailProductTemplate
    c, business = _shop(["electronics", "furniture"])
    own = RetailDepartment.objects.create(business=business, slug="own", name="Custom")
    before = RetailProductTemplate.objects.count()
    seed_mixed_retail_catalog()
    assert RetailProductTemplate.objects.count() == before
    assert not RetailProductTemplate.objects.filter(department=own).exists()
    for slug in SUGGESTIONS:
        actual = set(n.casefold() for n in RetailProductTemplate.objects.filter(
            department=_dept(slug)).values_list("name", flat=True))
        assert all(n.casefold() in actual for n, u in templates_for(slug))
    api = reverse("mixed_retail:api_product_templates")
    rows = c.get(api, {"dept_id": _dept("electronics").pk}).json()["templates"]
    assert any(i.get("model") == "Latitude 5420" and i["kind"] == "laptop" for i in rows)
    furniture = c.get(api, {"dept_id": _dept("furniture").pk}).json()["templates"]
    assert any(i["name"] == "Bunk bed" for i in furniture)
    assert not any(i.get("model") for i in furniture)
    assert c.get(reverse(ADD), {"dept": _dept("electronics").pk, "classic": "1"}).status_code == 200
    assert not RetailProduct.objects.filter(business=business).exists()
