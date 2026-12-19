"""Welding dashboard money summary: real records only (CLAUDE.md 14, 16, 35, 36).

- Money in = payments received in the period (each WeldingPayment on its own date; older
  invoices without payment rows count their unrecorded remainder on paid_date) + delivered
  jobs with no invoice payment + other revenue entries.
- Accepted jobs are money owed, not money in: jobs without an invoice add their price
  minus nothing paid to "Owed to you".
- Job profit = delivered jobs' price minus the materials they used and their own costs;
  jobs with no recorded use, or a material of unknown cost, are counted as incomplete.
- Spending is split into operating costs (WeldingCost) and materials bought (stock-in moves
  with a recorded cost). Materials bought is not "cost of jobs": jobs don't record the
  materials they use yet, so gross profit is reported as unknown rather than guessed.
- Quotes are never revenue: open quote value is shown as work that may come.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce

ZERO = Decimal("0")
_MONEY = DecimalField(max_digits=18, decimal_places=2)


def _sum(qs, field) -> Decimal:
    return qs.aggregate(t=Coalesce(Sum(field), ZERO, output_field=_MONEY))["t"] or ZERO


def summary(business, start: date, end: date) -> dict:
    """Totals for [start, end) — end is exclusive, matching the dashboard's range handling."""
    from inventory.models_welding import (
        WeldingCost,
        WeldingInvoice,
        WeldingInvoiceStatus,
        WeldingJob,
        WeldingJobStatus,
        WeldingMaterial,
        WeldingMaterialStockMove,
        WeldingQuote,
        WeldingQuoteStatus,
        WeldingRevenue,
    )

    from inventory.models_welding import WeldingPayment

    invoices = WeldingInvoice.objects.filter(business=business)
    paid = _sum(WeldingPayment.objects.filter(business=business, paid_on__gte=start, paid_on__lt=end), "amount")
    legacy = invoices.filter(
        status__in=[WeldingInvoiceStatus.PAID, WeldingInvoiceStatus.PARTIAL],
        paid_date__gte=start,
        paid_date__lt=end,
    ).annotate(recorded=Coalesce(Sum("payments__amount"), ZERO, output_field=_MONEY))
    paid += sum((max(i.amount_paid - i.recorded, ZERO) for i in legacy), ZERO)
    delivered_unbilled = _sum(
        WeldingJob.objects.filter(
            business=business,
            status=WeldingJobStatus.DELIVERED,
            delivered_at__date__gte=start,
            delivered_at__date__lt=end,
        )
        .exclude(invoices__amount_paid__gt=0)
        .distinct(),
        "final_price",
    )
    other = _sum(
        WeldingRevenue.objects.filter(business=business, received_on__gte=start, received_on__lt=end),
        "amount",
    )
    money_in = paid + delivered_unbilled + other

    costs = WeldingCost.objects.filter(business=business, incurred_on__gte=start, incurred_on__lt=end)
    labels = dict(WeldingCost._meta.get_field("category").choices)
    by_category = [
        {"category": row["category"], "label": labels.get(row["category"], row["category"]), "amount": row["t"]}
        for row in costs.values("category").annotate(t=Sum("amount")).order_by("-t")
    ]
    operating = sum((r["amount"] for r in by_category), ZERO)

    moves_in = WeldingMaterialStockMove.objects.filter(
        material__business=business, move_type="in", date__gte=start, date__lt=end
    )
    costed = moves_in.filter(unit_cost_mwk__gt=0)
    materials_bought = _sum(
        costed.annotate(v=ExpressionWrapper(F("quantity") * F("unit_cost_mwk"), output_field=_MONEY)), "v"
    )
    uncosted_stock_ins = moves_in.filter(Q(unit_cost_mwk__isnull=True) | Q(unit_cost_mwk__lte=0)).count()

    unpaid = invoices.filter(
        status__in=[WeldingInvoiceStatus.SENT, WeldingInvoiceStatus.PARTIAL, WeldingInvoiceStatus.OVERDUE]
    )
    owed = _sum(unpaid, "total") - _sum(unpaid, "amount_paid")
    # Accepted work not invoiced yet is still owed (it is not money in until paid).
    live_jobs = WeldingJob.objects.filter(business=business).exclude(
        status=WeldingJobStatus.CANCELLED).exclude(invoices__isnull=False).exclude(
        quote__invoices__isnull=False).distinct()
    # Delivered jobs without an invoice already count as money in (delivered_unbilled).
    owed_jobs = [j for j in live_jobs if j.status != WeldingJobStatus.DELIVERED]
    jobs_owed = sum(((j.final_price or j.quoted_price or ZERO) for j in owed_jobs), ZERO)
    jobs_owed_count = len(owed_jobs)
    owed += jobs_owed
    today = date.today()
    overdue = unpaid.filter(due_date__lt=today)

    stocked = WeldingMaterial.objects.filter(business=business, is_active=True, quantity_in_stock__gt=0)
    stock_value = _sum(
        stocked.annotate(v=ExpressionWrapper(F("quantity_in_stock") * F("price_mwk"), output_field=_MONEY)), "v"
    )

    quotes = WeldingQuote.objects.filter(business=business)
    open_quotes = quotes.filter(status__in=[WeldingQuoteStatus.DRAFT, WeldingQuoteStatus.SENT])
    accepted_waiting = quotes.filter(status=WeldingQuoteStatus.ACCEPTED, jobs__isnull=True)

    return {
        "money_in": money_in,
        "money_in_parts": {"invoice_payments": paid, "delivered_unbilled": delivered_unbilled, "other": other},
        "operating_costs": operating,
        "costs_by_category": by_category,
        "materials_bought": materials_bought,
        "uncosted_stock_ins": uncosted_stock_ins,
        "spending": operating + materials_bought,
        "cash_left": money_in - operating - materials_bought,
        "gross_profit": None,
        "job_profit": _job_profit(business, start, end),
        "jobs_owed": jobs_owed,
        "jobs_owed_count": jobs_owed_count,
        "owed_to_you": owed,
        "unpaid_invoices": unpaid.count(),
        "overdue_invoices": overdue.count(),
        "overdue_amount": _sum(overdue, "total") - _sum(overdue, "amount_paid"),
        "stock_value": stock_value,
        "stocked_items": stocked.count(),
        "stocked_unconfirmed": stocked.filter(price_confirmed=False).count(),
        "open_quotes": open_quotes.count(),
        "open_quotes_value": _sum(open_quotes, "total"),
        "accepted_waiting": accepted_waiting.count(),
        "accepted_waiting_value": _sum(accepted_waiting, "total"),
    }


def _job_profit(business, start: date, end: date) -> dict:
    """Profit on jobs delivered in the period, from what each job recorded using."""
    from inventory.models_welding import WeldingJob, WeldingJobStatus
    from inventory.services.welding_jobs import job_money

    jobs = WeldingJob.objects.filter(business=business, status=WeldingJobStatus.DELIVERED,
                                     delivered_at__date__gte=start, delivered_at__date__lt=end)
    price = costs = ZERO
    complete = incomplete = 0
    for job in jobs:
        m = job_money(job)
        price += m["price"]
        costs += m["total_costs"]
        if m["profit_complete"]:
            complete += 1
        else:
            incomplete += 1
    return {"jobs": complete + incomplete, "complete": complete, "incomplete": incomplete,
            "price": price, "costs": costs, "profit": price - costs if complete + incomplete else None}
