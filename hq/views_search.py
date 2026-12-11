"""HQ global search (backs the Ctrl+K command palette).

HQ admins only. At least two characters; at most PER_GROUP results per group, so a
broad query can never dump a table. Returns only what is needed to recognise a
record and open it; never passwords, tokens or financial detail.
"""
from __future__ import annotations

import logging

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import JsonResponse
from django.urls import NoReverseMatch, reverse

from hq.permissions import hq_admin_required

log = logging.getLogger(__name__)
PER_GROUP = 6

# Quick commands: HQ pages, matched by name or keyword.
PAGES = [
    ("Command centre", "hq:home", "dashboard overview today actions"),
    ("Businesses", "hq:business_directory", "merchants directory stores"),
    ("Financial readiness", "hq:business_credit_scores", "credit score readiness"),
    ("Subscriptions", "hq:subscriptions", "plans trials billing renewals"),
    ("Invoices", "hq:invoices", "billing payments outstanding"),
    ("Agents", "hq:agents", "staff field agents"),
    ("Communications", "hq:comms_home", "email campaigns sender newsletter"),
    ("New email campaign", "hq:comms_new", "compose email campaign"),
    ("SMS, airtime & data", "hq:messaging", "sms airtime bundles africa's talking"),
    ("Marketplace leads", "hq:marketplace_leads", "marketplace commission gmv"),
    ("Bug monitor", "hq:bugs_list", "errors exceptions incidents"),
    ("Admin audit", "hq:audit_log", "audit history actions"),
    ("Support tickets", "support:hq_ticket_list", "tickets help support"),
]


def _url(name, *args):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ""


def _group(label, items):
    return {"group": label, "items": [i for i in items if i.get("url")]}


def search(q: str) -> list[dict]:
    q = (q or "").strip()
    if len(q) < 2:
        return []
    groups = []
    ql = q.lower()

    pages = [{"title": t, "sub": "Go to page", "url": _url(n)} for t, n, kw in PAGES
             if ql in t.lower() or any(w.startswith(ql) for w in kw.split())]
    groups.append(_group("Pages", pages[:PER_GROUP]))

    try:
        from tenants.models import Business

        bq = Q(name__icontains=q) | Q(slug__icontains=q) | Q(created_by__email__icontains=q)
        if q.isdigit():
            bq |= Q(pk=int(q))
        biz = Business.objects.filter(bq).select_related("created_by").order_by("name")[:PER_GROUP]
        groups.append(_group("Businesses", [
            {"title": b.name, "sub": f"#{b.pk} · {b.get_business_kind_display() if hasattr(b, 'get_business_kind_display') else b.business_kind} · {b.status.title()}",
             "url": _url("hq:business_detail", b.pk)} for b in biz]))
    except Exception:
        log.exception("hq search: businesses")

    try:
        User = get_user_model()
        users = (User.objects.filter(Q(email__icontains=q) | Q(username__icontains=q) | Q(first_name__icontains=q)
                                     | Q(last_name__icontains=q)).order_by("email")[:PER_GROUP])
        groups.append(_group("People", [
            {"title": (u.get_full_name() or u.username), "sub": u.email or "No email",
             "url": _url("hq:account_detail", u.pk)} for u in users]))
    except Exception:
        log.exception("hq search: people")

    try:
        from billing.models import Invoice

        inv = Invoice.objects.filter(Q(number__icontains=q) | Q(business__name__icontains=q)).select_related(
            "business").order_by("-created_at")[:PER_GROUP]
        groups.append(_group("Invoices", [
            {"title": i.number, "sub": f"{i.business.name} · {i.get_status_display()}",
             "url": _url("billing:invoice_preview", i.pk)} for i in inv]))
    except Exception:
        log.exception("hq search: invoices")

    try:
        from support.models import Ticket

        tq = Q(reference__icontains=q) | Q(subject__icontains=q) | Q(business__name__icontains=q)
        tickets = Ticket.objects.filter(tq).select_related("business").order_by("-created_at")[:PER_GROUP]
        groups.append(_group("Support tickets", [
            {"title": f"{t.reference} · {t.subject}", "sub": f"{t.business.name} · {t.get_status_display()}",
             "url": _url("support:hq_ticket_detail", t.pk)} for t in tickets]))
    except Exception:
        log.exception("hq search: tickets")

    try:
        from hq.models_bugmonitor import SystemIssue

        bugs = SystemIssue.objects.filter(Q(title__icontains=q) | Q(path__icontains=q) | Q(error_type__icontains=q)
                                          ).order_by("-last_seen_at")[:PER_GROUP]
        groups.append(_group("Errors", [
            {"title": b.title[:120], "sub": f"{b.get_severity_display()} · {b.get_status_display()} · {b.path[:60]}",
             "url": _url("hq:bug_detail", b.pk)} for b in bugs]))
    except Exception:
        log.exception("hq search: errors")

    return [g for g in groups if g["items"]]


@hq_admin_required
def global_search(request):
    return JsonResponse({"q": request.GET.get("q", ""), "groups": search(request.GET.get("q", ""))})
