"""Phones: dealer credit (give phones now, get paid later)."""
from __future__ import annotations

import json
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.decorators import manager_required
from inventory.models_phone_credit import PhoneCredit, PhoneCreditPayment
from inventory.services import phone_credit as svc
from tenants.utils import get_active_business, require_business


def _biz(request):
    return getattr(request, "business", None) or get_active_business(request)


@login_required
@require_business
@manager_required
@require_GET
def credit_home(request):
    business = _biz(request)
    data = svc.summary(business)
    settled = [c for c in data["credits"] if c.balance <= 0][:20]
    return render(request, "phones/credit/home.html", {
        "business": business,
        "s": data,
        "open_credits": sorted(data["open"], key=lambda c: (not c.is_overdue, c.due_date or date.max)),
        "settled_credits": settled,
        "today": timezone.localdate(),
    })


@login_required
@require_business
@manager_required
@require_http_methods(["GET", "POST"])
def credit_new(request):
    business = _biz(request)
    if request.method == "POST":
        try:
            lines = json.loads(request.POST.get("lines") or "[]")
        except ValueError:
            lines = []
        due = None
        raw_due = (request.POST.get("due_date") or "").strip()
        if raw_due:
            try:
                due = date.fromisoformat(raw_due)
            except ValueError:
                due = None
        try:
            credit = svc.give_on_credit(
                business=business, user=request.user,
                dealer_name=request.POST.get("dealer_name", ""),
                dealer_phone=request.POST.get("dealer_phone", ""),
                dealer_shop=request.POST.get("dealer_shop", ""),
                lines=lines, due_date=due, notes=request.POST.get("notes", ""),
            )
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            return render(request, "phones/credit/new.html", _new_ctx(request, business, keep=request.POST))
        messages.success(
            request,
            f"🎉 {credit.phones_count} phone{'s' if credit.phones_count != 1 else ''} given to {credit.dealer_name} "
            f"on credit: MK {credit.total:,.0f} to collect.",
        )
        return redirect("inventory:phone_credit_detail", credit_id=credit.pk)
    return render(request, "phones/credit/new.html", _new_ctx(request, business))


def _new_ctx(request, business, keep=None):
    today = timezone.localdate()
    return {
        "business": business,
        "dealers_json": json.dumps(svc.known_dealers(business)),
        "today": today,
        "due_default": (today + timedelta(days=14)).isoformat(),
        "keep": keep or {},
        "keep_lines": (keep or {}).get("lines", "[]"),
    }


@login_required
@require_business
@manager_required
@require_GET
def stock_search(request):
    business = _biz(request)
    out = []
    for it in svc.in_stock_phones(business, request.GET.get("q", "")):
        out.append({
            "id": it.pk,
            "name": svc.phone_label(it),
            "imei": it.imei or "",
            "price": str(it.selling_price or ""),
            "cost": str(it.order_price or ""),
        })
    return JsonResponse({"items": out})


@login_required
@require_business
@manager_required
@require_GET
def credit_detail(request, credit_id: int):
    business = _biz(request)
    credit = get_object_or_404(PhoneCredit, pk=credit_id, business=business)
    lines = list(credit.lines.select_related("item__product", "sale"))
    return render(request, "phones/credit/detail.html", {
        "business": business,
        "credit": credit,
        "lines": lines,
        "payments": list(credit.payments.select_related("received_by")),
        "methods": PhoneCreditPayment.METHODS,
        "today": timezone.localdate(),
        "paid_pct": int(credit.paid / credit.total * 100) if credit.total else 0,
    })


@login_required
@require_business
@manager_required
@require_POST
def credit_pay(request, credit_id: int):
    business = _biz(request)
    credit = get_object_or_404(PhoneCredit, pk=credit_id, business=business)
    try:
        pay = svc.record_payment(
            credit=credit, user=request.user, amount=request.POST.get("amount", ""),
            method=request.POST.get("method", "cash"), reference=request.POST.get("reference", ""),
        )
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    else:
        credit.refresh_from_db()
        if credit.balance <= 0:
            messages.success(request, f"🎉 {credit.dealer_name} has paid in full. Credit closed.")
        else:
            messages.success(request, f"✅ MK {pay.amount:,.0f} received from {credit.dealer_name}. "
                                      f"MK {credit.balance:,.0f} still to collect.")
    return redirect("inventory:phone_credit_detail", credit_id=credit.pk)


@login_required
@require_business
@manager_required
@require_POST
def payment_reverse(request, payment_id: int):
    business = _biz(request)
    pay = get_object_or_404(PhoneCreditPayment, pk=payment_id, credit__business=business)
    try:
        svc.reverse_payment(payment=pay, user=request.user)
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    else:
        messages.success(request, f"Payment of MK {pay.amount:,.0f} undone.")
    return redirect("inventory:phone_credit_detail", credit_id=pay.credit_id)
