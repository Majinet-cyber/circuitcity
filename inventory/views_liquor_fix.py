"""
Liquor "Fix a mistake": one place for a manager to undo a wrong sale or a
wrong delivery. Every undo keeps the original record and writes an
offsetting one, with who did it and why.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.decorators import manager_required

SALE_DAYS = 3
DELIVERY_DAYS = 14


def _business(request):
    from tenants.services.active_business import get_active_business

    return getattr(request, "business", None) or get_active_business(request)


def _err(e) -> str:
    return "; ".join(getattr(e, "messages", None) or [str(e)])


@login_required
@manager_required
def fix_home(request):
    from inventory.models import LiquorStockMovement
    from inventory.models_verticals import LiquorSale
    from inventory.services.liquor_stock import UNDO_DELIVERY_REASON

    business = _business(request)
    if business is None:
        return redirect("dashboard:home")
    now = timezone.now()

    rows = (LiquorSale.all_objects.filter(business=business, sold_at__gte=now - timedelta(days=SALE_DAYS))
            .select_related("product", "sold_by", "voided_by").order_by("-sold_at", "-pk")[:300])
    sales = OrderedDict()
    for s in rows:
        key = s.cart_ref or f"sale-{s.pk}"
        g = sales.setdefault(key, {"key": key, "cart_ref": s.cart_ref, "sale_id": s.pk, "at": s.sold_at,
                                   "by": s.sold_by, "lines": [], "total": Decimal("0"), "voided": True,
                                   "void_reason": "", "voided_by": None, "credit": False, "method": s.payment_method})
        g["lines"].append(s)
        g["total"] += s.total_price or 0
        g["credit"] = g["credit"] or s.is_credit
        if not s.is_voided:
            g["voided"] = False
        else:
            g["void_reason"], g["voided_by"] = s.void_reason, s.voided_by

    undone = set()
    for n in (LiquorStockMovement.objects.filter(business=business, reason=UNDO_DELIVERY_REASON)
              .values_list("notes", flat=True)):
        if n.startswith("[undo:"):
            try:
                undone.add(int(n[6:n.index("]")]))
            except ValueError:
                pass
    deliveries = list(LiquorStockMovement.objects.filter(
        business=business, movement_type=LiquorStockMovement.RECEIPT,
        created_at__gte=now - timedelta(days=DELIVERY_DAYS)).select_related("product", "created_by")[:200])
    for d in deliveries:
        d.undone = d.pk in undone

    live_sales = [g for g in sales.values() if not g["voided"]]
    return render(request, "liquor_v3/fix_mistakes.html", {
        "business": business, "sales": list(sales.values()), "deliveries": deliveries,
        "sale_days": SALE_DAYS, "delivery_days": DELIVERY_DAYS,
        "open_sales": len(live_sales), "open_deliveries": sum(1 for d in deliveries if not d.undone),
    })


@login_required
@manager_required
@require_POST
def undo_sale(request):
    from inventory.services.liquor_sale import void_liquor_cart, void_liquor_sale

    business = _business(request)
    reason = (request.POST.get("reason") or "").strip()
    cart_ref = (request.POST.get("cart_ref") or "").strip()
    sale_id = request.POST.get("sale_id")
    if not reason:
        messages.error(request, "Say why the sale is being undone.")
        return redirect("liquor:fix_mistakes")
    try:
        with transaction.atomic():
            if cart_ref:
                res = void_liquor_cart(business=business, cart_ref=cart_ref, user=request.user, reason=reason)
            else:
                res = void_liquor_sale(business=business, sale_id=int(sale_id), user=request.user, reason=reason)
        extra = []
        if res.get("stock_restored"):
            extra.append("stock put back")
        if res.get("refunded"):
            extra.append(f"MK {res['refunded']:,.0f} refund recorded")
        if res.get("credit_cancelled"):
            extra.append("customer credit cancelled")
        messages.success(request, "Sale undone" + (f": {', '.join(extra)}." if extra else "."))
    except (ValidationError, ValueError, TypeError) as e:
        messages.error(request, f"Could not undo the sale. {_err(e)}")
    return redirect(reverse("liquor:fix_mistakes") + "#sales")


@login_required
@manager_required
@require_POST
def undo_delivery(request, movement_id: int):
    from inventory.services.liquor_stock import undo_receipt

    business = _business(request)
    try:
        res = undo_receipt(business=business, movement_id=movement_id, user=request.user,
                           reason=request.POST.get("reason") or "")
        messages.success(request, f"Delivery undone: {res['units_removed']} {res['product']} taken off stock.")
    except ValidationError as e:
        messages.error(request, f"Could not undo the delivery. {_err(e)}")
    return redirect(reverse("liquor:fix_mistakes") + "#deliveries")
