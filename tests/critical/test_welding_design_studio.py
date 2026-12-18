"""Welding design studio (owner, 2026-12-18): real geometry, real cut plan, simulation -> editable quote."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models_welding import WeldingMaterial, WeldingMaterialStockMove, WeldingQuote
from inventory.services import welding_cad
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical]


def _client():
    user, business, location = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


@pytest.mark.parametrize("design", ["bed", "window", "gate"])
def test_every_cut_fits_its_stock_length_and_every_piece_is_planned(design):
    r = welding_cad.estimate(design, {})
    for code, p in r["plan"].items():
        for bar in p["bars"]:
            used = sum(length for length, _ in bar) + welding_cad.KERF * (len(bar) - 1)
            assert used <= p["stock"], (code, bar)
        planned = sum(len(b) for b in p["bars"])
        assert planned == sum(c["qty"] for c in r["cut_list"] if c["code"] == code)
    assert "<svg" in r["svg"] and "</svg>" in r["svg"]


def test_bed_geometry_follows_the_dimensions():
    r = welding_cad.estimate("bed", {"length": "2000", "width": "900", "slats": "12", "head_height": "0", "foot_height": "0"})
    parts = {c["name"]: c for c in r["cut_list"]}
    assert parts["Side rail"]["length"] == 2000 and parts["Side rail"]["qty"] == 2
    assert parts["Slat"]["qty"] == 12 and parts["Slat"]["length"] == 900 - 2 * 40
    assert "Centre rail" not in parts  # a single bed needs no centre rail
    assert not any("Headboard" in n for n in parts)
    wide = {c["name"] for c in welding_cad.estimate("bed", {"width": "1830"})["cut_list"]}
    assert "Centre rail" in wide and "Centre leg" in wide


def test_window_bar_gaps_never_exceed_the_spacing():
    r = welding_cad.estimate("window", {"width": "1500", "height": "1200", "spacing": "100"})
    bars = next(m for m in r["members"] if m.name == "Vertical bar")
    xs = sorted(seg[0][0] for seg in bars.segs)
    frame = 25
    edges = [frame] + xs + [1500 - frame]
    gaps = [b - a - 20 for a, b in zip(edges, edges[1:])]  # minus the 20 mm bar
    assert max(gaps) <= 100


def test_gate_counts_sheets_by_panel_not_by_area():
    r = welding_cad.estimate("gate", {"width": "3000", "leaves": "2", "sheet_height": "900"})
    sheet = next(l for l in r["lines"] if l["code"] == "SHEET_0.8")
    assert sheet["qty"] == 2  # two 1.4 m panels can't share one 2.4 x 1.2 m sheet
    hinges = next(l for l in r["lines"] if l["code"] == "HINGE_5IN")
    assert hinges["qty"] == 4


def test_long_pieces_are_flagged_as_joined():
    r = welding_cad.estimate("gate", {"width": "6400", "leaves": "1"})
    assert r["plan"]["TUBE_50x50"]["joined"]


def test_out_of_range_inputs_are_clamped_and_reported():
    r = welding_cad.estimate("window", {"width": "99999", "height": "abc"})
    assert r["values"]["width"] == 4000 and r["values"]["height"] == 1200 and r["notes"]


def test_unknown_price_is_unknown_not_zero_and_labour_needs_a_rate():
    r = welding_cad.estimate("bed", {}, prices={})
    assert r["materials_cost"] == 0 and len(r["unknown_lines"]) == len(r["lines"])
    assert r["labour_cost"] is None and not r["complete"]
    r2 = welding_cad.estimate("bed", {}, prices={l["code"]: (Decimal("100"), True, None) for l in r["lines"]},
                              labour_rate="2000", margin_pct="20")
    assert r2["complete"] and r2["labour_cost"] == Decimal(str(r2["counts"]["labour_hours"])) * 2000
    assert r2["price"] == (r2["materials_cost"] + r2["labour_cost"]) * Decimal("1.2")


@pytest.mark.django_db
def test_studio_page_renders_and_updates_in_place():
    c, b = _client()
    html = c.get(reverse("verticals:welding_simulations") + "?design=gate").content.decode()
    for tid in ("welding-design-studio", "welding-design-drawing", "welding-design-cutlist",
                "welding-design-stockplan", "welding-design-materials", "welding-design-quote"):
        assert f'data-testid="{tid}"' in html
    part = c.get(reverse("verticals:welding_simulations") + "?design=window&partial=1").content.decode()
    assert 'data-testid="welding-design-result"' in part and "<html" not in part.lower()


@pytest.mark.django_db
def test_studio_uses_the_workshops_own_cost():
    c, b = _client()
    c.get(reverse("verticals:welding_simulations"))  # seeds the material list
    m = WeldingMaterial.objects.get(business=b, code="TUBE_40x40")
    WeldingMaterialStockMove.objects.create(material=m, move_type="in", quantity=Decimal("2"), unit_cost_mwk=Decimal("21000"))
    html = c.get(reverse("verticals:welding_simulations") + "?design=bed&partial=1").content.decode()
    assert "21,000" in html


@pytest.mark.django_db
def test_make_quote_creates_an_editable_draft_with_lines_labour_and_markup():
    c, b = _client()
    r = c.post(reverse("verticals:welding_design_to_quote"),
               {"design": "gate", "customer_name": "Siles Manda", "customer_phone": "0990", "width": "3200",
                "labour_rate": "2500", "margin_pct": "30"})
    q = WeldingQuote.objects.get(business=b)
    assert r.status_code == 302 and r["Location"] == f"/verticals/welding/quotes/{q.pk}/"
    assert q.status == "draft" and q.customer_name == "Siles Manda" and q.specs["dimensions"]["width"] == 3200
    assert q.line_items.count() >= 6 and q.costs.filter(cost_type="labour").exists()
    assert q.costs.filter(cost_type="profit").exists() and q.total == q.subtotal + q.costs.get(cost_type="profit").amount
    assert q.line_items.filter(material__isnull=False).exists()  # linked to the workshop's materials
    page = c.get(f"/verticals/welding/quotes/{q.pk}/")
    assert page.status_code == 200


@pytest.mark.django_db
def test_make_quote_needs_a_customer_name():
    c, b = _client()
    c.post(reverse("verticals:welding_design_to_quote"), {"design": "bed", "customer_name": " "})
    assert not WeldingQuote.objects.filter(business=b).exists()
