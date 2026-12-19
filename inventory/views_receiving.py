"""Stock received: the history of deliveries recorded through the shared stock-receiving engine.

Managers only (it shows purchase costs). One business sees only its own receipts; another business's
receipt is a 404.
"""
from __future__ import annotations

from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import render

from inventory.models_receiving import StockReceipt
from tenants.utils import get_active_business, manager_required, require_business


@login_required
@require_business
@manager_required
def receiving_list(request):
    business = get_active_business(request)
    qs = StockReceipt.objects.filter(business=business).select_related("received_by", "location")
    q = " ".join((request.GET.get("q") or "").split())[:80]
    if q:
        qs = qs.filter(Q(supplier_name__icontains=q) | Q(invoice_ref__icontains=q) |
                       Q(lines__product_label__icontains=q) | Q(lines__barcode=q)).distinct()
    totals = qs.aggregate(goods=Sum("goods_cost"), extra=Sum("extra_costs"))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "inventory/receiving_list.html", {
        "page": page, "q": q, "count": qs.count(),
        "goods": totals["goods"] or Decimal("0"), "extra": totals["extra"] or Decimal("0"),
        "uncosted": qs.filter(uncosted_lines__gt=0).count(),
        "page_title": "Stock received",
    })


@login_required
@require_business
@manager_required
def receiving_detail(request, receipt_id: int):
    business = get_active_business(request)
    receipt = StockReceipt.objects.filter(pk=receipt_id, business=business).select_related(
        "received_by", "location").first()
    if receipt is None:
        raise Http404
    return render(request, "inventory/receiving_detail.html", {
        "r": receipt, "lines": receipt.lines.all(), "page_title": "Delivery",
    })
