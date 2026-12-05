"""
Platform-wide HQ figures, computed only from real records. Nothing here ever
substitutes sample values: an empty database yields zeros and empty series.

Two kinds of money are kept apart on purpose:

* Emajinet income: subscription invoices that are actually PAID (by paid_at,
  falling back to issue_date). Draft/issued/overdue/void/cancelled invoices
  are never income.
* Merchant takings: money businesses received through Emajinet, read from the
  shared Cash & Bank ledger (CashBankTransaction) for every vertical. Only
  sale-linked entries count (related_sale_reference set); sale-linked cash-outs
  (returns, voids, reversed repayments) are subtracted.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce, ExtractMonth
from django.utils import timezone

ZERO = Decimal("0.00")
PAID_INVOICE = ["paid", "PAID", "SETTLED"]


def _dec0():
    return Value(ZERO, output_field=DecimalField(max_digits=18, decimal_places=2))


def vertical_labels() -> dict:
    from inventory.business_kinds import BusinessKind
    return {k.value: str(k.label) for k in BusinessKind}


def _merchant_ledger(start: date, end: date):
    """Sale-linked Cash & Bank rows in [start, end)."""
    from wallet.models import CashBankTransaction
    return CashBankTransaction.objects.filter(date__gte=start, date__lt=end).exclude(related_sale_reference="")


def merchant_takings(start: date, end: date) -> Decimal:
    agg = _merchant_ledger(start, end).aggregate(
        i=Coalesce(Sum("amount", filter=Q(direction="cash_in")), _dec0()),
        o=Coalesce(Sum("amount", filter=Q(direction="cash_out")), _dec0()),
    )
    return agg["i"] - agg["o"]


def _paid_invoices():
    from billing.models import Invoice
    return Invoice.objects.filter(status__in=PAID_INVOICE)


def platform_income(start: date, end: date) -> Decimal:
    qs = _paid_invoices().filter(
        Q(paid_at__date__gte=start, paid_at__date__lt=end)
        | Q(paid_at__isnull=True, issue_date__gte=start, issue_date__lt=end)
    )
    return qs.aggregate(v=Coalesce(Sum("total"), _dec0()))["v"]


def year_series(year: int) -> dict:
    """Twelve real monthly values for the selected year."""
    from tenants.models import Business, Membership
    start, end = date(year, 1, 1), date(year + 1, 1, 1)
    months = [calendar.month_abbr[m] for m in range(1, 13)]

    def fill(rows, key="v"):
        out = [0] * 12
        for r in rows:
            if r["m"]:
                out[r["m"] - 1] = float(r[key] or 0)
        return out

    led = _merchant_ledger(start, end).annotate(m=ExtractMonth("date")).values("m")
    takings_in = fill(led.annotate(v=Coalesce(Sum("amount", filter=Q(direction="cash_in")), _dec0())))
    takings_out = fill(led.annotate(v=Coalesce(Sum("amount", filter=Q(direction="cash_out")), _dec0())))
    takings = [round(a - b, 2) for a, b in zip(takings_in, takings_out)]

    paid = _paid_invoices()
    by_paid = fill(paid.filter(paid_at__date__gte=start, paid_at__date__lt=end)
                   .annotate(m=ExtractMonth("paid_at")).values("m").annotate(v=Coalesce(Sum("total"), _dec0())))
    by_issue = fill(paid.filter(paid_at__isnull=True, issue_date__gte=start, issue_date__lt=end)
                    .annotate(m=ExtractMonth("issue_date")).values("m").annotate(v=Coalesce(Sum("total"), _dec0())))
    income = [round(a + b, 2) for a, b in zip(by_paid, by_issue)]

    new_biz = fill(Business.objects.filter(created_at__date__gte=start, created_at__date__lt=end)
                   .annotate(m=ExtractMonth("created_at")).values("m").annotate(v=Count("id")))
    new_agents = fill(Membership.objects.filter(role="AGENT", created_at__date__gte=start, created_at__date__lt=end)
                      .annotate(m=ExtractMonth("created_at")).values("m").annotate(v=Count("id")))
    return {"year": year, "labels": months, "merchant_takings": takings, "platform_income": income,
            "new_businesses": [int(x) for x in new_biz], "new_agents": [int(x) for x in new_agents]}


def daily_series(days: int = 30) -> dict:
    """Real per-day values for the last `days` days (today inclusive)."""
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    index = {start + timedelta(days=i): i for i in range(days)}
    takings, income = [0.0] * days, [0.0] * days
    for r in (_merchant_ledger(start, today + timedelta(days=1)).values("date", "direction")
              .annotate(v=Coalesce(Sum("amount"), _dec0()))):
        i = index.get(r["date"])
        if i is not None:
            takings[i] += float(r["v"]) * (1 if r["direction"] == "cash_in" else -1)
    for inv in _paid_invoices().filter(
        Q(paid_at__date__gte=start) | Q(paid_at__isnull=True, issue_date__gte=start)
    ).values("paid_at", "issue_date", "total"):
        d = timezone.localdate(inv["paid_at"]) if inv["paid_at"] else inv["issue_date"]
        i = index.get(d)
        if i is not None:
            income[i] += float(inv["total"] or 0)
    return {"labels": [d.strftime("%d %b") for d in index], "merchant_takings": [round(x, 2) for x in takings],
            "platform_income": [round(x, 2) for x in income]}


def businesses_by_vertical() -> list[dict]:
    """Every supported vertical with its real business count (zeros included)."""
    from tenants.models import Business
    labels = vertical_labels()
    counts = {r["business_kind"]: r for r in Business.objects.values("business_kind").annotate(
        total=Count("id"), active=Count("id", filter=Q(status="ACTIVE")))}
    rows = []
    for key, label in labels.items():
        r = counts.pop(key, None)
        rows.append({"kind": key, "label": label, "total": r["total"] if r else 0, "active": r["active"] if r else 0})
    for key, r in counts.items():  # unknown/legacy kinds are still shown, never dropped
        rows.append({"kind": key or "", "label": (key or "Not set").replace("_", " ").title(),
                     "total": r["total"], "active": r["active"]})
    return sorted(rows, key=lambda x: (-x["total"], x["label"]))


def takings_by_vertical(days: int = 30) -> list[dict]:
    today = timezone.localdate()
    labels = vertical_labels()
    rows = (_merchant_ledger(today - timedelta(days=days - 1), today + timedelta(days=1))
            .values("business__business_kind")
            .annotate(i=Coalesce(Sum("amount", filter=Q(direction="cash_in")), _dec0()),
                      o=Coalesce(Sum("amount", filter=Q(direction="cash_out")), _dec0())))
    out = [{"kind": r["business__business_kind"], "label": labels.get(r["business__business_kind"], r["business__business_kind"]),
            "amount": float(r["i"] - r["o"])} for r in rows]
    return sorted([r for r in out if r["amount"]], key=lambda r: -r["amount"])


def payment_mix(days: int = 30) -> list[dict]:
    today = timezone.localdate()
    rows = (_merchant_ledger(today - timedelta(days=days - 1), today + timedelta(days=1))
            .filter(direction="cash_in").values("payment_method").annotate(v=Coalesce(Sum("amount"), _dec0())))
    total = sum((r["v"] for r in rows), ZERO)
    names = {"cash": "Cash", "bank": "Bank", "airtel_money": "Airtel Money", "mpamba": "TNM Mpamba", "card": "Card"}
    return sorted([{"method": r["payment_method"], "label": names.get(r["payment_method"], r["payment_method"].replace("_", " ").title()),
                    "amount": float(r["v"]), "pct": round(float(r["v"] / total * 100), 1) if total else 0}
                   for r in rows if r["v"]], key=lambda r: -r["amount"])
