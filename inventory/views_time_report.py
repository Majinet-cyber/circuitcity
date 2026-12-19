"""Attendance reports and month end; time-away policies and reviews (2026-12-19)."""
from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from inventory.models import Location
from inventory.models_attendance import AttendanceAdjustment as Adj
from inventory.models_attendance import AttendanceMonth, AttendancePolicy
from inventory.services import attendance_policy as P
from inventory.services import attendance_report as R


def _biz_id(request) -> int:
    from inventory.views_time import _active_biz_id

    bid = _active_biz_id(request)
    if not bid:
        raise Http404
    return bid


def _manages(request, bid) -> bool:
    from inventory.views_time import _can_manage_time_logs

    return _can_manage_time_logs(request.user, bid)


def _date(s):
    try:
        return date.fromisoformat(str(s or ""))
    except ValueError:
        return None


def _period(request):
    """(first day, last day, key, label) for the chosen range, in local time."""
    today = timezone.localdate()
    key = request.GET.get("range") or "month"
    a, b = _date(request.GET.get("from")), _date(request.GET.get("to"))
    if key == "custom" and a and b:
        a, b = min(a, b), max(a, b)
        b = min(b, a + timedelta(days=366))
        return a, b, "custom", f"{a:%d %b %Y} to {b:%d %b %Y}"
    if key == "today":
        return today, today, "today", f"{today:%d %b %Y}"
    if key == "week":
        a = today - timedelta(days=today.weekday())
        return a, today, "week", f"week from {a:%d %b %Y}"
    if key == "last_month":
        y, m = R.previous_month(today)
        a = date(y, m, 1)
        return a, today.replace(day=1) - timedelta(days=1), "last_month", f"{a:%B %Y}"
    return today.replace(day=1), today, "month", f"{today:%B %Y}"


@login_required
@require_http_methods(["GET"])
def time_report(request):
    if not R.enabled():
        raise Http404
    bid = _biz_id(request)
    manager = _manages(request, bid)
    first, last, key, label = _period(request)
    start, end = R.local_day(first), R.local_day(last + timedelta(days=1))
    stores = list(Location.objects.filter(business_id=bid).order_by("name")) if manager else []
    loc = None
    if request.GET.get("store") and manager:
        loc = next((s for s in stores if str(s.id) == request.GET["store"]), None)
        if loc is None:
            raise Http404
    uid = None if manager else request.user.id
    if manager and request.GET.get("person"):
        uid = int(request.GET["person"]) if request.GET["person"].isdigit() else 0
    if P.enabled():
        P.sync(bid, start, end)
    r = R.build(bid, start, end, user_id=uid, location_id=loc.id if loc else None)
    if manager and uid and not r["rows"]:
        from tenants.models import Membership

        if not Membership.objects.filter(business_id=bid, user_id=uid).exists():
            raise Http404
    if loc:
        label = f"{label}, {loc.name}"
    stem = f"attendance_{first}_{last}"
    fmt = request.GET.get("format")
    if fmt == "csv":
        resp = HttpResponse(R.to_csv(r), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{stem}.csv"'
        return resp
    if fmt == "pdf":
        from tenants.models import Business

        resp = HttpResponse(R.to_pdf(r, Business.objects.get(pk=bid), label), content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{stem}.pdf"'
        return resp

    keep = {k: v for k, v in (("store", loc.id if loc else ""), ("person", uid if manager and uid else "")) if v}
    this = {**keep, "range": key, **({"from": first, "to": last} if key == "custom" else {})}
    rows = []
    for x in r["rows"]:
        rows.append({**x, "cells": [(c, R.cell(x, k)) for c, k in R.COLUMNS],
                     "work": R.hm(x["worked"]), "hm": {k: R.hm(x[k]) for k in R.SECS},
                     "late": R.cell(x, "late_minutes"),
                     "url": "?" + urlencode({**this, "person": x["user_id"]}),
                     "shifts": [{**s, "hm": {k: R.hm(s[k]) for k in R.SECS}} for s in reversed(x["shifts"])]})
    month = versions = None
    if manager and key == "last_month" and not loc and not uid:
        y, m = first.year, first.month
        R.close_month(bid, y, m, user=request.user)
        versions = list(AttendanceMonth.objects.filter(business_id=bid, year=y, month=m).select_related("created_by"))
        month = {"row": versions[0], "changed": versions[0].data != R._plain(r), "year": y, "month": m}
    return render(request, "inventory/time_report.html", {
        "active_tab": "time_logs", "manager": manager, "rows": rows, "total": r["total"],
        "total_hm": {k: R.hm(r["total"][k]) for k in R.SECS}, "label": label, "key": key, "first": first, "last": last,
        "stores": stores, "store": loc, "one": rows[0] if uid and rows else None, "month": month, "versions": versions,
        "ranges": [(k, t, "?" + urlencode({**keep, "range": k})) for k, t in
                   (("today", "Today"), ("week", "Week"), ("month", "This month"), ("last_month", "Last month"))],
        "everyone_url": "?" + urlencode({k: v for k, v in this.items() if k != "person"}),
        "csv_url": "?" + urlencode({**this, "format": "csv"}), "pdf_url": "?" + urlencode({**this, "format": "pdf"}),
        "policy_on": P.enabled(),
    })


@login_required
@require_http_methods(["POST"])
def time_month_again(request):
    """Save a new version of a closed month after corrections. The earlier version stays."""
    bid = _biz_id(request)
    if not R.enabled() or not _manages(request, bid):
        raise Http404
    try:
        y, m = int(request.POST.get("year", "")), int(request.POST.get("month", ""))
        row, made = R.close_month(bid, y, m, user=request.user, again=True)
        messages.success(request, f"Saved as version {row.version}." if made else "Nothing has changed since it was saved.")
    except (ValueError, OverflowError):
        messages.error(request, "That month is not over yet.")
    return redirect(reverse("inventory:time_report") + "?range=last_month")


# ---------------------------------------------------------------- reviews
ACTIONS = {"explain": lambda a, b, u, n: P.explain(a, b, user=u, text=n),
           "waive": lambda a, b, u, n: P.waive(a, b, user=u, note=n),
           "approve": lambda a, b, u, n: P.approve(a, b, user=u, note=n),
           "reverse": lambda a, b, u, n: P.reverse(a, b, user=u, note=n)}
DONE = {"explain": "Your explanation was sent.", "waive": "Waived. Nothing is deducted.",
        "approve": "Approved. It will show on the next payslip.", "reverse": "Reversed. The money goes back."}


@login_required
@require_http_methods(["GET", "POST"])
def time_reviews(request):
    bid = _biz_id(request)
    if not P.enabled():
        raise Http404
    decider = P.can_decide(request.user, bid)
    if request.method == "POST":
        act = request.POST.get("action")
        if act not in ACTIONS:
            raise Http404
        try:
            adj = Adj.objects.only("id", "user_id").get(pk=int(request.POST.get("id", "")), business_id=bid)
        except (Adj.DoesNotExist, ValueError):
            raise Http404
        if not decider and adj.user_id != request.user.id:
            raise Http404  # agents never learn about each other's reviews
        try:
            ACTIONS[act](adj.id, bid, request.user, request.POST.get("note", ""))
            messages.success(request, DONE[act])
        except P.PolicyError as e:
            messages.error(request, str(e))
        return redirect("inventory:time_reviews")
    today = timezone.localdate()
    P.sync(bid, R.local_day(today - timedelta(days=40)), timezone.now())
    qs = (Adj.objects.filter(business_id=bid).select_related("user", "location", "policy", "decided_by")
          .prefetch_related("events__actor"))
    if not decider:
        qs = qs.filter(user=request.user)
    todo = list(qs.filter(status__in=(Adj.PROPOSED, Adj.DISPUTED))[:100])
    for a in todo:
        a.mine = a.user_id == request.user.id
        a.can_approve = bool(a.amount) and a.policy.method == AttendancePolicy.PER_MINUTE
    done = list(qs.exclude(status__in=(Adj.PROPOSED, Adj.DISPUTED))[:50])
    for a in done:
        a.mine = a.user_id == request.user.id
    return render(request, "inventory/time_reviews.html", {
        "active_tab": "time_logs", "todo": todo, "done": done, "decider": decider})


@login_required
@require_http_methods(["GET", "POST"])
def time_policy(request):
    from tenants.models import Membership

    bid = _biz_id(request)
    if not P.enabled() or not P.can_decide(request.user, bid):
        raise Http404
    stores = list(Location.objects.filter(business_id=bid).order_by("name"))
    posted, error = None, ""
    if request.method == "POST":
        loc = next((s for s in stores if str(s.id) == request.POST.get("store")), None)
        if loc is None:
            raise Http404
        try:
            p = P.save_policy(loc, user=request.user, on=request.POST.get("on") == "1",
                              grace=request.POST.get("grace"), method=request.POST.get("method") or "flag",
                              rate=request.POST.get("rate"), max_per_day=request.POST.get("max_per_day"),
                              authority=request.POST.get("authority"), exempt=request.POST.getlist("exempt"))
            messages.success(request, f"{loc.name}: {'policy is on from now' if p.enabled else 'policy is off'}.")
            return redirect("inventory:time_policy")
        except P.PolicyError as e:
            posted, error = loc.id, str(e)
    staff = [(m.user_id, m.user.get_full_name() or m.user.username) for m in
             Membership.objects.filter(business_id=bid, status="ACTIVE").exclude(role="MANAGER").select_related("user")]
    cards = []
    for s in stores:
        p = P.latest(s)
        v = {"on": bool(p and p.enabled), "grace": p.grace_minutes if p else 5, "method": p.method if p else "flag",
             "rate": p.rate_per_minute or "" if p else "", "max_per_day": p.max_per_day or "" if p else "",
             "authority": p.authority if p else "", "exempt": p.exempt_user_ids if p else []}
        if posted == s.id:  # keep what was typed
            v.update(on=request.POST.get("on") == "1", exempt=[int(x) for x in request.POST.getlist("exempt") if x.isdigit()],
                     **{k: request.POST.get(k, "") for k in ("grace", "method", "rate", "max_per_day", "authority")})
        cards.append({"store": s, "policy": p, "v": v, "error": error if posted == s.id else ""})
    return render(request, "inventory/time_policy.html", {"active_tab": "time_logs", "cards": cards, "staff": staff},
                  status=400 if error else 200)
