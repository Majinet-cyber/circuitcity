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
    "welding_reports": "Reports", "welding_job_simulator": "Job estimator", "welding_simulations": "Design studio",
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


# ---------------------------------------------------------------------------
# Dashboard money: real records only
# ---------------------------------------------------------------------------

def test_money_summary_from_real_records():
    from datetime import date, timedelta

    from django.utils import timezone

    from inventory.models_welding import (
        WeldingCost, WeldingInvoice, WeldingMaterialStockMove, WeldingQuote, WeldingRevenue,
    )
    from inventory.services.welding_money import summary

    _, b = _client()
    _, other = _client()
    today = timezone.localdate()
    start, end = today.replace(day=1), today + timedelta(days=1)

    j = _job(b, "delivered")
    j.final_price = Decimal("50000"); j.delivered_at = timezone.now(); j.save()
    WeldingRevenue.objects.create(business=b, amount=Decimal("2000"), description="Repair", received_on=today)
    WeldingCost.objects.create(business=b, amount=Decimal("7000"), category="transport", description="Lorry", incurred_on=today)
    ensure_materials_seeded(b)
    m = WeldingMaterial.objects.filter(business=b).first()
    WeldingMaterialStockMove.objects.create(material=m, move_type="in", quantity=Decimal("4"), unit_cost_mwk=Decimal("10000"), date=today)
    WeldingMaterialStockMove.objects.create(material=m, move_type="in", quantity=Decimal("1"), unit_cost_mwk=None, date=today)
    m.quantity_in_stock = Decimal("5"); m.save()
    WeldingQuote.objects.create(business=b, customer_name="Phiri", status="sent", total=Decimal("90000"))
    inv = WeldingInvoice.objects.create(business=b, job=j, customer_name="Banda", total=Decimal("30000"),
                                        amount_paid=Decimal("10000"), status="partial", due_date=today - timedelta(days=3))
    # Another workshop's money never leaks in.
    WeldingCost.objects.create(business=other, amount=Decimal("999"), category="rent", description="x", incurred_on=today)

    s = summary(b, start, end)
    # j now has an invoice payment, so its final price isn't counted again (no double counting).
    assert s["money_in_parts"]["delivered_unbilled"] == 0
    assert s["money_in"] == s["money_in_parts"]["invoice_payments"] + Decimal("2000")
    assert s["operating_costs"] == Decimal("7000")
    assert s["materials_bought"] == Decimal("40000") and s["uncosted_stock_ins"] == 1
    assert s["cash_left"] == s["money_in"] - Decimal("47000")
    assert s["owed_to_you"] == Decimal("20000") and s["overdue_invoices"] == 1
    assert s["stock_value"] == Decimal("5") * m.price_mwk and s["stocked_unconfirmed"] == 1
    assert s["open_quotes"] == 1 and s["open_quotes_value"] == Decimal("90000")
    assert s["gross_profit"] is None  # unknown, never guessed


def test_dashboard_has_no_invented_targets_and_shows_money_panel():
    c, b = _client()
    html = c.get(reverse("verticals:welding_dashboard")).content.decode()
    assert 'data-testid="welding-money"' in html
    for fake in ("Workshop Level", "500,000", "Perfect"):
        assert fake not in html


def test_low_stock_link_filters_materials():
    c, b = _client()
    ensure_materials_seeded(b)
    m = WeldingMaterial.objects.filter(business=b).first()
    m.low_stock_threshold = Decimal("2"); m.quantity_in_stock = Decimal("1"); m.save()
    html = c.get(reverse("verticals:welding_materials_list") + "?low_stock=1").content.decode()
    assert html.count('class="material-card"') == 1


def test_stock_in_no_js_fallback_field_is_accepted():
    c, b = _client()
    ensure_materials_seeded(b)
    m = WeldingMaterial.objects.filter(business=b).first()
    r = c.post(reverse("verticals:welding_stock_in"), {"material_id_fallback": m.pk, "quantity": "2"})
    assert r.status_code == 302
    m.refresh_from_db()
    assert m.quantity_in_stock == Decimal("2") and not m.price_confirmed  # no cost given: still a suggestion


def test_stock_in_picker_sets_its_own_text_colour():
    from pathlib import Path

    html = Path("templates/verticals/welding/stock_in.html").read_text(encoding="utf-8")
    block = html.split(".picker-item-name {", 1)[1].split("}", 1)[0]
    assert "color:" in block  # the modal sits outside the dark page wrapper


def test_jobs_list_shows_payment_separately_from_stage():
    from inventory.models_welding import WeldingInvoice

    c, b = _client()
    unpaid = _job(b, "ready", name="Unpaid")
    part = _job(b, "delivered", name="Part")
    paid = _job(b, "in_progress", name="Paid")
    _job(b, "pending", name="None")
    WeldingInvoice.objects.create(business=b, job=unpaid, customer_name="U", total=Decimal("5000"), status="sent")
    WeldingInvoice.objects.create(business=b, job=part, customer_name="P", total=Decimal("8000"), amount_paid=Decimal("3000"), status="partial")
    WeldingInvoice.objects.create(business=b, job=paid, customer_name="D", total=Decimal("4000"), amount_paid=Decimal("4000"), status="paid")
    # A cancelled invoice never makes a job look unpaid.
    WeldingInvoice.objects.create(business=b, job=paid, customer_name="D", total=Decimal("9999"), status="cancelled")
    r = c.get(reverse("verticals:welding_jobs_list"))
    states = {j.customer_name: j.payment_state for j in r.context["jobs"]}
    assert states == {"Unpaid": "due", "Part": "part", "Paid": "paid", "None": "none"}
    assert "Part paid · 5,000 due" in r.content.decode()


# ---------------------------------------------------------------------------
# Guided quote builder
# ---------------------------------------------------------------------------

def _quote_post(**over):
    data = {"customer_name": "Grace Banda", "customer_phone": "+265991234567", "customer_notes": "2 windows",
            "milestone_1_percent": "60", "milestone_2_percent": "20", "milestone_3_percent": "20"}
    data.update(over)
    return data


def test_quote_builder_has_four_steps_and_keeps_field_names(settings):
    settings.EMAJINET_WELDING_QUOTE_STEPS = True
    c, _ = _client()
    html = c.get(reverse("verticals:welding_quote_create")).content.decode()
    assert html.count('class="qb-step"') == 4
    for field in ("customer_name", "customer_phone", "template_id", "milestone_1_percent", "payment_details", "terms"):
        assert f'name="{field}"' in html


def test_quote_builder_creates_a_draft_with_the_split_typed():
    from inventory.models_welding import WeldingQuote

    c, b = _client()
    r = c.post(reverse("verticals:welding_quote_create"), _quote_post())
    assert r.status_code == 302
    q = WeldingQuote.objects.get(business=b)
    assert q.status == "draft" and q.total == 0  # a quote is never revenue, and starts empty
    assert [m["percent"] for m in q.cost_breakdown["payment_milestones"]] == ["60", "20", "20"]


@pytest.mark.parametrize("split", [("50", "25", "20"), ("abc", "0", "0"), ("120", "-20", "0")])
def test_quote_builder_refuses_a_split_that_is_not_100_instead_of_replacing_it(split, settings):
    from inventory.models_welding import WeldingQuote

    settings.EMAJINET_WELDING_QUOTE_STEPS = True
    c, b = _client()
    a, m, d = split
    r = c.post(reverse("verticals:welding_quote_create"),
               _quote_post(milestone_1_percent=a, milestone_2_percent=m, milestone_3_percent=d))
    assert r.status_code == 200 and not WeldingQuote.objects.filter(business=b).exists()
    html = r.content.decode()
    assert "must add up to 100%" in html and 'value="Grace Banda"' in html  # what they typed is kept


# ---------------------------------------------------------------------------
# Quote -> job: exactly once
# ---------------------------------------------------------------------------

def _priced_quote(b, status="sent"):
    from inventory.models_welding import WeldingQuote, WeldingQuoteLineItem

    q = WeldingQuote.objects.create(business=b, customer_name="Grace Banda", customer_phone="0991", status=status)
    WeldingQuoteLineItem.objects.create(quote=q, material_name="Square tube 25x25", quantity=Decimal("4"), unit_price=Decimal("15000"))
    return q


def test_accepting_twice_creates_one_job_with_the_quote_price():
    from inventory.models_welding import WeldingJob

    c, b = _client()
    q = _priced_quote(b)
    url = reverse("verticals:welding_quote_accept", args=[q.pk])
    c.post(url); c.post(url)  # double tap / retry
    jobs = WeldingJob.objects.filter(business=b)
    assert jobs.count() == 1
    job = jobs.get()
    q.refresh_from_db()
    assert q.status == "accepted" and job.quote_id == q.pk and job.quoted_price == q.total and q.total > 0
    assert job.customer_name == "Grace Banda" and job.customer_phone == "0991"  # no re-typing


def test_an_empty_quote_cannot_become_a_job():
    from inventory.models_welding import WeldingJob, WeldingQuote

    c, b = _client()
    q = WeldingQuote.objects.create(business=b, customer_name="Empty", status="draft")
    c.post(reverse("verticals:welding_quote_accept", args=[q.pk]))
    q.refresh_from_db()
    assert q.status == "draft" and not WeldingJob.objects.filter(business=b).exists()


@pytest.mark.parametrize("status", ["rejected", "expired"])
def test_rejected_or_expired_quotes_cannot_be_accepted(status):
    from inventory.models_welding import WeldingJob

    c, b = _client()
    q = _priced_quote(b, status=status)
    c.post(reverse("verticals:welding_quote_accept", args=[q.pk]))
    q.refresh_from_db()
    assert q.status == status and not WeldingJob.objects.filter(business=b).exists()


def test_another_workshops_quote_cannot_be_accepted():
    c, _ = _client()
    _, other = _client()
    q = _priced_quote(other)
    assert c.post(reverse("verticals:welding_quote_accept", args=[q.pk])).status_code == 404


def test_quote_builder_is_off_by_default_and_classic_form_still_works():
    from inventory.models_welding import WeldingQuote

    c, b = _client()
    html = c.get(reverse("verticals:welding_quote_create")).content.decode()
    assert 'class="qb-step"' not in html and 'name="customer_name"' in html
    # No split sent -> the standard split, as before.
    r = c.post(reverse("verticals:welding_quote_create"), {"customer_name": "Old form"})
    assert r.status_code == 302
    q = WeldingQuote.objects.get(business=b)
    assert [m["percent"] for m in q.cost_breakdown["payment_milestones"]] == ["50", "25", "25"]
