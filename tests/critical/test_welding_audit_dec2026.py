"""Welding audit (owner brief 2026-12-18): every page opens with its own header; materials fixes."""
import re
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models_welding import WeldingMaterial
from inventory.services.welding_estimator import DEFAULT_MATERIALS
from inventory.verticals.welding import ensure_materials_seeded
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]

# Every welding page reachable from navigation without an id, and the header it must show.
PAGES = {
    "welding_dashboard": "Workshop", "welding_sales": "Sales", "welding_revenue": "Revenue",
    "welding_revenue_add": "Add revenue", "welding_costs": "Costs", "welding_costs_add": "Add cost",
    "welding_materials_list": "Materials", "welding_stock_in": "Stock in", "welding_quotes_list": "Quotes",
    "welding_quote_create": "New quote", "welding_jobs_list": "Jobs", "welding_invoices_list": "Invoices",
    "welding_reports": "Reports", "welding_job_simulator": "Job estimator", "welding_simulations": "Simulations",
    "welding_intelligence": "Workshop insights", "welding_client_management": "Clients",
    "welding_branding_settings": "Branding", "welding_notebook_list": "Site notebook",
    "welding_notebook_create": "Site note", "welding_marketplace_publish": "Marketplace",
}


def _client(role="MANAGER"):
    user, business, location = bootstrap_business_with_user(BusinessKind.WELDING, role=role)
    return setup_authenticated_client(user, business, location), business


def _header(html: str) -> str:
    m = re.search(r'<header class="cc-header">.*?<h1[^>]*>\s*(.*?)\s*<', html, re.S)
    return m.group(1).strip() if m else ""


@pytest.mark.parametrize("name,header", sorted(PAGES.items()))
def test_every_welding_page_opens_with_its_own_header(name, header):
    c, _ = _client()
    r = c.get(reverse(f"verticals:{name}"))
    if r.status_code == 302:  # a manager-only page may redirect agents; managers must get the page
        pytest.fail(f"{name} redirected a manager to {r['Location']}")
    assert r.status_code == 200, name
    assert _header(r.content.decode()) == header, name


def test_materials_page_lists_materials_and_has_a_no_match_message():
    c, b = _client()
    html = c.get(reverse("verticals:welding_materials_list")).content.decode()
    assert html.count('class="material-card"') == len(DEFAULT_MATERIALS)
    # The live search must have something to show when nothing matches (it used to go blank).
    assert 'data-testid="welding-materials-no-match"' in html and 'id="materialCount"' in html


def test_materials_server_search_matches_code_and_name():
    c, b = _client()
    ensure_materials_seeded(b)
    code = DEFAULT_MATERIALS[0]["code"]
    html = c.get(reverse("verticals:welding_materials_list") + f"?q={code}").content.decode()
    assert html.count('class="material-card"') >= 1


def test_seeded_prices_are_suggestions_until_confirmed():
    c, b = _client()
    ensure_materials_seeded(b)
    m = WeldingMaterial.objects.filter(business=b).first()
    assert m.is_seeded and not m.price_confirmed
    html = c.get(reverse("verticals:welding_materials_list")).content.decode()
    assert 'data-testid="welding-unconfirmed-prices"' in html and "Suggested price" in html
    r = c.post(reverse("verticals:welding_material_edit", args=[m.pk]), {"name": m.name, "price": str(m.price_mwk)})
    assert r.status_code == 302
    m.refresh_from_db()
    assert m.price_confirmed


def test_stock_in_with_a_cost_confirms_the_price():
    c, b = _client()
    ensure_materials_seeded(b)
    m = WeldingMaterial.objects.filter(business=b).first()
    c.post(reverse("verticals:welding_stock_in"), {"material_id": m.pk, "quantity": "3", "unit_cost": "13500"})
    m.refresh_from_db()
    assert m.price_mwk == Decimal("13500") and m.price_confirmed and m.quantity_in_stock == Decimal("3")


@pytest.mark.parametrize("bad", ["abc", "0", "-5"])
def test_material_edit_rejects_bad_prices_without_saving(bad):
    c, b = _client()
    ensure_materials_seeded(b)
    m = WeldingMaterial.objects.filter(business=b).first()
    before = m.price_mwk
    r = c.post(reverse("verticals:welding_material_edit", args=[m.pk]), {"name": m.name, "price": bad})
    assert r.status_code == 200
    m.refresh_from_db()
    assert m.price_mwk == before and not m.price_confirmed


def test_materials_of_another_workshop_are_not_editable():
    c, _ = _client()
    _, other = _client()
    ensure_materials_seeded(other)
    theirs = WeldingMaterial.objects.filter(business=other).first()
    assert c.get(reverse("verticals:welding_material_edit", args=[theirs.pk])).status_code == 404


def test_page_quick_actions_are_not_pinned_over_the_header():
    from pathlib import Path

    css = Path("static/css/tokens.css").read_text(encoding="utf-8")
    assert re.search(r"^\.quick-actions\s*\{[^}]*position:\s*absolute", css, re.M) is None


def _job(business, status, days_old=0, name="Banda"):
    from datetime import timedelta

    from django.utils import timezone

    from inventory.models_welding import WeldingJob

    j = WeldingJob.objects.create(business=business, customer_name=name, status=status, quoted_price=Decimal("1000"))
    if days_old:
        WeldingJob.objects.filter(pk=j.pk).update(created_at=timezone.now() - timedelta(days=days_old))
    return j


def test_dashboard_pipeline_counts_match_job_statuses_and_invent_nothing():
    c, b = _client()
    _job(b, "pending"); _job(b, "pending"); _job(b, "in_progress"); _job(b, "ready"); _job(b, "cancelled")
    r = c.get(reverse("verticals:welding_dashboard"))
    ctx = r.context
    assert ctx["jobs_waiting_count"] == 2 and ctx["jobs_in_progress_count"] == 1
    assert ctx["outstanding_jobs"] == 4  # cancelled jobs are not outstanding
    pipeline = r.content.decode().split('data-testid="job-pipeline-stages"')[1].split("</div>\n        {% if")[0][:6000]
    # The old "Fabrication" stage showed "active jobs minus one", a made-up number.
    assert ">Fabrication<" not in pipeline and "Waiting to start" in pipeline and "In progress" in pipeline


@pytest.mark.parametrize("status,expected", [("active", 3), ("overdue", 1), ("pending", 2), ("in_progress", 1),
                                             ("ready", 1), ("cancelled", 1), ("nonsense", 5), ("", 5)])
def test_jobs_list_filters_including_dashboard_groups(status, expected):
    c, b = _client()
    _job(b, "pending"); _job(b, "pending", days_old=20); _job(b, "in_progress"); _job(b, "ready"); _job(b, "cancelled")
    r = c.get(reverse("verticals:welding_jobs_list") + f"?status={status}")
    assert r.status_code == 200 and r.context["jobs_total"] == expected


def test_jobs_list_only_shows_this_workshops_jobs():
    c, b = _client()
    _, other = _client()
    _job(other, "pending", name="Someone else")
    r = c.get(reverse("verticals:welding_jobs_list"))
    assert r.context["jobs_total"] == 0 and "Someone else" not in r.content.decode()
