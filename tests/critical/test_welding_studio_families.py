"""Welding Design Studio stage 2 (owner brief 2026-12-18): bunk beds, wardrobes, chairs, sliding gates,
doors, railings, fencing, tank stands, solar frames, carports/canopies/pergolas; saved designs,
favourites, compare, quote versions and the PDF cutting sheet."""
import pytest
from django.urls import reverse

from inventory.services import welding_cad as w

pytestmark = pytest.mark.critical
NEW = ["bunk_bed", "wardrobe", "chair", "sliding_gate", "door", "railing", "fence", "tank_stand", "solar_mount", "shelter"]


def _cut(r, name):
    return next((c for c in r["cut_list"] if c["name"] == name), None)


def _line(r, code):
    return next((ln for ln in r["lines"] if ln["code"] == code), None)


@pytest.mark.parametrize("design", NEW)
def test_new_families_build_draw_and_cost(design):
    r = w.estimate(design, {})
    assert "error" not in r and r["cut_list"] and r["plan"] and r["svg"].startswith("<svg")
    assert r["counts"]["labour_hours"] > 0


def test_nothing_left_in_coming_next():
    assert w.NOT_YET == []
    families = {p[2] for p in w.PRESETS.values()}
    assert set(NEW) <= families


@pytest.mark.parametrize("design,structural", [("tank_stand", True), ("shelter", True), ("solar_mount", True),
                                               ("railing", True), ("bunk_bed", True), ("wardrobe", False), ("chair", False)])
def test_structural_notice_where_people_or_weight_are_carried(design, structural):
    r = w.estimate(design, {})
    assert r["structural"] is structural and (("engineer" in r["structural_note"]) is structural)


def test_bunk_bed_two_decks_ladder_and_guard():
    r = w.estimate("bunk_bed", {"length": 1900, "width": 900, "bottom_h": 300, "deck_gap": 1000, "guard_h": 400, "slats": 10})
    assert _cut(r, "Post")["qty"] == 4 and _cut(r, "Post")["length"] == 1700
    assert _cut(r, "Slat")["qty"] == 20
    assert _cut(r, "Ladder rung")["qty"] >= 3 and _cut(r, "Guard rail (wall side)")


def test_sliding_gate_track_vs_cantilever():
    track = w.estimate("sliding_gate", {"width": 4000, "kind": "track"})
    cant = w.estimate("sliding_gate", {"width": 4000, "kind": "cantilever", "motor": "yes"})
    assert _cut(track, "Ground track (inverted angle)")["length"] == 2 * 4200 and _line(track, "V_WHEEL")
    assert _cut(cant, "Ground track (inverted angle)") is None and _line(cant, "CANTILEVER_ROLLER")
    assert track["facts"]["gate_len"] == "4200 mm" and cant["facts"]["gate_len"] == "5600 mm"
    assert _line(cant, "GEAR_RACK_M")["qty"] == 6  # 5.6 m, bought in whole metres


def test_doors_infill_and_hardware():
    bars = w.estimate("door", {"style": "bars"})
    glass = w.estimate("door", {"style": "glass", "leaves": 2, "width": 1500})
    half = w.estimate("door", {"style": "half"})
    assert _cut(bars, "Vertical bar") and not any(ln["code"].startswith("GLASS") for ln in bars["lines"])
    assert _line(glass, "GLASS_6MM_M2") and _line(glass, "HINGE_DOOR")["qty"] == 6 and _line(glass, "TOWER_BOLT")
    assert _cut(half, "Vertical bar") and any(ln["unit"] == "sheet" for ln in half["lines"])


def test_railing_child_safe_gaps_and_stair_slope():
    flat = w.estimate("railing", {"length": 3000, "spacing": 100, "post_every": 1200})
    assert _cut(flat, "Post")["qty"] == 4 and _line(flat, "BASE_PLATE_150")["qty"] == 4
    wide = w.estimate("railing", {"spacing": 150})
    assert any("100 mm" in n for n in wide["notes"])
    stair = w.estimate("railing", {"kind": "stair", "length": 3000, "pitch": 35})
    assert _cut(stair, "Handrail")["length"] == pytest.approx(round(3000 / 0.8192), abs=2)


def test_fence_panels_posts_and_footings():
    r = w.estimate("fence", {"length": 12000, "panel_w": 2400, "infill": "mesh"})
    assert r["facts"]["panels"] == 5 and r["facts"]["posts"] == 6
    assert _line(r, "WELDED_MESH_M2") and _line(r, "CEMENT_BAG")["qty"] == 3


def test_tank_stand_load_and_platform():
    r = w.estimate("tank_stand", {"tank": "5000", "height": 3000})
    assert "5,110 kg" in r["facts"]["load"] and _cut(r, "Leg")["qty"] == 4 and _cut(r, "Cross brace")
    assert _line(r, "ANCHOR_BOLT_M16")["qty"] == 16


def test_solar_frame_clamps():
    r = w.estimate("solar_mount", {"panels": 6, "rows": 1})
    assert _line(r, "END_CLAMP")["qty"] == 4 and _line(r, "MID_CLAMP")["qty"] == 10


def test_shelter_roof_and_pergola_has_no_roof():
    car = w.estimate("shelter", {"kind": "carport", "width": 5500, "depth": 5500, "fall": 600})
    perg = w.estimate("shelter", {"kind": "pergola"})
    can = w.estimate("shelter", {"kind": "canopy"})
    assert _line(car, "ROOF_SHEET_M2") and not _line(perg, "ROOF_SHEET_M2")
    assert _cut(can, "Post (back)") is None and _cut(can, "Wall plate")
    flat = w.estimate("shelter", {"fall": 100})
    assert any("5°" in n for n in flat["notes"])


def test_bolt_sizes_never_share_a_price():
    codes = {ln["code"] for d in NEW for ln in w.estimate(d, {})["lines"]}
    assert "ANCHOR_BOLT" not in codes and "BASE_PLATE" not in codes


# ------------------------------------------------------------------ screens
@pytest.fixture
def welder(db):
    from inventory.business_kinds import BusinessKind
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, biz, loc = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    return setup_authenticated_client(user, biz, loc), biz, user


def test_save_star_compare_delete(welder):
    from inventory.models_welding import WeldingSavedDesign

    c, biz, _ = welder
    url = reverse("verticals:welding_design_saved")
    c.post(url, {"action": "save", "design": "steel_window", "cols": "2", "rows": "2", "save_name": "Banda bedroom"})
    c.post(url, {"action": "save", "design": "steel_window", "cols": "3", "rows": "3", "preset": "win_9"})
    a, b = WeldingSavedDesign.objects.filter(business=biz).order_by("id")
    assert a.name == "Banda bedroom" and b.name == "9-pane (3×3)" and a.params["cols"] == "2"
    c.post(url, {"action": "star", "id": b.id})
    b.refresh_from_db()
    assert b.favourite
    html = c.get(reverse("verticals:welding_simulations")).content.decode()
    assert 'data-testid="welding-saved-designs"' in html and "Banda bedroom" in html
    cmp = c.get(reverse("verticals:welding_design_compare"), {"id": [a.id, b.id]}).content.decode()
    assert cmp.count('class="cmp-col') == 2 and "Banda bedroom" in cmp
    c.post(url, {"action": "delete", "id": a.id})
    assert not WeldingSavedDesign.objects.filter(id=a.id).exists()


def test_saved_designs_are_per_business(welder):
    from inventory.business_kinds import BusinessKind
    from inventory.models_welding import WeldingSavedDesign
    from tests.critical.conftest import bootstrap_business_with_user

    c, biz, _ = welder
    _, other, _ = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    theirs = WeldingSavedDesign.objects.create(business=other, name="Secret", design="gate", params={})
    assert c.post(reverse("verticals:welding_design_saved"), {"action": "delete", "id": theirs.id}).status_code == 404
    cmp = c.get(reverse("verticals:welding_design_compare"), {"id": [theirs.id]}).content.decode()
    assert "Secret" not in cmp
    assert WeldingSavedDesign.objects.filter(id=theirs.id).exists()


def test_quote_versions_keep_the_original(welder):
    from inventory.models_welding import WeldingQuote

    c, biz, _ = welder
    to_quote = reverse("verticals:welding_design_to_quote")
    c.post(to_quote, {"design": "door", "style": "bars", "customer_name": "Phiri", "customer_phone": "0999"})
    v1 = WeldingQuote.objects.get(business=biz)
    r = c.get(reverse("verticals:welding_quote_revise", args=[v1.id]))
    assert r.status_code == 302 and "revise=" in r["Location"]
    page = c.get(r["Location"]).content.decode()
    assert 'data-testid="welding-revising"' in page and "version 2" in page
    c.post(to_quote, {"design": "door", "style": "glass", "customer_name": "", "revises": v1.id})
    c.post(to_quote, {"design": "door", "style": "sheet", "customer_name": "", "revises": v1.id})
    v2, v3 = WeldingQuote.objects.filter(business=biz, revision_of=v1).order_by("version")
    assert (v2.version, v3.version) == (2, 3) and v2.customer_name == "Phiri" and v2.customer_phone == "0999"
    v1.refresh_from_db()
    assert v1.specs["dimensions"]["style"] == "bars" and v1.version == 1
    detail = c.get(f"/verticals/welding/quotes/{v3.id}/").content.decode()
    assert 'data-testid="quote-versions"' in detail and v1.quote_number in detail


def test_cannot_revise_another_business_quote(welder):
    from inventory.business_kinds import BusinessKind
    from inventory.models_welding import WeldingQuote
    from tests.critical.conftest import bootstrap_business_with_user

    c, biz, _ = welder
    _, other, _ = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    theirs = WeldingQuote.objects.create(business=other, customer_name="X", specs={"source": "design_studio", "design": "gate"})
    assert c.get(reverse("verticals:welding_quote_revise", args=[theirs.id])).status_code == 404
    r = c.post(reverse("verticals:welding_design_to_quote"), {"design": "gate", "customer_name": "", "revises": theirs.id})
    assert r.status_code == 404
    assert c.get(reverse("verticals:welding_cut_sheet"), {"quote": theirs.id}).status_code == 404


def test_cutting_sheet_pdf(welder):
    from inventory.models_welding import WeldingQuote

    c, biz, _ = welder
    r = c.get(reverse("verticals:welding_cut_sheet"), {"preset": "gate_sliding"})
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content[:4] == b"%PDF"
    add = reverse("verticals:welding_design_basket")
    c.post(add, {"action": "add", "design": "steel_window", "qty": "4"})
    c.post(add, {"action": "add", "design": "railing", "qty": "1"})
    c.post(reverse("verticals:welding_design_to_quote"), {"from_list": "1", "customer_name": "Lodge"})
    q = WeldingQuote.objects.get(business=biz)
    r = c.get(reverse("verticals:welding_cut_sheet"), {"quote": q.id})
    assert r.status_code == 200 and r.content[:4] == b"%PDF" and len(r.content) > 3000
