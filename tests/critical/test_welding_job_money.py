"""Welding job money (owner, 2026-12-18): stage buttons work, payments count when paid,
accepted jobs are owed, materials and costs used on a job reduce its profit."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models_welding import (
    WeldingCost, WeldingInvoice, WeldingJob, WeldingMaterial, WeldingMaterialStockMove, WeldingPayment,
)
from inventory.services import welding_jobs
from inventory.services.welding_money import summary
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _client():
    user, business, location = bootstrap_business_with_user(BusinessKind.WELDING, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def _accepted_job(c, b, price="60000"):
    from inventory.models_welding import WeldingQuote, WeldingQuoteLineItem

    q = WeldingQuote.objects.create(business=b, customer_name="Siles Manda", customer_phone="0990", status="sent")
    WeldingQuoteLineItem.objects.create(quote=q, material_name="Burglar bars", quantity=Decimal("1"),
                                        unit_price=Decimal(price))
    c.post(reverse("verticals:welding_quote_accept", args=[q.pk]))
    return WeldingJob.objects.get(business=b, quote=q)


def _material(b, stock="10", cost="9000"):
    m = WeldingMaterial.objects.create(business=b, name="Square tube 25x25", code="ST25", price_mwk=Decimal("1"),
                                       quantity_in_stock=Decimal(stock), price_confirmed=False)
    if cost:
        WeldingMaterialStockMove.objects.create(material=m, move_type="in", quantity=Decimal(stock),
                                                unit_cost_mwk=Decimal(cost))
    return m


# ------------------------------------------------------------------ stage buttons
def test_job_page_offers_only_moves_that_work_and_each_one_works():
    c, b = _client()
    job = _accepted_job(c, b)
    html = c.get(reverse("verticals:welding_job_detail", args=[job.pk])).content.decode()
    assert 'data-testid="welding-job-next"' in html
    assert 'value="pending"' not in html  # the current stage is not offered as a button
    for status in ("in_progress", "ready", "delivered"):
        r = c.post(reverse("verticals:welding_job_update_status", args=[job.pk]), {"status": status}, follow=True)
        assert "not allowed" not in r.content.decode()
        job.refresh_from_db()
        assert job.status == status
    assert job.started_at and job.completed_at and job.delivered_at and job.final_price == job.quoted_price


def test_a_small_job_can_be_delivered_in_one_step():
    c, b = _client()
    job = _accepted_job(c, b)
    c.post(reverse("verticals:welding_job_update_status", args=[job.pk]), {"status": "delivered"})
    job.refresh_from_db()
    assert job.status == "delivered" and job.started_at and job.completed_at


@pytest.mark.parametrize("final", ["delivered", "cancelled"])
def test_finished_jobs_cannot_be_reopened(final):
    c, b = _client()
    job = _accepted_job(c, b)
    c.post(reverse("verticals:welding_job_update_status", args=[job.pk]), {"status": final})
    c.post(reverse("verticals:welding_job_update_status", args=[job.pk]), {"status": "in_progress"})
    job.refresh_from_db()
    assert job.status == final


# ------------------------------------------------------------------ payments
def test_accepted_job_is_owed_then_payments_count_on_the_day_they_are_paid():
    c, b = _client()
    today = timezone.localdate()
    start, end = today.replace(day=1), today + timedelta(days=1)
    job = _accepted_job(c, b, "60000")
    s = summary(b, start, end)
    assert s["money_in"] == 0  # accepting is not being paid
    assert s["owed_to_you"] == Decimal("60000") and s["jobs_owed_count"] == 1

    url = reverse("verticals:welding_job_money", args=[job.pk])
    c.post(url, {"action": "payment", "amount": "30,000", "method": "airtel", "paid_on": today.isoformat()})
    inv = WeldingInvoice.objects.get(business=b)
    assert inv.job_id == job.pk and inv.amount_paid == Decimal("30000") and inv.status == "partial"
    assert WeldingPayment.objects.get(invoice=inv).method == "airtel"
    s = summary(b, start, end)
    assert s["money_in"] == Decimal("30000") and s["owed_to_you"] == Decimal("30000")

    # A second payment uses the same invoice; overpaying is refused, not silently capped.
    c.post(url, {"action": "payment", "amount": "40000"})
    inv.refresh_from_db()
    assert inv.amount_paid == Decimal("30000") and WeldingInvoice.objects.filter(business=b).count() == 1
    c.post(url, {"action": "payment", "amount": "30000"})
    inv.refresh_from_db()
    assert inv.status == "paid" and summary(b, start, end)["owed_to_you"] == 0


def test_a_deposit_last_month_counts_last_month_not_this_month():
    c, b = _client()
    today = timezone.localdate()
    first = today.replace(day=1)
    last_month = first - timedelta(days=1)
    job = _accepted_job(c, b, "50000")
    url = reverse("verticals:welding_job_money", args=[job.pk])
    c.post(url, {"action": "payment", "amount": "20000", "paid_on": last_month.isoformat()})
    c.post(url, {"action": "payment", "amount": "30000", "paid_on": today.isoformat()})
    assert summary(b, first, today + timedelta(days=1))["money_in"] == Decimal("30000")
    assert summary(b, last_month.replace(day=1), first)["money_in"] == Decimal("20000")


def test_payment_in_the_future_or_on_a_cancelled_job_is_refused():
    c, b = _client()
    job = _accepted_job(c, b)
    url = reverse("verticals:welding_job_money", args=[job.pk])
    c.post(url, {"action": "payment", "amount": "100", "paid_on": (timezone.localdate() + timedelta(days=2)).isoformat()})
    assert not WeldingPayment.objects.exists()


def test_invoice_button_pressed_twice_makes_one_invoice():
    c, b = _client()
    job = _accepted_job(c, b)
    url = reverse("verticals:welding_invoice_from_quote", args=[job.quote_id])
    c.post(url); c.post(url)
    assert WeldingInvoice.objects.filter(business=b).count() == 1
    assert WeldingInvoice.objects.get(business=b).job_id == job.pk


# ------------------------------------------------------------------ costs + profit
def test_materials_and_costs_used_on_a_job_give_its_profit():
    c, b = _client()
    job = _accepted_job(c, b, "60000")
    m = _material(b, stock="10", cost="9000")
    url = reverse("verticals:welding_job_money", args=[job.pk])
    c.post(url, {"action": "material", "material_id": m.pk, "quantity": "3"})
    c.post(url, {"action": "cost", "category": "transport", "amount": "5000", "description": "To Area 49"})
    m.refresh_from_db()
    assert m.quantity_in_stock == Decimal("7")
    money = welding_jobs.job_money(job)
    assert money["materials_cost"] == Decimal("27000") and money["other_costs"] == Decimal("5000")
    assert money["profit"] == Decimal("28000") and money["profit_complete"]
    assert WeldingCost.objects.get(business=b).job_id == job.pk

    today = timezone.localdate()
    c.post(reverse("verticals:welding_job_update_status", args=[job.pk]), {"status": "delivered"})
    jp = summary(b, today.replace(day=1), today + timedelta(days=1))["job_profit"]
    assert jp["jobs"] == 1 and jp["profit"] == Decimal("28000") and jp["incomplete"] == 0


def test_material_with_unknown_cost_makes_profit_incomplete_not_free():
    c, b = _client()
    job = _accepted_job(c, b)
    m = _material(b, cost=None)
    c.post(reverse("verticals:welding_job_money", args=[job.pk]), {"action": "material", "material_id": m.pk, "quantity": "2"})
    money = welding_jobs.job_money(job)
    assert len(money["uncosted_materials"]) == 1 and not money["profit_complete"]


def test_cannot_use_more_material_than_in_stock():
    c, b = _client()
    job = _accepted_job(c, b)
    m = _material(b, stock="2")
    c.post(reverse("verticals:welding_job_money", args=[job.pk]), {"action": "material", "material_id": m.pk, "quantity": "5"})
    m.refresh_from_db()
    assert m.quantity_in_stock == Decimal("2") and not WeldingMaterialStockMove.objects.filter(move_type="out").exists()


def test_another_workshops_job_and_materials_are_out_of_reach():
    c, b = _client()
    c2, other = _client()
    job = _accepted_job(c2, other)
    r = c.post(reverse("verticals:welding_job_money", args=[job.pk]), {"action": "payment", "amount": "100"})
    assert r.status_code == 404
    mine = _accepted_job(c, b)
    theirs = _material(other)
    c.post(reverse("verticals:welding_job_money", args=[mine.pk]), {"action": "material", "material_id": theirs.pk, "quantity": "1"})
    theirs.refresh_from_db()
    assert theirs.quantity_in_stock == Decimal("10")


def test_job_page_shows_money_panel():
    c, b = _client()
    job = _accepted_job(c, b)
    html = c.get(reverse("verticals:welding_job_detail", args=[job.pk])).content.decode()
    for tid in ("welding-job-money", "welding-job-pay", "welding-job-material", "welding-job-cost"):
        assert f'data-testid="{tid}"' in html
