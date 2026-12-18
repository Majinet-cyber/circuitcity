"""Welding dashboard money summary: real records only (CLAUDE.md 14, 16, 35, 36).

- Money in = invoice payments dated in the period + delivered jobs with no invoice payment
  + other revenue entries. The same definition the dashboard has always used for "Revenue".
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

    invoices = WeldingInvoice.objects.filter(business=business)
    paid = _sum(
        invoices.filter(
            status__in=[WeldingInvoiceStatus.PAID, WeldingInvoiceStatus.PARTIAL],
            paid_date__gte=start,
            paid_date__lt=end,
        ),
        "amount_paid",
    )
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
        # Jobs don't record the materials they consume yet: gross profit is unknown, not zero.
        "gross_profit": None,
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
