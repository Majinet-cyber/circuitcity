"""HQ command centre: what Emajinet's operator should know and act on today.

Definitions (kept in one place so every HQ page agrees):

- Statuses use the real stored values (billing.models choices), lower case.
- Emajinet revenue is subscription money only: MRR from paying subscriptions, cash
  collected from paid invoices. Merchant takings are never Emajinet revenue.
- A business is *active* in a window when it recorded money in its cash book
  (wallet.CashBankTransaction: sales, payments, expenses) in that window. Page
  visits do not count.
- *Never started*: created more than 7 days ago and has no cash-book entry at all.
- *Gone quiet*: has cash-book history but nothing in the last 30 days.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Max, Q, Sum
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

log = logging.getLogger(__name__)

SUB_PAYING = ("active",)
SUB_TRIAL = ("trialing", "trial")
SUB_AT_RISK = ("past_due", "grace", "suspended")
SUB_ENDED = ("canceled", "cancelled", "expired")
INVOICE_OPEN = ("issued", "sent", "overdue")
INVOICE_PAID = ("paid",)
TICKET_OPEN = ("OPEN", "IN_PROGRESS")
ZERO = Decimal("0")


def _url(name, *args, fallback="#"):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return fallback


def _monthly(amount, interval) -> Decimal:
    amount = amount or ZERO
    return (amount / 12).quantize(Decimal("0.01")) if interval == "year" else amount


def revenue(now=None) -> dict:
    from billing.models import Invoice, Subscription

    now = now or timezone.now()
    paying = Subscription.objects.filter(status__in=SUB_PAYING).select_related("plan")
    mrr = sum((_monthly(s.plan.amount, s.plan.interval) for s in paying if s.plan_id), ZERO)
    by_plan: dict[str, dict] = {}
    for s in paying:
        if not s.plan_id:
            continue
        row = by_plan.setdefault(s.plan.name, {"plan": s.plan.name, "businesses": 0, "mrr": ZERO})
        row["businesses"] += 1
        row["mrr"] += _monthly(s.plan.amount, s.plan.interval)
    open_inv = Invoice.objects.filter(status__in=INVOICE_OPEN)
    agg = open_inv.aggregate(total=Sum("total"), n=Count("id"),
                             overdue=Count("id", filter=Q(status="overdue") | Q(due_date__lt=now.date())))
    collected_30 = Invoice.objects.filter(status__in=INVOICE_PAID, paid_at__gte=now - timedelta(days=30)).aggregate(
        t=Sum("total"))["t"] or ZERO
    return {
        "mrr": mrr, "arr": mrr * 12, "paying": paying.count(),
        "by_plan": sorted(by_plan.values(), key=lambda r: r["mrr"], reverse=True),
        "collected_30d": collected_30,
        "outstanding_total": agg["total"] or ZERO, "outstanding_count": agg["n"], "overdue_count": agg["overdue"],
    }


def subscriptions(now=None) -> dict:
    from billing.models import Subscription

    now = now or timezone.now()
    qs = Subscription.objects.all()
    expiring = (qs.filter(status__in=SUB_TRIAL, trial_end__gte=now, trial_end__lte=now + timedelta(days=7))
                .select_related("business").order_by("trial_end"))
    return {
        "paying": qs.filter(status__in=SUB_PAYING).count(),
        "trial": qs.filter(status__in=SUB_TRIAL).count(),
        "at_risk": qs.filter(status__in=SUB_AT_RISK).count(),
        "ended": qs.filter(status__in=SUB_ENDED).count(),
        "trials_expiring": list(expiring[:20]),
        "trials_expiring_count": expiring.count(),
    }


def activity(now=None) -> dict:
    from tenants.models import Business
    from wallet.models import CashBankTransaction

    now = now or timezone.now()
    today = timezone.localdate(now)
    cb = CashBankTransaction.objects.all()
    def active_since(days):
        return cb.filter(date__gte=today - timedelta(days=days - 1)).values("business_id").distinct().count()
    last = dict(cb.values("business_id").annotate(last=Max("date")).values_list("business_id", "last"))
    total = Business.objects.filter(status="ACTIVE").count()
    old_enough = Business.objects.filter(status="ACTIVE", created_at__lte=now - timedelta(days=7))
    never = old_enough.exclude(pk__in=list(last.keys()))
    quiet_ids = [bid for bid, d in last.items() if d and d < today - timedelta(days=30)]
    quiet = Business.objects.filter(status="ACTIVE", pk__in=quiet_ids)
    return {
        "total": total,
        "active_1d": active_since(1), "active_7d": active_since(7), "active_30d": active_since(30),
        "never_started": never.count(), "never_started_list": list(never.order_by("created_at")[:10]),
        "gone_quiet": quiet.count(), "gone_quiet_list": list(quiet[:10]),
        "definition": "Recorded money in Emajinet (sales, payments or expenses). Page visits do not count.",
    }


def operations(now=None) -> dict:
    now = now or timezone.now()
    out = {"open_tickets": None, "urgent_tickets": None, "bugs_open": None, "bugs_critical": None,
           "failed_payments_7d": None, "comms_blocking": None}
    try:
        from support.models import Ticket

        t = Ticket.objects.filter(status__in=TICKET_OPEN)
        out["open_tickets"] = t.count()
        out["urgent_tickets"] = t.filter(priority__in=["HIGH", "URGENT"]).count() if hasattr(Ticket, "priority") else None
    except Exception:
        log.exception("command centre: tickets unavailable")
    try:
        from hq.models_bugmonitor import IssueSeverity, IssueStatus, SystemIssue

        b = SystemIssue.objects.filter(status__in=[IssueStatus.NEW, IssueStatus.INVESTIGATING])
        out["bugs_open"] = b.count()
        out["bugs_critical"] = b.filter(severity__in=[IssueSeverity.CRITICAL, IssueSeverity.HIGH]).count()
    except Exception:
        log.exception("command centre: bug monitor unavailable")
    try:
        from billing.models import Payment

        out["failed_payments_7d"] = Payment.objects.filter(status="failed", created_at__gte=now - timedelta(days=7)).count()
    except Exception:
        log.exception("command centre: payments unavailable")
    try:
        from notifications import comms

        out["comms_blocking"] = [c["label"] for c in comms.readiness()["blocking"]]
    except Exception:
        log.exception("command centre: comms readiness unavailable")
    return out


def actions(rev, subs, act, ops) -> list[dict]:
    """What to do today, most urgent first. Only items with real records behind them."""
    items = []
    def add(level, title, detail, url):
        items.append({"level": level, "title": title, "detail": detail, "url": url})

    if ops.get("bugs_critical"):
        add("critical", f"{ops['bugs_critical']} high or critical error{'s' if ops['bugs_critical'] != 1 else ''}",
            "Unresolved application errors.", _url("hq:bugs_list") + "?severity=critical")
    if ops.get("failed_payments_7d"):
        add("critical", f"{ops['failed_payments_7d']} failed payment{'s' if ops['failed_payments_7d'] != 1 else ''} this week",
            "Subscription payments that did not go through.", _url("hq:invoices"))
    if subs["at_risk"]:
        add("high", f"{subs['at_risk']} subscription{'s' if subs['at_risk'] != 1 else ''} past due or suspended",
            "Paying businesses at risk of churning.", _url("hq:subscriptions") + "?status=past_due")
    if rev["overdue_count"]:
        add("high", f"{rev['overdue_count']} overdue invoice{'s' if rev['overdue_count'] != 1 else ''}",
            f"MWK {rev['outstanding_total']:,.0f} outstanding in total.", _url("hq:invoices"))
    if subs["trials_expiring_count"]:
        add("high", f"{subs['trials_expiring_count']} trial{'s' if subs['trials_expiring_count'] != 1 else ''} end within 7 days",
            "Convert them before they lapse.", _url("hq:subscriptions") + "?status=trial")
    if ops.get("open_tickets"):
        add("medium", f"{ops['open_tickets']} open support ticket{'s' if ops['open_tickets'] != 1 else ''}",
            "Merchants waiting for an answer.", "/support/hq/tickets/")
    if act["never_started"]:
        add("medium", f"{act['never_started']} business{'es' if act['never_started'] != 1 else ''} never started trading",
            "Signed up over a week ago, nothing recorded yet. An onboarding call helps.", _url("hq:business_directory"))
    if act["gone_quiet"]:
        add("medium", f"{act['gone_quiet']} business{'es' if act['gone_quiet'] != 1 else ''} gone quiet",
            "Traded before, nothing in 30 days.", _url("hq:business_directory"))
    if ops.get("comms_blocking"):
        add("low", "Email campaigns cannot be sent", "Blocked by: " + ", ".join(ops["comms_blocking"]) + ".",
            _url("hq:comms_home"))
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    return sorted(items, key=lambda i: order[i["level"]])


def build(now=None) -> dict:
    now = now or timezone.now()
    rev, subs, act, ops = revenue(now), subscriptions(now), activity(now), operations(now)
    return {"revenue": rev, "subs": subs, "activity": act, "ops": ops,
            "actions": actions(rev, subs, act, ops), "generated_at": now}
