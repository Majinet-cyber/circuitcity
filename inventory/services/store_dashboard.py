"""General Store dashboard figures for a chosen period, built only from the store's own records.

Rules (CLAUDE.md 14, 35, 36): money in Decimal; no sample numbers; a sale whose cost was not
recorded adds to revenue but not to profit (unknown cost is not zero cost); stock purchases are
not operating expenses (their cost reaches profit through cost of goods when the stock sells).
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, Max, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from inventory.models_mixed_retail import RetailExpense, RetailPaymentMethod, RetailSale

_DEC = DecimalField(max_digits=18, decimal_places=2)
ZERO = Decimal("0")
STOCK_PURCHASE = "purchase"

PERIODS = {"today": "Today", "7d": "Last 7 days", "30d": "Last 30 days", "month": "This month"}

def period_range(period: str, today=None):
    today = today or timezone.localdate()
    if period == "7d":
        return today - timedelta(days=6), today
    if period == "30d":
        return today - timedelta(days=29), today
    if period == "month":
        return today.replace(day=1), today
    return today, today


def _sum(qs, field):
    return qs.aggregate(v=Coalesce(Sum(field), Value(0), output_field=_DEC))["v"] or ZERO


def _transactions(qs) -> int:
    """A basket shares one receipt_ref; older lines without one count as their own sale."""
    agg = qs.aggregate(baskets=Count("receipt_ref", distinct=True, filter=~Q(receipt_ref="")),
                       loose=Count("id", filter=Q(receipt_ref="")))
    return (agg["baskets"] or 0) + (agg["loose"] or 0)


def summary(business, period: str = "today", today=None) -> dict:
    period = period if period in PERIODS else "today"
    today = today or timezone.localdate()
    start, end = period_range(period, today)
    live = RetailSale.objects.filter(business=business, is_rolled_back=False)
    qs = live.filter(sold_at__date__gte=start, sold_at__date__lte=end)

    revenue = _sum(qs, "total_amount")
    costed = qs.filter(cost_price_snapshot__gt=0)
    gross_profit = _sum(costed, "profit")
    uncosted_revenue = revenue - _sum(costed, "total_amount")
    count = _transactions(qs)

    exp_qs = RetailExpense.objects.filter(business=business, expense_date__gte=start, expense_date__lte=end)
    expenses = _sum(exp_qs.exclude(category=STOCK_PURCHASE), "amount")
    stock_bought = _sum(exp_qs.filter(category=STOCK_PURCHASE), "amount")

    receivables_qs = live.filter(balance_due__gt=0)
    receivables = _sum(receivables_qs, "balance_due")
    debtors = receivables_qs.exclude(customer_name="").values("customer_name").distinct().count()

    recent = list(live.exclude(receipt_ref="").values("receipt_ref")
                  .annotate(total=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
                            at=Max("sold_at"), lines=Count("id"), method=Max("payment_method"),
                            customer=Max("customer_name"))
                  .order_by("-at")[:6])
    labels = dict(RetailPaymentMethod.choices)
    for r in recent:
        r["method_label"] = labels.get(r["method"], (r["method"] or "").replace("_", " ").title())

    return {
        "period": period, "period_label": PERIODS[period], "periods": PERIODS, "start": start, "end": end,
        "revenue": revenue, "gross_profit": gross_profit, "uncosted_revenue": uncosted_revenue,
        "margin": int(round(float(gross_profit / (revenue - uncosted_revenue) * 100))) if revenue > uncosted_revenue else None,
        "expenses": expenses, "stock_bought": stock_bought, "net_profit": gross_profit - expenses,
        "transactions": count, "average": (revenue / count).quantize(Decimal("1")) if count else None,
        "receivables": receivables, "debtors": debtors,
        "recent": recent,
    }
