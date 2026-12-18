"""Welding parametric studio (owner brief 2026-12-18): glazed windows, furniture, shelving,
catalogue, units, finishes, views, several designs in one quote."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.services import welding_cad as w

pytestmark = pytest.mark.critical


def _line(r, code):
    return next((ln for ln in r["lines"] if ln["code"] == code), None)


@pytest.mark.parametrize("key", list(w.PRESETS))
def test_every_catalogue_design_builds_and_draws(key):
    design, params = w.preset_params(key)
    r = w.estimate(design, params)
    assert "error" not in r, r.get("error")
    assert r["svg"].startswith("<svg") and r["svg_render"].startswith("<svg")
    assert r["cut_list"] and r["plan"]
    assert w.preset_thumb(key).startswith("<svg")


@pytest.mark.parametrize("cols,rows", [(1, 1), (2, 1), (1, 2), (3, 1), (2, 2), (3, 2), (4, 2), (3, 3), (4, 3), (4, 4)])
def test_window_panes_match_rows_times_columns(cols, rows):
    r = w.estimate("steel_window", {"width": 1600, "height": 1600, "cols": cols, "rows": rows, "opening": "fixed"})
    assert r["facts"]["panes"] == cols * rows
    cut = {c["name"]: c for c in r["cut_list"]}
    assert cut.get("Mullion (upright divider)", {"qty": 0})["qty"] == cols - 1
    # transoms are cut between mullions: one piece per column per divider row
    assert cut.get("Transom (cross divider)", {"qty": 0})["qty"] == (rows - 1) * cols


def test_window_pane_and_glass_sizes_from_geometry():
    # 1200 wide, 25 frame each side, one 25 mullion: (1200 - 50 - 25) / 2 = 562.5 clear; glass 4 mm smaller
    r = w.estimate("steel_window", {"width": 1200, "height": 1200, "cols": 2, "rows": 2, "frame": "TUBE_25x25", "divider": "TEE_25x25"})
    assert r["facts"]["pane_size"] == "558×558 mm"
    glass = _line(r, "GLASS_4MM_M2")
    assert glass["unit"] == "m²" and glass["qty"] == pytest.approx(4 * 0.558 * 0.558, abs=0.01)


def test_glass_panes_are_not_security_bars():
    win = w.estimate("steel_window", {"cols": 3, "rows": 3})
    grille = w.estimate("window", {})
    assert _line(win, "GLASS_4MM_M2") and not any(c["name"] == "Vertical bar" for c in win["cut_list"])
    assert not any(ln["code"].startswith("GLASS") for ln in grille["lines"])


def test_opening_sections_and_fittings():
    cas = w.estimate("steel_window", {"cols": 3, "rows": 2, "opening": "casement", "openers": 2})
    assert cas["facts"]["opening"] == 2 and _line(cas, "HINGE_WINDOW")["qty"] == 2
    fixed = w.estimate("steel_window", {"cols": 3, "rows": 2, "opening": "fixed", "openers": 4})
    assert fixed["facts"]["opening"] == 0 and _line(fixed, "HINGE_WINDOW") is None
    sl = w.estimate("steel_window", {"cols": 2, "rows": 1, "opening": "sliding", "openers": 1})
    assert _line(sl, "SLIDING_ROLLER")["qty"] == 2
    many = w.estimate("steel_window", {"cols": 2, "rows": 1, "openers": 9})
    assert many["facts"]["opening"] == 2 and any("can open" in n for n in many["notes"])


def test_too_many_panes_asks_instead_of_drawing_nonsense():
    r = w.estimate("steel_window", {"width": 600, "height": 600, "cols": 12, "rows": 12})
    assert "error" in r and "120 mm" in r["error"]


def test_units_cm_and_m_convert_to_mm():
    mm = w.estimate("table", {"length": 1400, "width": 700, "height": 750})
    cm = w.estimate("table", {"length": 140, "width": 70, "height": 75, "units": "cm"})
    m = w.estimate("table", {"length": "1.4", "width": "0.7", "height": "0.75", "units": "m"})
    assert mm["values"]["length"] == cm["values"]["length"] == m["values"]["length"] == 1400
    assert mm["cut_list"] == cm["cut_list"] == m["cut_list"]


def test_table_tops_and_shelf():
    glass = w.estimate("table", {"length": 1100, "width": 600, "top": "glass", "top_mm": 10, "shelf": "yes"})
    g = _line(glass, "GLASS_10MM_M2")
    assert g["qty"] == pytest.approx(1.12 * 0.62 + (1100 - 80) * (600 - 80) / 1e6, abs=0.02)
    assert _line(glass, "GLASS_PAD")["qty"] == 8  # merged into one line
    steel = w.estimate("table", {"top": "steel", "legs": 6})
    assert _line(steel, "SHEET_1.5") and next(c for c in steel["cut_list"] if c["name"] == "Leg")["qty"] == 6


def test_shelving_levels_and_open_rack():
    r = w.estimate("shelf", {"shelves": 5, "top": "wood", "top_mm": 18})
    assert next(c for c in r["cut_list"] if c["name"] == "Shelf rail (front/back)")["qty"] == 10
    assert _line(r, "TIMBER_BOARD_M2")["qty"] == pytest.approx(5 * 0.85 * 0.3, abs=0.01)
    rack = w.estimate("shelf", {"shelves": 3, "top": "none"})
    assert not _line(rack, "TIMBER_BOARD_M2") and any(c["name"] == "Support bar" for c in rack["cut_list"])


def test_finish_changes_paint_lines_and_colour():
    black = w.estimate("gate", {"finish": "matte_black"})
    galv = w.estimate("gate", {"finish": "galvanised"})
    assert any("matte black" in ln["name"] for ln in black["lines"])
    assert _line(galv, "GALVANISING_JOB") and not any(ln["code"].startswith("PAINT_GLOSS") for ln in galv["lines"])
    assert w.FINISHES["matte_black"][1] in black["svg_render"] and w.FINISHES["galvanised"][1] in galv["svg_render"]


def test_views_and_dimensions_stay_on_top():
    r = w.estimate("table", {})
    assert set(r["views"]) == {"front", "side", "top"}
    assert "1200 mm" in r["views"]["front"] and "600 mm" in r["views"]["side"]
    # dimension text is drawn after the members, in dark ink, in the finished-look drawing too
    assert r["svg_render"].rindex("<text") > r["svg_render"].rindex("data-member")
    assert w.estimate("steel_window", {})["views"] == {}  # flat elevations have one view


def test_quantity_shares_one_cutting_plan():
    one = w.estimate("steel_window", {"cols": 2, "rows": 2})
    ten = w.estimate("steel_window", {"cols": 2, "rows": 2}, qty=10)
    tube1 = _line(one, "TUBE_25x25")["qty"]
    tube10 = _line(ten, "TUBE_25x25")["qty"]
    assert tube10 < 10 * tube1  # offcuts of one window feed the next
    assert next(c for c in ten["cut_list"] if c["name"] == "Frame side")["qty"] == 20


def test_multi_design_quote_combines_lines_and_rounds_once():
    m = w.estimate_many([
        {"design": "steel_window", "params": {"cols": 2, "rows": 2}, "qty": 10, "label": "4-pane"},
        {"design": "steel_window", "params": {"cols": 3, "rows": 3}, "qty": 6, "label": "9-pane"},
        {"design": "gate", "params": {"width": 1000, "height": 2100, "leaves": 1}, "qty": 2, "label": "Door"},
    ])
    assert [(i["label"], i["qty"]) for i in m["items"]] == [("4-pane", 10), ("9-pane", 6), ("Door", 2)]
    assert _line(m, "HINGE_WINDOW")["qty"] == 32  # 2 opening sashes x 16 windows
    sil = _line(m, "SILICONE_TUBE")["qty"]
    assert isinstance(sil, int) and sil < 32  # not rounded up per window
    assert m["items"][0]["thumb"].startswith("<svg")


def test_unknown_prices_stay_unknown():
    r = w.estimate("steel_window", {}, prices={"TUBE_25x25": (Decimal("9000"), True, None)}, labour_rate=3000)
    assert _line(r, "TUBE_25x25")["total"] == Decimal("9000.00")
    assert _line(r, "GLASS_4MM_M2")["total"] is None and not r["complete"]
    assert r["materials_cost"] == Decimal("9000.00")


# ------------------------------------------------------------------ screens
@pytest.fixture
def welder(db):
    from inventory.business_kinds import BusinessKind
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, biz, loc = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    return setup_authenticated_client(user, biz, loc), biz, user


def test_studio_catalogue_and_preset(welder):
    c, biz, _ = welder
    html = c.get(reverse("verticals:welding_simulations") + "?preset=win_9").content.decode()
    assert 'data-testid="welding-design-catalogue"' in html and "9-pane (3×3)" in html
    assert "Coffee table" in html and "Shop front grille" in html
    assert 'name="cols"' in html and 'data-view="technical"' in html
    part = c.get(reverse("verticals:welding_simulations") + "?design=steel_window&cols=12&rows=12&width=600&height=600&partial=1").content.decode()
    assert 'data-testid="welding-design-error"' in part


def test_quote_list_to_one_quote(welder):
    from inventory.models_welding import WeldingQuote

    c, biz, _ = welder
    add = reverse("verticals:welding_design_basket")
    c.post(add, {"action": "add", "design": "steel_window", "cols": "2", "rows": "2", "qty": "10", "label": "4-pane"})
    c.post(add, {"action": "add", "design": "steel_window", "cols": "3", "rows": "3", "qty": "6", "label": "9-pane"})
    c.post(add, {"action": "add", "design": "table", "qty": "1"})
    c.post(add, {"action": "remove", "index": "2"})
    html = c.get(reverse("verticals:welding_simulations")).content.decode()
    assert "10 × 4-pane" in html and "6 × 9-pane" in html and "Table / desk" not in html.split("welding-design-basket")[1][:2000]
    r = c.post(reverse("verticals:welding_design_to_quote"), {"from_list": "1", "customer_name": "Banda Lodge", "labour_rate": "3000"})
    q = WeldingQuote.objects.get(business=biz)
    assert r.status_code == 302 and q.customer_name == "Banda Lodge"
    assert q.specs["design"] == "multi" and [i["qty"] for i in q.specs["items"]] == [10, 6]
    assert q.line_items.filter(material_name__icontains="glass").exists()
    assert "Quote list" not in c.get(reverse("verticals:welding_simulations")).content.decode()  # emptied


def test_quote_list_is_per_business(welder):
    from inventory.business_kinds import BusinessKind
    from tests.critical.conftest import bootstrap_business_with_user, set_active_business
    from tenants.models import Membership

    c, biz, user = welder
    c.post(reverse("verticals:welding_design_basket"), {"action": "add", "design": "gate", "qty": "2"})
    assert "Quote list" in c.get(reverse("verticals:welding_simulations")).content.decode()
    _, other, _ = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    Membership.objects.create(user=user, business=other, role="MANAGER", status="ACTIVE")
    set_active_business(c, other)
    assert "Quote list" not in c.get(reverse("verticals:welding_simulations")).content.decode()
