# inventory/verticals/welding.py
"""
Welding Manager vertical adapter.
Provides dashboard, quotes, jobs, materials, and invoice generation.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from decimal import Decimal
from typing import Dict

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from inventory.authz import require_business_kind
from inventory.business_kinds import BusinessKind
from inventory.models_welding import (
    WeldingEstimatorTuning,
    WeldingInvoice,
    WeldingInvoiceStatus,
    WeldingJob,
    WeldingJobStatus,
    WeldingMaterial,
    WeldingMaterialCategory,
    WeldingMaterialStockMove,
    WeldingMaterialUnit,
    WeldingNotebookEntry,
    WeldingNotebookJobType,
    WeldingNotebookStatus,
    WeldingQuote,
    WeldingQuoteCost,
    WeldingQuoteLineItem,
    WeldingQuoteStatus,
    WeldingTemplate,
)
from inventory.services.welding_branding import (
    branding_profile_for_business,
    branding_profile_for_quote,
    branding_snapshot_for_business,
    get_or_create_branding_settings,
)
from inventory.services.welding_estimator import (
    bom_items_to_json,
    cost_breakdown_to_json,
    generate_quote_from_template,
    get_default_materials,
    get_default_templates,
    material_to_data,
    seed_default_materials,
    tuning_to_data,
)
from inventory.services.welding_finance import (
    append_adjustment_notes,
    apply_line_adjustments,
    build_invoice_line_items_from_quote,
    default_payment_milestones,
    payment_milestones_from_post,
    quote_bom_snapshot,
    quote_finance_metadata,
    quote_specs_with_customer_details,
    quote_totals,
    record_invoice_payment,
    sync_quote_totals,
    to_decimal,
)
from inventory.services.welding_pdf import generate_quote_pdf
from inventory.services.welding_workshop_simulator import (
    DEFAULT_WORKSHOP_ROWS,
    MATERIAL_CATEGORIES,
    UNIT_CHOICES,
    compute_workshop_estimate,
)
from inventory.services.welding_marketplace import (
    WELDING_MARKETPLACE_CATEGORIES,
    build_welding_listing_defaults,
    create_welding_marketplace_listing,
)
from inventory.verticals import base
from tenants.utils import require_business
from tenants.utils_roles import is_manager


# ==============================================================================
# SEEDING HELPER
# ==============================================================================


def ensure_materials_seeded(business):
    """
    Ensure default welding materials are seeded for this business.
    Idempotent: only creates materials that don't exist.
    """
    existing_codes = list(
        WeldingMaterial.objects.filter(business=business).values_list("code", flat=True)
    )
    
    to_seed = seed_default_materials(existing_codes)
    
    created_materials = []
    for mat in to_seed:
        material = WeldingMaterial.objects.create(
            business=business,
            code=mat["code"],
            name=mat["name"],
            category=mat["category"],
            unit=mat["unit"],
            price_mwk=mat["default_price"],
            is_seeded=True,
            price_confirmed=False,  # a suggestion until the workshop confirms it
        )
        created_materials.append(material)
    
    return created_materials


def ensure_templates_seeded():
    """
    Ensure default welding templates exist.
    Templates are global (business=null).
    """
    existing_codes = set(WeldingTemplate.objects.values_list("code", flat=True))
    
    for tpl in get_default_templates():
        if tpl["code"] not in existing_codes:
            WeldingTemplate.objects.create(
                business=None,  # Global template
                code=tpl["code"],
                name=tpl["name"],
                params_schema=tpl.get("params_schema", {}),
                base_bom=tpl.get("base_bom", {}),
                default_labour_hours=Decimal(str(tpl.get("default_labour_hours", 4))),
            )


def _welding_manager_required(request, business) -> bool:
    return bool(is_manager(request.user, business))


def _quote_customer_post_data(post) -> dict[str, str]:
    return {
        "customer_name": (post.get("customer_name") or "").strip(),
        "customer_contact_person": (post.get("customer_contact_person") or "").strip(),
        "customer_phone": (post.get("customer_phone") or "").strip(),
        "customer_email": (post.get("customer_email") or "").strip(),
        "customer_address": (post.get("customer_address") or "").strip(),
        "customer_notes": (post.get("customer_notes") or "").strip(),
    }


def _normalize_range_key(active_range: str) -> str:
    return {"last7": "7d", "last30": "30d"}.get(active_range, active_range)


def _decimal_display(value) -> str:
    value = Decimal(str(value or "0"))
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


# ==============================================================================
# DASHBOARD
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def dashboard(request: HttpRequest) -> HttpResponse:
    """Welding Manager dashboard with KPIs and quick actions."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    if not business:
        return redirect("verticals:no_business")
    
    # Ensure materials are seeded on first visit
    seeded = ensure_materials_seeded(business)
    if seeded:
        messages.info(request, f"Initialized {len(seeded)} default materials for your workshop.")
    
    # Ensure templates exist
    ensure_templates_seeded()
    
    # Import the Revenue and Cost models
    from inventory.models_welding import WeldingRevenue, WeldingCost
    
    today = timezone.localdate()
    
    # Parse date range from request
    from inventory.verticals.base import parse_date_range_from_request
    date_range = parse_date_range_from_request(request)
    active_range = _normalize_range_key(date_range["active_range"])
    start_date = date_range["start_date"]
    end_date = date_range["end_date"]
    
    # Support custom start/end dates
    start_param = request.GET.get("start", "")
    end_param = request.GET.get("end", "")
    
    if start_param and end_param:
        try:
            from datetime import date as date_class
            start_date = date_class.fromisoformat(start_param)
            end_date = date_class.fromisoformat(end_param) + timedelta(days=1)  # Make end_date exclusive
            active_range = "custom"
            range_label = f"{start_date.strftime('%b %d')} - {(end_date - timedelta(days=1)).strftime('%b %d, %Y')}"
        except (ValueError, TypeError):
            # Invalid dates, fall back to active_range
            pass
    
    # Generate range label
    if active_range == "custom":
        pass  # Already set above
    elif active_range == "7d":
        range_label = "Last 7 Days"
    elif active_range == "30d":
        range_label = "Last 30 Days"
    else:  # mtd
        range_label = "Month to Date"
    
    # Convert dates to timezone-aware datetimes for filtering
    start_dt = timezone.make_aware(timezone.datetime.combine(start_date, timezone.datetime.min.time()))
    end_dt = timezone.make_aware(timezone.datetime.combine(end_date, timezone.datetime.min.time()))
    
    # Quote stats (filtered by date range)
    quotes = WeldingQuote.objects.filter(business=business)
    quotes_in_range = quotes.filter(created_at__gte=start_dt, created_at__lt=end_dt)
    quotes_pending = quotes.filter(status__in=[WeldingQuoteStatus.DRAFT, WeldingQuoteStatus.SENT])
    quotes_accepted = quotes.filter(status=WeldingQuoteStatus.ACCEPTED)
    
    # Job stats (filtered by date range)
    jobs = WeldingJob.objects.filter(business=business)
    jobs_active = jobs.filter(status__in=[WeldingJobStatus.PENDING, WeldingJobStatus.IN_PROGRESS])
    # Pipeline stages are exactly the job statuses the jobs list filters by (one source of truth).
    jobs_waiting = jobs.filter(status=WeldingJobStatus.PENDING)
    jobs_in_progress = jobs.filter(status=WeldingJobStatus.IN_PROGRESS)
    jobs_ready = jobs.filter(status=WeldingJobStatus.READY)
    jobs_completed_in_range = jobs.filter(
        status=WeldingJobStatus.DELIVERED,
        delivered_at__gte=start_dt,
        delivered_at__lt=end_dt,
    )
    
    # Revenue in range. Paid invoices are the primary source; delivered jobs without
    # invoice payments remain as a fallback so existing delivered-job workflows keep reporting.
    invoice_payments_in_range = WeldingInvoice.objects.filter(
        business=business,
        status__in=[WeldingInvoiceStatus.PAID, WeldingInvoiceStatus.PARTIAL],
        paid_date__gte=start_date,
        paid_date__lt=end_date,
    ).aggregate(
        total=Coalesce(Sum("amount_paid"), Decimal("0"))
    )["total"]

    unbilled_jobs_completed_in_range = jobs_completed_in_range.exclude(
        invoices__amount_paid__gt=0
    ).distinct()
    job_revenue_in_range = unbilled_jobs_completed_in_range.aggregate(
        total=Coalesce(Sum("final_price"), Decimal("0"))
    )["total"]
    
    # Additional revenue from WeldingRevenue entries
    additional_revenue = WeldingRevenue.objects.filter(
        business=business,
        received_on__gte=start_date,
        received_on__lt=end_date,
    ).aggregate(
        total=Coalesce(Sum("amount"), Decimal("0"))
    )["total"]
    
    # Total revenue = payments + unbilled delivered jobs + additional revenue
    total_revenue_in_range = invoice_payments_in_range + job_revenue_in_range + additional_revenue
    
    # Costs in range from WeldingCost entries
    total_costs_in_range = WeldingCost.objects.filter(
        business=business,
        incurred_on__gte=start_date,
        incurred_on__lt=end_date,
    ).aggregate(
        total=Coalesce(Sum("amount"), Decimal("0"))
    )["total"]
    
    # Profit = Revenue - Costs
    profit_in_range = total_revenue_in_range - total_costs_in_range
    
    # Invoice stats
    invoices = WeldingInvoice.objects.filter(business=business)
    invoices_unpaid = invoices.filter(status__in=[
        WeldingInvoiceStatus.SENT,
        WeldingInvoiceStatus.PARTIAL,
        WeldingInvoiceStatus.OVERDUE,
    ])
    total_outstanding = invoices_unpaid.aggregate(
        total=Coalesce(Sum("total"), Decimal("0")) - Coalesce(Sum("amount_paid"), Decimal("0"))
    )
    
    # Materials low stock
    low_stock_materials = WeldingMaterial.objects.filter(
        business=business,
        is_active=True,
    ).filter(
        quantity_in_stock__lte=F("low_stock_threshold"),
    ).exclude(low_stock_threshold__isnull=True)
    
    # Recent quotes
    recent_quotes = quotes.order_by("-created_at")[:5]
    
    # Recent jobs
    recent_jobs = jobs.order_by("-created_at")[:5]
    
    # Build chart data for the selected range (show up to 30 days, or actual range if smaller)
    days_to_show = min((end_date - start_date).days, 30)
    if days_to_show > 14:
        # Show last 14 days of the range
        chart_start_date = end_date - timedelta(days=14)
    else:
        chart_start_date = start_date
    
    # Money-in trend: the same three sources as the money-in total (payments, delivered
    # jobs with no invoice payment, other revenue), so the chart and the totals agree.
    revenue_lookup: dict = {}

    def _add(rows, key):
        for r in rows:
            revenue_lookup[r["d"]] = revenue_lookup.get(r["d"], 0) + int(r[key] or 0)

    _add(
        WeldingInvoice.objects.filter(
            business=business,
            status__in=[WeldingInvoiceStatus.PAID, WeldingInvoiceStatus.PARTIAL],
            paid_date__gte=chart_start_date, paid_date__lt=end_date,
        ).values(d=F("paid_date")).annotate(v=Sum("amount_paid")),
        "v",
    )
    _add(
        WeldingJob.objects.filter(
            business=business, status=WeldingJobStatus.DELIVERED,
            delivered_at__date__gte=chart_start_date, delivered_at__date__lt=end_date,
        ).exclude(invoices__amount_paid__gt=0)
        .annotate(d=TruncDate("delivered_at")).values("d").annotate(v=Sum("final_price")),
        "v",
    )
    _add(
        WeldingRevenue.objects.filter(
            business=business, received_on__gte=chart_start_date, received_on__lt=end_date,
        ).values(d=F("received_on")).annotate(v=Sum("amount")),
        "v",
    )
    
    # Quotes & Jobs trend by creation date
    quotes_by_day = (
        WeldingQuote.objects.filter(
            business=business,
            created_at__date__gte=chart_start_date,
            created_at__date__lt=end_date,
        )
        .annotate(date=TruncDate("created_at"))
        .values("date")
        .annotate(count=Count("id"))
        .order_by("date")
    )
    jobs_by_day = (
        WeldingJob.objects.filter(
            business=business,
            created_at__date__gte=chart_start_date,
            created_at__date__lt=end_date,
        )
        .annotate(date=TruncDate("created_at"))
        .values("date")
        .annotate(count=Count("id"))
        .order_by("date")
    )
    
    quotes_lookup = {q["date"]: q["count"] for q in quotes_by_day}
    jobs_lookup = {j["date"]: j["count"] for j in jobs_by_day}
    
    # Build chart data arrays
    revenue_trend = []
    quotes_jobs_trend = []
    chart_days = (end_date - chart_start_date).days
    for i in range(chart_days):
        d = chart_start_date + timedelta(days=i)
        date_str = d.strftime("%b %d")
        revenue_trend.append({
            "date": date_str,
            "revenue": revenue_lookup.get(d, 0),
        })
        quotes_jobs_trend.append({
            "date": date_str,
            "quotes": quotes_lookup.get(d, 0),
            "jobs": jobs_lookup.get(d, 0),
        })
    
    # Insights section - stats for the selected period
    jobs_created_in_range = jobs.filter(created_at__gte=start_dt, created_at__lt=end_dt).count()
    jobs_completed_count = jobs_completed_in_range.count()
    avg_job_value = job_revenue_in_range / jobs_completed_count if jobs_completed_count > 0 else Decimal("0")
    
    # Top job category (if template is used)
    top_categories = (
        jobs_completed_in_range.filter(template__isnull=False)
        .values("template__name")
        .annotate(count=Count("id"))
        .order_by("-count")[:1]
    )
    top_job_category = top_categories[0]["template__name"] if top_categories else "N/A"
    
    # Outstanding jobs (not delivered)
    outstanding_jobs = jobs.exclude(status__in=[WeldingJobStatus.DELIVERED, WeldingJobStatus.CANCELLED]).count()

    # Top clients by total quote value (all time)
    top_clients = (
        WeldingQuote.objects.filter(business=business)
        .exclude(customer_name="")
        .values("customer_name", "customer_phone")
        .annotate(
            total_value=Coalesce(Sum("total"), Decimal("0")),
            quote_count=Count("id"),
        )
        .order_by("-total_value")[:5]
    )

    # Overdue / delayed jobs: active jobs older than 14 days
    cutoff = timezone.now() - timedelta(days=14)
    delayed_jobs = jobs.filter(
        status__in=[WeldingJobStatus.PENDING, WeldingJobStatus.IN_PROGRESS],
        created_at__lt=cutoff,
    ).count()

    from inventory.services.welding_money import summary as money_summary

    ctx.update({
        "money": money_summary(business, start_date, end_date),
        "jobs_waiting_count": jobs_waiting.count(),
        "jobs_in_progress_count": jobs_in_progress.count(),
        "active_tab": "dashboard",
        "hero_title": "Welding Manager",
        "hero_blurb": "Create quotes in seconds, track jobs, and generate invoices quickly.",
        
        # Date range context
        "active_range": active_range,
        "range_label": range_label,
        "start_date_param": start_param,
        "end_date_param": end_param,
        
        # KPIs (filtered by date range)
        "quotes_this_month": quotes_in_range.count(),
        "quotes_pending": quotes_pending.count(),
        "jobs_active": jobs_active.count(),
        "jobs_ready": jobs_ready.count(),
        "revenue_this_month": total_revenue_in_range,
        "invoice_payments_this_month": invoice_payments_in_range,
        "costs_this_month": total_costs_in_range,
        "profit_this_month": profit_in_range,
        "total_outstanding": total_outstanding.get("total", Decimal("0")),
        
        # Low stock alert
        "low_stock_count": low_stock_materials.count(),
        "low_stock_materials": low_stock_materials[:5],
        
        # Recent activity
        "recent_quotes": recent_quotes,
        "recent_jobs": recent_jobs,
        
        # Chart data (JSON for JavaScript)
        "revenue_trend_json": json.dumps(revenue_trend),
        "quotes_jobs_trend_json": json.dumps(quotes_jobs_trend),
        
        # Insights
        "jobs_created_in_range": jobs_created_in_range,
        "jobs_completed_in_range": jobs_completed_count,
        "avg_job_value": avg_job_value,
        "top_job_category": top_job_category,
        "outstanding_jobs": outstanding_jobs,
        "delayed_jobs": delayed_jobs,
        "top_clients": list(top_clients),

        # Quick action URLs
        "url_create_quote": "/verticals/welding/quotes/create/",
        "url_stock_in": "/verticals/welding/stock-in/",
        "url_materials": "/verticals/welding/materials/",
    })
    
    return render(request, "verticals/welding/dashboard.html", ctx)


# ==============================================================================
# MATERIALS CATALOG
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def materials_list(request: HttpRequest) -> HttpResponse:
    """List all welding materials with search and category filter."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    # Ensure materials seeded
    ensure_materials_seeded(business)
    
    category_filter = request.GET.get("category", "")
    search_query = request.GET.get("q", "").strip()
    
    materials = WeldingMaterial.objects.filter(
        business=business,
        is_active=True,
    ).order_by("category", "name")
    
    if category_filter:
        materials = materials.filter(category=category_filter)
    
    low_stock_only = request.GET.get("low_stock") == "1"
    if low_stock_only:
        materials = materials.filter(
            low_stock_threshold__isnull=False, quantity_in_stock__lte=F("low_stock_threshold")
        )

    if search_query:
        # Search in name, code, and category
        materials = materials.filter(
            models.Q(name__icontains=search_query) |
            models.Q(code__icontains=search_query)
        )
    
    # Count low stock items
    low_stock_count = WeldingMaterial.objects.filter(
        business=business,
        is_active=True,
    ).filter(
        quantity_in_stock__lte=F("low_stock_threshold"),
    ).exclude(low_stock_threshold__isnull=True).count()
    
    unconfirmed_count = WeldingMaterial.objects.filter(business=business, is_active=True, price_confirmed=False).count()

    ctx.update({
        "active_tab": "materials",
        "unconfirmed_count": unconfirmed_count,
        "materials": materials,
        "categories": WeldingMaterialCategory.choices,
        "filter_category": category_filter,
        "search_query": search_query,
        "low_stock_count": low_stock_count,
        "low_stock_only": low_stock_only,
    })
    
    return render(request, "verticals/welding/materials_list.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def material_edit(request: HttpRequest, material_id: int) -> HttpResponse:
    """Edit material price and details."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    material = get_object_or_404(WeldingMaterial, id=material_id, business=business)
    
    if request.method == "POST":
        from decimal import InvalidOperation

        raw_price = (request.POST.get("price") or "").replace(",", "").strip()
        raw_low = (request.POST.get("low_stock_threshold") or "").replace(",", "").strip()
        try:
            price = Decimal(raw_price) if raw_price else material.price_mwk
            low = Decimal(raw_low) if raw_low else None
        except InvalidOperation:
            price = low = None
            messages.error(request, "Enter prices and quantities as numbers, for example 12500.")
        else:
            if price <= 0:
                messages.error(request, "Enter a price above zero. If you don't know it yet, leave it as it is.")
            elif low is not None and low < 0:
                messages.error(request, "The low-stock level can't be negative.")
            else:
                material.name = (request.POST.get("name") or material.name).strip()[:150]
                material.price_mwk = price
                material.low_stock_threshold = low
                material.price_confirmed = True  # saved by the workshop, even if unchanged
                material.save()
                messages.success(request, f"Material '{material.name}' updated.")
                return redirect("verticals:welding_materials_list")
    
    ctx.update({
        "active_tab": "materials",
        "material": material,
        "categories": WeldingMaterialCategory.choices,
        "units": WeldingMaterialUnit.choices,
    })
    
    return render(request, "verticals/welding/material_edit.html", ctx)


# ==============================================================================
# STOCK IN
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def stock_in(request: HttpRequest) -> HttpResponse:
    """Stock in materials (purchases)."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    materials = WeldingMaterial.objects.filter(
        business=business,
        is_active=True,
    ).order_by("category", "name")
    
    if request.method == "POST":
        try:
            # The no-JS fallback select posts material_id_fallback.
            material_id = request.POST.get("material_id") or request.POST.get("material_id_fallback")
            material = get_object_or_404(WeldingMaterial, id=material_id, business=business)
            
            from inventory.services.welding_jobs import receive_material

            res = receive_material(business, request.user, material_id=material.pk,
                                   quantity=request.POST.get("quantity", ""), unit_cost=request.POST.get("unit_cost"),
                                   received_on=request.POST.get("date") or None, notes=request.POST.get("notes", ""))
            quantity, material = res["quantity"], res["material"]

            messages.success(request, f"Stocked in {quantity} x {material.name}")
            
            # Check if more items to add
            if request.POST.get("add_another"):
                return redirect("/verticals/welding/stock-in/")
            return redirect("/verticals/welding/dashboard/")

        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        except Exception as e:
            messages.error(request, f"Error stocking in: {e}")
    
    ctx.update({
        "active_tab": "stock_in",
        "materials": materials,
    })
    
    return render(request, "verticals/welding/stock_in.html", ctx)


# ==============================================================================
# QUOTES
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def quotes_list(request: HttpRequest) -> HttpResponse:
    """List all quotes."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    status_filter = request.GET.get("status", "")
    
    quotes = WeldingQuote.objects.filter(business=business).order_by("-created_at")
    
    if status_filter:
        quotes = quotes.filter(status=status_filter)
    
    ctx.update({
        "active_tab": "quotes",
        "quotes": quotes[:50],
        "status_choices": WeldingQuoteStatus.choices,
        "filter_status": status_filter,
    })
    
    return render(request, "verticals/welding/quotes_list.html", ctx)


class _QuoteFormError(Exception):
    """A quote form problem already explained to the user with messages.error."""


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def quote_create(request: HttpRequest) -> HttpResponse:
    """
    Create a new quote - MANUAL MODE.
    Manager picks materials, enters quantities/prices, adds costs/profit.
    Template selection is OPTIONAL and DOES NOT auto-add materials.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    # Ensure templates exist (for optional guidance)
    ensure_templates_seeded()
    
    templates = WeldingTemplate.objects.filter(
        models.Q(business=None) | models.Q(business=business),
        is_active=True,
    ).order_by("name")
    
    # Get all materials for picker
    materials = WeldingMaterial.objects.filter(
        business=business,
        is_active=True,
    ).order_by("category", "name")
    
    if request.method == "POST":
        try:
            # Basic quote info
            customer_data = _quote_customer_post_data(request.POST)
            customer_name = customer_data["customer_name"]
            branding_profile = branding_profile_for_business(business)
            terms = (request.POST.get("terms", "").strip() or branding_profile.terms)
            
            if not customer_name:
                messages.error(request, "Customer name is required.")
                raise _QuoteFormError("Missing customer name")

            # The payment split must add up to 100%; never swap in defaults silently.
            from decimal import InvalidOperation

            raw_split = [(request.POST.get(f"milestone_{i}_percent") or "").strip() for i in (1, 2, 3)]
            try:
                split = [Decimal(v or "0") for v in raw_split]
            except InvalidOperation:
                split = None
            # Nothing typed -> the standard split applies (unchanged behaviour).
            typed = any(raw_split)
            if typed and (split is None or any(p < 0 for p in split) or sum(split) != Decimal("100")):
                messages.error(request, "Deposit, progress and completion must add up to 100%.")
                raise _QuoteFormError("Payment split does not add up to 100")
            
            # Template is optional (only for labeling/guidance)
            template_id = request.POST.get("template_id")
            template = None
            if template_id:
                template = templates.filter(id=template_id).first()
            
            # Create empty quote
            quote = WeldingQuote.objects.create(
                business=business,
                customer_name=customer_name,
                customer_contact_person=customer_data["customer_contact_person"],
                customer_phone=customer_data["customer_phone"],
                customer_email=customer_data["customer_email"],
                customer_address=customer_data["customer_address"],
                customer_notes=customer_data["customer_notes"],
                template=template,
                specs=quote_specs_with_customer_details(request.POST),
                cost_breakdown=quote_finance_metadata(request.POST),
                branding_snapshot=branding_snapshot_for_business(business),
                terms=terms,
                status=WeldingQuoteStatus.DRAFT,
                created_by=request.user,
                # Start with zero totals - manager will build it
                materials_cost=Decimal("0"),
                labour_cost=Decimal("0"),
                overhead_cost=Decimal("0"),
                subtotal=Decimal("0"),
                total=Decimal("0"),
            )
            
            messages.success(request, f"Quote {quote.quote_number} created. Now add materials and costs.")
            # Redirect to quote builder (detail page with edit mode)
            return redirect(f"/verticals/welding/quotes/{quote.id}/")
            
        except _QuoteFormError:
            pass  # message already shown; the form is re-shown with what was typed
        except Exception as e:
            messages.error(request, f"Error creating quote: {e}")
    
    ctx.update({
        "active_tab": "quotes",
        "form": request.POST if request.method == "POST" else {},
        "templates": templates,
        "materials": materials,
        "categories": WeldingMaterialCategory.choices,
        "default_payment_milestones": default_payment_milestones(),
        "branding_profile": branding_profile_for_business(business),
    })
    
    from django.conf import settings as dj_settings

    template_name = (
        "verticals/welding/quote_create.html"
        if getattr(dj_settings, "EMAJINET_WELDING_QUOTE_STEPS", False)
        else "verticals/welding/quote_create_legacy.html"
    )
    return render(request, template_name, ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def quote_detail(request: HttpRequest, quote_id: int) -> HttpResponse:
    """
    View/edit quote details.
    Shows line items + costs that manager has added.
    Allows editing if status is DRAFT.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)

    if request.method == "POST" and request.POST.get("action") == "update_customer":
        if quote.status != WeldingQuoteStatus.DRAFT:
            messages.error(request, "Only draft quotes can be edited.")
            return redirect(f"/verticals/welding/quotes/{quote.id}/")
        customer_data = _quote_customer_post_data(request.POST)
        if not customer_data["customer_name"]:
            messages.error(request, "Customer name is required.")
            return redirect(f"/verticals/welding/quotes/{quote.id}/")
        for field, value in customer_data.items():
            setattr(quote, field, value)
        specs = dict(quote.specs or {})
        specs["customer_address"] = customer_data["customer_address"]
        specs["customer_notes"] = customer_data["customer_notes"]
        quote.specs = specs
        quote.save(
            update_fields=[
                "customer_name",
                "customer_contact_person",
                "customer_phone",
                "customer_email",
                "customer_address",
                "customer_notes",
                "specs",
                "updated_at",
            ]
        )
        messages.success(request, "Customer details updated.")
        return redirect(f"/verticals/welding/quotes/{quote.id}/")
    
    # Get line items and costs
    line_items = quote.line_items.all()
    costs = quote.costs.all()
    
    # Calculate totals dynamically from the service layer.
    totals = quote_totals(quote)
    
    # Check if editable
    is_editable = quote.status == WeldingQuoteStatus.DRAFT
    
    # Get all materials for picker (if editing)
    materials = None
    if is_editable:
        materials = WeldingMaterial.objects.filter(
            business=business,
            is_active=True,
        ).order_by("category", "name")
    
    materials_json = "[]"
    if materials:
        materials_json = json.dumps(
            [
                {
                    "id": m.id,
                    "name": m.name,
                    "category": m.category,
                    "category_label": m.get_category_display(),
                    "unit": m.unit,
                    "unit_label": m.get_unit_display(),
                    "price_mwk": str(m.price_mwk),
                    "stock": str(m.quantity_in_stock),
                }
                for m in materials
            ],
            default=str,
        )

    ctx.update({
        "active_tab": "quotes",
        "quote": quote,
        "line_items": line_items,
        "costs": costs,
        "materials_total": totals["materials_total"],
        "labour_total": totals["labour_total"],
        "transport_total": totals["transport_total"],
        "other_total": totals["other_total"],
        "profit_total": totals["profit_total"],
        "grand_total": totals["grand_total"],
        "is_editable": is_editable,
        "materials": materials,
        "materials_json": materials_json,
        "categories": WeldingMaterialCategory.choices,
        "branding_profile": branding_profile_for_quote(quote, business),
        "from_studio": (quote.specs or {}).get("source") == "design_studio",
        "versions": _quote_versions(quote),
    })
    
    return render(request, "verticals/welding/quote_detail.html", ctx)


def _quote_versions(quote) -> list:
    """All versions of this quote, oldest first (empty when there is only one)."""
    root = quote.revision_of or quote
    rows = [root] + list(WeldingQuote.objects.filter(revision_of=root, business_id=quote.business_id)
                         .order_by("version", "id"))
    return rows if len(rows) > 1 else []


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_add_line_item(request: HttpRequest, quote_id: int) -> JsonResponse:
    """Add a line item to a quote (AJAX endpoint)."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    
    # Only allow editing draft quotes
    if quote.status != WeldingQuoteStatus.DRAFT:
        return JsonResponse({"error": "Quote is not editable"}, status=400)
    
    try:
        material_id_raw = (request.POST.get("material_id") or "").strip()
        quantity = Decimal(request.POST.get("quantity", "1"))
        unit_price = request.POST.get("unit_price")
        notes = request.POST.get("notes", "")
        custom_name = (
            request.POST.get("custom_material_name")
            or request.POST.get("custom_name")
            or ""
        ).strip()
        custom_unit = (
            request.POST.get("custom_material_unit")
            or request.POST.get("custom_unit")
            or "piece"
        ).strip() or "piece"
        waste_percent = request.POST.get("waste_percent", "0")
        discount_percent = request.POST.get("discount_percent", "0")

        if quantity <= 0:
            return JsonResponse({"success": False, "error": "Quantity must be greater than 0"}, status=400)

        from inventory.models_welding import WeldingQuoteLineItem

        # Custom material line — explicit flag avoids accidental overrides when editing catalog SKUs
        if material_id_raw == "custom" or request.POST.get("use_custom") == "1":
            if not custom_name:
                return JsonResponse(
                    {"success": False, "error": "Enter a material name or pick from catalog"},
                    status=400,
                )
            if len(custom_name) > 150:
                return JsonResponse({"success": False, "error": "Material name too long"}, status=400)
            unit_price_decimal = None
            if unit_price and str(unit_price).strip():
                unit_price_decimal = Decimal(str(unit_price).strip())
                if unit_price_decimal < 0:
                    return JsonResponse({"success": False, "error": "Unit price cannot be negative"}, status=400)
            adjusted_quantity, adjusted_unit_price, adjustment_notes = apply_line_adjustments(
                quantity,
                unit_price_decimal,
                waste_percent=waste_percent,
                discount_percent=discount_percent,
            )
            line_item = WeldingQuoteLineItem.objects.create(
                quote=quote,
                material=None,
                material_name=custom_name,
                material_unit=custom_unit[:20],
                quantity=adjusted_quantity,
                unit_price=adjusted_unit_price,
                notes=append_adjustment_notes(notes, adjustment_notes),
            )
            sync_quote_totals(quote)
            return JsonResponse(
                {
                    "success": True,
                    "line_item": {
                        "id": line_item.id,
                        "material_name": line_item.material_name,
                        "quantity": _decimal_display(line_item.quantity),
                        "unit": line_item.material_unit,
                        "unit_price": str(line_item.unit_price) if line_item.unit_price else "",
                        "line_total": str(line_item.line_total),
                        "notes": line_item.notes,
                    },
                }
            )

        material_id = material_id_raw
        material = get_object_or_404(WeldingMaterial, id=material_id, business=business)

        unit_price_decimal = None
        if unit_price and str(unit_price).strip():
            unit_price_decimal = Decimal(str(unit_price).strip())
            if unit_price_decimal < 0:
                return JsonResponse({"success": False, "error": "Unit price cannot be negative"}, status=400)
        adjusted_quantity, adjusted_unit_price, adjustment_notes = apply_line_adjustments(
            quantity,
            unit_price_decimal,
            waste_percent=waste_percent,
            discount_percent=discount_percent,
        )

        line_item = WeldingQuoteLineItem.objects.create(
            quote=quote,
            material=material,
            material_name=material.name,
            material_unit=material.unit,
            quantity=adjusted_quantity,
            unit_price=adjusted_unit_price,
            notes=append_adjustment_notes(notes, adjustment_notes),
        )
        sync_quote_totals(quote)

        return JsonResponse({
            "success": True,
            "line_item": {
                "id": line_item.id,
                "material_name": line_item.material_name,
                "quantity": _decimal_display(line_item.quantity),
                "unit": line_item.material_unit,
                "unit_price": str(line_item.unit_price) if line_item.unit_price else "",
                "line_total": str(line_item.line_total),
                "notes": line_item.notes,
            }
        })
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_update_line_item(request: HttpRequest, quote_id: int, item_id: int) -> JsonResponse:
    """Update a line item (AJAX endpoint)."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    
    if quote.status != WeldingQuoteStatus.DRAFT:
        return JsonResponse({"error": "Quote is not editable"}, status=400)
    
    try:
        from inventory.models_welding import WeldingQuoteLineItem
        line_item = get_object_or_404(WeldingQuoteLineItem, id=item_id, quote=quote)
        
        # Update fields
        if "quantity" in request.POST:
            line_item.quantity = Decimal(request.POST["quantity"])
        if "unit_price" in request.POST:
            price_str = request.POST["unit_price"]
            line_item.unit_price = Decimal(price_str) if price_str.strip() else None
        if "notes" in request.POST:
            line_item.notes = request.POST["notes"]
        
        line_item.save()
        sync_quote_totals(quote)
        
        return JsonResponse({
            "success": True,
            "line_item": {
                "id": line_item.id,
                "quantity": _decimal_display(line_item.quantity),
                "unit_price": str(line_item.unit_price) if line_item.unit_price else "",
                "line_total": str(line_item.line_total),
                "notes": line_item.notes,
            }
        })
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_delete_line_item(request: HttpRequest, quote_id: int, item_id: int) -> JsonResponse:
    """Delete a line item (AJAX endpoint)."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    
    if quote.status != WeldingQuoteStatus.DRAFT:
        return JsonResponse({"error": "Quote is not editable"}, status=400)
    
    try:
        from inventory.models_welding import WeldingQuoteLineItem
        line_item = get_object_or_404(WeldingQuoteLineItem, id=item_id, quote=quote)
        line_item.delete()
        sync_quote_totals(quote)
        
        return JsonResponse({"success": True})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_add_cost(request: HttpRequest, quote_id: int) -> JsonResponse:
    """Add a cost item to a quote (AJAX endpoint)."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    
    if quote.status != WeldingQuoteStatus.DRAFT:
        return JsonResponse({"error": "Quote is not editable"}, status=400)
    
    try:
        cost_type = request.POST.get("cost_type")
        description = request.POST.get("description", "")
        amount = Decimal(request.POST.get("amount", "0"))
        notes = request.POST.get("notes", "")
        if cost_type not in {"labour", "transport", "other", "profit"}:
            return JsonResponse({"success": False, "error": "Invalid cost type"}, status=400)
        
        # Validation: amount must be >= 0
        if amount < 0:
            return JsonResponse({"success": False, "error": "Amount cannot be negative"}, status=400)
        
        from inventory.models_welding import WeldingQuoteCost
        cost = WeldingQuoteCost.objects.create(
            quote=quote,
            cost_type=cost_type,
            description=description,
            amount=amount,
            notes=notes,
        )
        sync_quote_totals(quote)
        
        return JsonResponse({
            "success": True,
            "cost": {
                "id": cost.id,
                "cost_type": cost.cost_type,
                "cost_type_display": cost.get_cost_type_display(),
                "description": cost.description,
                "amount": str(cost.amount),
                "notes": cost.notes,
            }
        })
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_update_cost(request: HttpRequest, quote_id: int, cost_id: int) -> JsonResponse:
    """Update a cost item (AJAX endpoint)."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    
    if quote.status != WeldingQuoteStatus.DRAFT:
        return JsonResponse({"error": "Quote is not editable"}, status=400)
    
    try:
        from inventory.models_welding import WeldingQuoteCost
        cost = get_object_or_404(WeldingQuoteCost, id=cost_id, quote=quote)
        
        if "description" in request.POST:
            cost.description = request.POST["description"]
        if "amount" in request.POST:
            cost.amount = Decimal(request.POST["amount"])
        if "notes" in request.POST:
            cost.notes = request.POST["notes"]
        
        cost.save()
        sync_quote_totals(quote)
        
        return JsonResponse({
            "success": True,
            "cost": {
                "id": cost.id,
                "description": cost.description,
                "amount": str(cost.amount),
                "notes": cost.notes,
            }
        })
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_delete_cost(request: HttpRequest, quote_id: int, cost_id: int) -> JsonResponse:
    """Delete a cost item (AJAX endpoint)."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    
    if quote.status != WeldingQuoteStatus.DRAFT:
        return JsonResponse({"error": "Quote is not editable"}, status=400)
    
    try:
        from inventory.models_welding import WeldingQuoteCost
        cost = get_object_or_404(WeldingQuoteCost, id=cost_id, quote=quote)
        cost.delete()
        sync_quote_totals(quote)
        
        return JsonResponse({"success": True})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_GET
def quote_pdf(request: HttpRequest, quote_id: int) -> HttpResponse:
    """Generate and download PDF for a quote."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    sync_quote_totals(quote)
    
    # Generate PDF
    pdf_bytes = generate_quote_pdf(quote, business)
    
    if pdf_bytes is None:
        # PDF generation failed - return error response
        messages.error(request, "PDF generation failed. Please try again.")
        return redirect(f"/verticals/welding/quotes/{quote_id}/")
    
    # Return PDF response
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="quote_{quote.quote_number}.pdf"'
    return response


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def quote_accept(request: HttpRequest, quote_id: int) -> HttpResponse:
    """Accept a quote and create its job, exactly once (double taps and retries are safe)."""
    from django.db import transaction

    business = request.active_business
    get_object_or_404(WeldingQuote, id=quote_id, business=business)

    with transaction.atomic():
        quote = WeldingQuote.objects.select_for_update().get(id=quote_id, business=business)
        existing = quote.jobs.order_by("id").first()
        if quote.status == WeldingQuoteStatus.ACCEPTED or existing:
            if existing:
                messages.info(request, f"Already accepted. Job {existing.job_number} is in your jobs list.")
            return redirect(f"/verticals/welding/quotes/{quote_id}/")
        if quote.status in (WeldingQuoteStatus.REJECTED, WeldingQuoteStatus.EXPIRED):
            messages.error(request, "This quote was rejected or has expired. Create a new quote to quote again.")
            return redirect(f"/verticals/welding/quotes/{quote_id}/")

        sync_quote_totals(quote)
        if quote.total <= 0:
            messages.error(request, "Add materials, labour or a price before accepting this quote.")
            return redirect(f"/verticals/welding/quotes/{quote_id}/")

        quote.bom = quote_bom_snapshot(quote)
        quote.status = WeldingQuoteStatus.ACCEPTED
        quote.save(update_fields=["bom", "status", "updated_at"])

        # The job is created from the quote: nothing is typed twice.
        job = WeldingJob.objects.create(
            business=business,
            quote=quote,
            customer_name=quote.customer_name,
            customer_phone=quote.customer_phone,
            template=quote.template,
            product_description=quote.template.name if quote.template else "",
            estimated_bom=quote.bom,
            quoted_price=quote.total,
            status=WeldingJobStatus.PENDING,
            created_by=request.user,
        )

    messages.success(request, f"Quote accepted. Job {job.job_number} created.")
    return redirect(f"/verticals/welding/quotes/{quote_id}/")


# ==============================================================================
# JOBS
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def jobs_list(request: HttpRequest) -> HttpResponse:
    """List all jobs."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    status_filter = request.GET.get("status", "")
    
    jobs = WeldingJob.objects.filter(business=business).order_by("-created_at")
    
    open_statuses = [WeldingJobStatus.PENDING, WeldingJobStatus.IN_PROGRESS]
    if status_filter == "active":
        jobs = jobs.filter(status__in=open_statuses)
    elif status_filter == "overdue":
        jobs = jobs.filter(status__in=open_statuses, created_at__lt=timezone.now() - timedelta(days=14))
    elif status_filter in dict(WeldingJobStatus.choices):
        jobs = jobs.filter(status=status_filter)
    else:
        status_filter = ""
    
    total = jobs.count()
    # Payment status is separate from the work stage (owner brief): it comes from the
    # job's invoices only, never from the stage.
    live = ~Q(invoices__status=WeldingInvoiceStatus.CANCELLED)
    jobs = jobs.annotate(
        invoiced=Coalesce(Sum("invoices__total", filter=live), Decimal("0")),
        paid=Coalesce(Sum("invoices__amount_paid", filter=live), Decimal("0")),
    )
    page = list(jobs[:200])
    for j in page:
        if not j.invoiced:
            j.payment_state, j.payment_label = "none", "Not invoiced"
        elif j.paid >= j.invoiced:
            j.payment_state, j.payment_label = "paid", "Paid"
        elif j.paid > 0:
            j.payment_state, j.payment_label = "part", f"Part paid · {j.invoiced - j.paid:,.0f} due"
        else:
            j.payment_state, j.payment_label = "due", f"Unpaid · {j.invoiced:,.0f}"
    ctx.update({
        "active_tab": "jobs",
        "jobs": page,
        "jobs_total": total,
        "group_labels": {"active": "Open (waiting + in progress)", "overdue": "Open for more than 14 days"},
        "status_choices": WeldingJobStatus.choices,
        "filter_status": status_filter,
    })
    
    return render(request, "verticals/welding/jobs_list.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def job_detail(request: HttpRequest, job_id: int) -> HttpResponse:
    """Job page: stage, money (price, payments, owed), materials used, job costs and profit."""
    from inventory.models_welding import WeldingCost, WeldingPayment
    from inventory.services import welding_jobs

    ctx = base.base_context(request)
    business = ctx.get("business")

    job = get_object_or_404(WeldingJob, id=job_id, business=business)
    labels = dict(WeldingJobStatus.choices)
    ctx.update({
        "active_tab": "jobs",
        "job": job,
        "status_choices": WeldingJobStatus.choices,
        "next_steps": [(s, labels[s]) for s in welding_jobs.next_steps(job.status)],
        "stages": [(s, labels[s]) for s in ("pending", "in_progress", "ready", "delivered")],
        "money": welding_jobs.job_money(job),
        "materials": WeldingMaterial.objects.filter(business=business, is_active=True,
                                                    quantity_in_stock__gt=0).order_by("name"),
        "payment_methods": WeldingPayment.METHODS,
        "cost_categories": WeldingCost._meta.get_field("category").choices,
        "today": timezone.localdate().isoformat(),
    })

    return render(request, "verticals/welding/job_detail.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def job_update_status(request: HttpRequest, job_id: int) -> HttpResponse:
    """Move a job to another stage (only the moves job_detail offers)."""
    from django.core.exceptions import ValidationError
    from inventory.services import welding_jobs

    business = request.active_business
    job = get_object_or_404(WeldingJob, id=job_id, business=business)
    new_status = request.POST.get("status")
    if new_status in dict(WeldingJobStatus.choices):
        try:
            job = welding_jobs.set_status(job, new_status)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, f"Job is now {job.get_status_display().lower()}.")
    return redirect(f"/verticals/welding/jobs/{job_id}/")


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def job_money_action(request: HttpRequest, job_id: int) -> HttpResponse:
    """Record a payment, materials used or a job cost from the job page."""
    from django.core.exceptions import ValidationError
    from inventory.services import welding_jobs

    business = request.active_business
    job = get_object_or_404(WeldingJob, id=job_id, business=business)
    action = request.POST.get("action")
    try:
        if action == "payment":
            paid_raw = request.POST.get("paid_on") or ""
            try:
                paid_on = date.fromisoformat(paid_raw) if paid_raw else None
            except ValueError:
                raise ValidationError("Enter a valid date.")
            invoice = welding_jobs.invoice_for_job(job, request.user)
            payment = welding_jobs.record_payment(invoice, request.POST.get("amount"), paid_on=paid_on,
                                                  method=request.POST.get("method", "cash"),
                                                  note=request.POST.get("note", ""), user=request.user, job=job)
            messages.success(request, f"Payment of MWK {payment.amount:,.0f} recorded on invoice "
                                      f"{invoice.invoice_number}.")
        elif action == "material":
            move = welding_jobs.use_material(job, request.POST.get("material_id"), request.POST.get("quantity"),
                                             user=request.user)
            note = "" if move.unit_cost_mwk is not None else " Its cost is unknown, so job profit is incomplete."
            messages.success(request, f"{move.quantity.normalize():f} × {move.material.name} taken from stock "
                                      f"for this job.{note}")
        elif action == "cost":
            cost = welding_jobs.add_job_cost(job, category=request.POST.get("category", "other"),
                                             amount=request.POST.get("amount"),
                                             description=request.POST.get("description", ""), user=request.user)
            messages.success(request, f"Cost of MWK {cost.amount:,.0f} added to this job.")
        else:
            messages.error(request, "Unknown action.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages) + " Nothing was saved.")
    return redirect(f"/verticals/welding/jobs/{job_id}/#money")


# ==============================================================================
# INVOICES
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def invoices_list(request: HttpRequest) -> HttpResponse:
    """List all invoices."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    invoices = WeldingInvoice.objects.filter(business=business).order_by("-created_at")
    
    ctx.update({
        "active_tab": "invoices",
        "invoices": invoices[:50],
        "status_choices": WeldingInvoiceStatus.choices,
    })
    
    return render(request, "verticals/welding/invoices_list.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def invoice_from_quote(request: HttpRequest, quote_id: int) -> HttpResponse:
    """Generate invoice from a quote."""
    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    existing = WeldingInvoice.objects.filter(business=business, quote=quote).exclude(
        status=WeldingInvoiceStatus.CANCELLED).order_by("created_at").first()
    if existing:  # opening the link again must not create a second invoice for the same work
        return redirect(f"/verticals/welding/invoices/{existing.id}/")
    sync_quote_totals(quote)
    line_items = build_invoice_line_items_from_quote(quote)
    quote_specs = quote.specs or {}
    
    invoice = WeldingInvoice.objects.create(
        business=business,
        quote=quote,
        job=WeldingJob.objects.filter(business=business, quote=quote).first(),
        customer_name=quote.customer_name,
        customer_phone=quote.customer_phone,
        customer_email=quote.customer_email,
        customer_address=quote_specs.get("customer_address", ""),
        line_items=line_items,
        subtotal=quote.subtotal,
        total=quote.total,
        status=WeldingInvoiceStatus.DRAFT,
        issue_date=timezone.localdate(),
        terms=quote.terms,
        created_by=request.user,
    )
    
    messages.success(request, f"Invoice {invoice.invoice_number} generated.")
    return redirect(f"/verticals/welding/invoices/{invoice.id}/")


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def invoice_detail(request: HttpRequest, invoice_id: int) -> HttpResponse:
    """View invoice details (printable)."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    invoice = get_object_or_404(WeldingInvoice, id=invoice_id, business=business)

    if request.method == "POST":
        try:
            paid_on_raw = request.POST.get("paid_on")
            paid_on = date.fromisoformat(paid_on_raw) if paid_on_raw else None
            from inventory.services import welding_jobs

            welding_jobs.record_payment(invoice, request.POST.get("payment_amount"), paid_on=paid_on,
                                        method=request.POST.get("method", "cash"), user=request.user)
            messages.success(request, "Payment recorded.")
            return redirect(f"/verticals/welding/invoices/{invoice.id}/")
        except (ValueError, ValidationError) as e:
            msg = " ".join(e.messages) if isinstance(e, ValidationError) else "Enter a valid date."
            messages.error(request, f"Payment could not be recorded: {msg}")
    
    ctx.update({
        "active_tab": "invoices",
        "invoice": invoice,
        "printable": request.GET.get("print") == "1",
    })
    
    template = "verticals/welding/invoice_print.html" if ctx["printable"] else "verticals/welding/invoice_detail.html"
    return render(request, template, ctx)


# ==============================================================================
# REPORTS
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def reports(request: HttpRequest) -> HttpResponse:
    """Welding reports and exports."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    ctx.update({
        "active_tab": "reports",
    })
    
    return render(request, "verticals/welding/reports.html", ctx)


# ==============================================================================
# JOB COST SIMULATOR ("THE BRAIN")
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def job_simulator(request: HttpRequest) -> HttpResponse:
    """
    Job cost simulator - the "brain" for estimating materials and costs.
    Allows users to select a job template and get realistic material estimates.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    # Ensure materials and templates are seeded
    ensure_materials_seeded(business)
    ensure_templates_seeded()
    
    templates = WeldingTemplate.objects.filter(
        models.Q(business=None) | models.Q(business=business),
        is_active=True,
    ).order_by("name")
    
    materials_qs = WeldingMaterial.objects.filter(business=business, is_active=True)
    materials_catalog = {m.code: material_to_data(m) for m in materials_qs}
    
    simulation_result = None
    workshop_result = None
    selected_template = None
    simulator_mode = request.POST.get("simulator_mode", "template") if request.method == "POST" else "template"
    
    if request.method == "POST":
        if simulator_mode == "general":
            workshop_result = compute_workshop_estimate(request.POST)
        else:
            template_code = request.POST.get("template_code", "")
            wastage_pct = to_decimal(request.POST.get("wastage_pct"), Decimal("10"))
            labour_rate = to_decimal(request.POST.get("labour_rate"), Decimal("5000"))

            selected_template = templates.filter(code=template_code).first()

            if selected_template:
                # Get tuning if exists
                tuning = None
                tuning_obj = WeldingEstimatorTuning.objects.filter(
                    business=business,
                    template=selected_template,
                ).first()
                if tuning_obj:
                    tuning = tuning_to_data(tuning_obj)

                # Generate quote/estimate
                result = generate_quote_from_template(
                    template_code=template_code,
                    specs={},
                    materials_catalog=materials_catalog,
                    tuning=tuning,
                    labour_rate_per_hour=labour_rate,
                    overhead_pct=wastage_pct,
                    margin_pct=Decimal("0"),  # No margin for simulator - just costs
                )

                simulation_result = {
                    "template": selected_template,
                    "bom": result.bom,
                    "materials_cost": result.cost_breakdown["materials_cost"],
                    "labour_cost": result.cost_breakdown["labour_cost"],
                    "overhead_cost": result.cost_breakdown["overhead_cost"],
                    "total_cost": result.cost_breakdown["subtotal_before_margin"],
                    "recommended_price_25": result.cost_breakdown["subtotal_before_margin"] * Decimal("1.25"),
                    "recommended_price_30": result.cost_breakdown["subtotal_before_margin"] * Decimal("1.30"),
                }
    
    ctx.update({
        "active_tab": "simulator",
        "templates": templates,
        "selected_template": selected_template,
        "simulation_result": simulation_result,
        "workshop_result": workshop_result,
        "simulator_mode": simulator_mode,
        "material_categories": MATERIAL_CATEGORIES,
        "unit_choices": UNIT_CHOICES,
        "default_workshop_rows": DEFAULT_WORKSHOP_ROWS,
    })
    
    return render(request, "verticals/welding/job_simulator.html", ctx)


_BASKET_KEY = "welding_design_basket"
_BASKET_MAX = 30


def _basket(request) -> list[dict]:
    """The design studio's quote list, per business, kept in the session until it becomes a quote."""
    biz = getattr(request, "active_business", None)
    data = request.session.get(_BASKET_KEY) or {}
    return list(data.get(str(getattr(biz, "id", ""))) or [])


def _save_basket(request, items: list[dict]) -> None:
    biz = getattr(request, "active_business", None)
    data = dict(request.session.get(_BASKET_KEY) or {})
    data[str(getattr(biz, "id", ""))] = items[:_BASKET_MAX]
    request.session[_BASKET_KEY] = data
    request.session.modified = True


def _design_query(request):
    """GET with a preset expanded: ?preset=win_9 starts from that design's dimensions."""
    from inventory.services import welding_cad

    q = request.GET.copy()
    pre = welding_cad.preset_params(q.get("preset", ""))
    if pre and not q.get("design"):
        design, params = pre
        q["design"] = design
        for k, v in params.items():
            q.setdefault(k, v)
    return q


def _qty(raw) -> int:
    try:
        return min(max(int(str(raw or "1").strip()), 1), 500)
    except ValueError:
        return 1


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def welding_simulations(request: HttpRequest) -> HttpResponse:
    """Design studio: a catalogue of windows, furniture, gates and grilles; each one is built from
    its dimensions, with drawings, cut list, stock plan, consumables, labour and a price from this
    workshop's own material costs. Several designs can go into one quote."""
    from inventory.services import welding_cad

    ctx = base.base_context(request)
    business = ctx.get("business")
    q = _design_query(request)
    design = q.get("design") if q.get("design") in welding_cad.DESIGNS else "bed"
    qty = _qty(q.get("qty"))
    result = welding_cad.estimate(design, q, _cad_prices(business),
                                  labour_rate=q.get("labour_rate"), margin_pct=q.get("margin_pct") or 25, qty=qty)
    units = result["values"].get("units", "mm")
    scale = welding_cad.UNITS[units]
    fields = []
    for p in welding_cad.DESIGNS[design]["params"]:
        v = result["values"].get(p.key, p.default)
        f = {"p": p, "value": v, "lo": p.lo, "hi": p.hi, "step": 1, "unit": ""}
        if p.kind == "mm":
            f.update(value=f"{v / scale:g}", lo=f"{p.lo / scale:g}", hi=f"{p.hi / scale:g}",
                     step={"mm": "10", "cm": "1", "m": "0.01"}[units], unit=units)
        elif p.key == "finish":
            f["swatches"] = [(k, lab, col) for k, (lab, col) in welding_cad.FINISHES.items()]
        fields.append(f)
    preset = q.get("preset", "") if q.get("preset") in welding_cad.PRESETS else ""
    basket = _basket(request)
    ctx.update({
        "active_tab": "simulations",
        "designs": welding_cad.DESIGNS,
        "design": design,
        "fields": fields,
        "profiles": welding_cad.PROFILES,
        "r": result,
        "q": q,
        "qty": qty,
        "units": units,
        "unit_choices": list(welding_cad.UNITS),
        "preset": preset,
        "preset_label": welding_cad.PRESETS[preset][1] if preset else result.get("design_name"),
        "catalogue": welding_cad.catalogue(),
        "not_yet": welding_cad.NOT_YET,
        "basket": basket,
        "basket_count": sum(int(i.get("qty") or 1) for i in basket),
        "revising": _revising(request, business, q) if business else None,
        "saved": _saved_designs(business) if business else [],
    })
    if q.get("partial") == "1":
        return render(request, "verticals/welding/_cad_result.html", ctx)
    return render(request, "verticals/welding/simulations.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def welding_design_basket(request: HttpRequest) -> HttpResponse:
    """Add the design on screen to the quote list, or remove / clear items."""
    from inventory.services import welding_cad

    items = _basket(request)
    action = request.POST.get("action", "add")
    back = request.POST.get("query", "")
    if action == "add":
        design = request.POST.get("design")
        if design not in welding_cad.DESIGNS:
            messages.error(request, "Choose what you are making.")
        elif len(items) >= _BASKET_MAX:
            messages.error(request, f"A quote list holds {_BASKET_MAX} designs. Make the quote first.")
        else:
            b = welding_cad.build(design, request.POST)
            if "error" in b:
                messages.error(request, b["error"])
            else:
                vals = b["values"]
                params = {k: str(v) for k, v in vals.items() if k != "units"}  # stored in mm
                pre = welding_cad.PRESETS.get(request.POST.get("preset", ""))
                label = ((request.POST.get("label") or "").strip()[:80]
                         or (pre[1] if pre and pre[2] == design else b["design_name"]))
                dims = " × ".join(str(vals[k]) for k in ("width", "height", "length") if k in vals)
                qty = _qty(request.POST.get("qty"))
                items.append({"design": design, "params": params, "qty": qty, "label": label, "dims": dims})
                _save_basket(request, items)
                messages.success(request, f"Added {qty} × {label} to the quote list.")
    elif action == "remove":
        try:
            del items[int(request.POST.get("index", "-1"))]
        except (ValueError, IndexError):
            pass
        _save_basket(request, items)
    elif action == "clear":
        _save_basket(request, [])
    return redirect(f"{reverse('verticals:welding_simulations')}?{back}#dsBasket")


def _cad_prices(business) -> dict:
    """{code: (unit cost, confirmed, material id)}: purchase cost first, then a suggested price."""
    from inventory.services.welding_jobs import material_unit_cost

    if business is None:
        return {}
    ensure_materials_seeded(business)
    out = {}
    for m in WeldingMaterial.objects.filter(business=business, is_active=True).exclude(code=""):
        cost = material_unit_cost(m)
        if cost is not None:
            out[m.code] = (cost, True, m.id)
        elif m.price_mwk and m.price_mwk > 0:
            out[m.code] = (Decimal(m.price_mwk), False, m.id)
        else:
            out[m.code] = (None, False, m.id)
    return out


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def welding_design_to_quote(request: HttpRequest) -> HttpResponse:
    """Turn a design-studio estimate into a draft quote the welder can edit and send."""
    from inventory.services import welding_cad

    business = request.active_business
    from_list = request.POST.get("from_list") == "1"
    design = request.POST.get("design")
    if not from_list and design not in welding_cad.DESIGNS:
        messages.error(request, "Choose what you are making.")
        return redirect("verticals:welding_simulations")
    customer = _quote_customer_post_data(request.POST)
    revises = None
    if request.POST.get("revises"):
        try:
            revises = get_object_or_404(WeldingQuote, id=int(request.POST["revises"]), business=business)
        except (TypeError, ValueError):
            raise Http404
        for k in ("customer_name", "customer_contact_person", "customer_phone", "customer_email",
                  "customer_address", "customer_notes"):
            if not customer.get(k):
                customer[k] = getattr(revises, k, "") or ""
    if not customer["customer_name"]:
        messages.error(request, "Enter the customer's name to make the quote.")
        return redirect(f"{reverse('verticals:welding_simulations')}?{request.POST.get('query', '')}")
    rate, margin = request.POST.get("labour_rate"), request.POST.get("margin_pct") or 25
    if from_list:
        basket = _basket(request)
        if not basket:
            messages.error(request, "The quote list is empty.")
            return redirect("verticals:welding_simulations")
        r = welding_cad.estimate_many(basket, _cad_prices(business), labour_rate=rate, margin_pct=margin)
        if "error" in r:
            messages.error(request, r["error"])
            return redirect("verticals:welding_simulations")
        r["design_name"] = ", ".join(f"{i['qty']} × {i['label']}" for i in r["items"])
        specs = {"design": "multi", "design_name": r["design_name"],
                 "items": [{"design": i["design"], "label": i["label"], "qty": i["qty"], "dimensions": i["values"]}
                           for i in r["items"]]}
    else:
        qty = _qty(request.POST.get("qty"))
        r = welding_cad.estimate(design, request.POST, _cad_prices(business), labour_rate=rate, margin_pct=margin, qty=qty)
        if "error" in r:
            messages.error(request, r["error"])
            return redirect(f"{reverse('verticals:welding_simulations')}?{request.POST.get('query', '')}")
        specs = {"design": design, "design_name": (f"{qty} × " if qty > 1 else "") + r["design_name"],
                 "dimensions": r["values"], "qty": qty}
    with transaction.atomic():
        milestones = default_payment_milestones()
        version_kw = {}
        if revises is not None:
            root = revises.revision_of or revises
            root = WeldingQuote.objects.select_for_update().get(pk=root.pk)  # two revisions at once get different numbers
            top = max([root.version or 1] + list(root.revisions.values_list("version", flat=True)))
            version_kw = {"revision_of": root, "version": top + 1}
        quote = WeldingQuote.objects.create(
            **version_kw,
            business=business,
            customer_name=customer["customer_name"],
            customer_contact_person=customer["customer_contact_person"],
            customer_phone=customer["customer_phone"],
            customer_email=customer["customer_email"],
            customer_address=customer["customer_address"],
            customer_notes=customer["customer_notes"],
            specs=dict(specs, cut_list=r["cut_list"], counts=r["counts"], source="design_studio",
                       customer_address=customer["customer_address"]),
            cost_breakdown={"payment_milestones": milestones},
            branding_snapshot=branding_snapshot_for_business(business),
            status=WeldingQuoteStatus.DRAFT,
            created_by=request.user,
        )
        for i, ln in enumerate(r["lines"]):
            WeldingQuoteLineItem.objects.create(
                quote=quote, material_id=ln["material_id"], material_name=ln["name"][:150],
                material_unit=ln["unit"][:20], quantity=Decimal(str(ln["qty"])), unit_price=ln["unit_cost"],
                notes=(ln["why"] + ("" if ln["unit_cost"] is None or ln["confirmed"] else " · suggested price"))[:255],
                position=i)
        if r["labour_cost"] is not None:
            WeldingQuoteCost.objects.create(quote=quote, cost_type="labour", amount=r["labour_cost"],
                                            description=f"Labour {r['counts']['labour_hours']} h")
        if r["profit"] > 0:
            WeldingQuoteCost.objects.create(quote=quote, cost_type="profit", amount=r["profit"],
                                            description=f"Markup {r['margin_pct']}%")
        sync_quote_totals(quote)
    if from_list:
        _save_basket(request, [])
    missing = len(r["unknown_lines"]) + (1 if r["labour_cost"] is None else 0)
    if revises is not None:
        request.session.pop(_revise_key(business), None)
    messages.success(request, f"Quote {quote.quote_number}"
                     + (f" (version {quote.version} of {quote.revision_of.quote_number})" if quote.revision_of_id else "")
                     + f" created for {r['design_name']}."
                     + (f" {missing} item{'s' if missing != 1 else ''} still need a price." if missing else ""))
    return redirect(f"/verticals/welding/quotes/{quote.id}/")


def _revise_key(business) -> str:
    return f"weld_revise_{business.id}"


def _revising(request, business, q):
    """The quote being revised in the studio, if any (only this business's)."""
    if q.get("revise") == "0":  # stop revising
        request.session.pop(_revise_key(business), None)
        return None
    raw = q.get("revise") or request.session.get(_revise_key(business))
    try:
        quote = WeldingQuote.objects.filter(business=business, id=int(raw)).first() if raw else None
    except (TypeError, ValueError):
        quote = None
    if quote is not None:
        request.session[_revise_key(business)] = quote.id
        root = quote.revision_of or quote
        quote.root_number = root.quote_number
        quote.next_version = max([root.version or 1] + list(root.revisions.values_list("version", flat=True))) + 1
    return quote


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_GET
def welding_quote_revise(request: HttpRequest, quote_id: int) -> HttpResponse:
    """Open a studio quote in the studio again to make the next version. The original stays as it is."""
    from urllib.parse import urlencode

    from inventory.services import welding_cad

    business = request.active_business
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    specs = quote.specs or {}
    if specs.get("source") != "design_studio":
        messages.error(request, "Only quotes made in the Design Studio can be reopened there.")
        return redirect(f"/verticals/welding/quotes/{quote.id}/")
    request.session[_revise_key(business)] = quote.id
    url = reverse("verticals:welding_simulations")
    if specs.get("design") == "multi":
        items = []
        for it in specs.get("items", [])[:_BASKET_MAX]:
            if it.get("design") not in welding_cad.DESIGNS:
                continue
            vals = it.get("dimensions") or {}
            items.append({"design": it["design"], "params": {k: str(v) for k, v in vals.items() if k != "units"},
                          "qty": _qty(it.get("qty")), "label": it.get("label") or welding_cad.DESIGNS[it["design"]]["name"],
                          "dims": " × ".join(str(vals[k]) for k in ("width", "height", "length") if k in vals)})
        _save_basket(request, items)
        return redirect(f"{url}?revise={quote.id}#dsBasket")
    if specs.get("design") not in welding_cad.DESIGNS:
        messages.error(request, "This design is no longer in the studio.")
        return redirect(f"/verticals/welding/quotes/{quote.id}/")
    params = {k: v for k, v in (specs.get("dimensions") or {}).items() if k != "units"}
    params.update(design=specs["design"], qty=specs.get("qty") or 1, revise=quote.id)
    return redirect(f"{url}?{urlencode(params)}")


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def welding_design_saved(request: HttpRequest) -> HttpResponse:
    """My designs: save the design on screen, star it, or delete it."""
    from inventory.models_welding import WeldingSavedDesign
    from inventory.services import welding_cad

    business = request.active_business
    action = request.POST.get("action", "save")
    back = f"{reverse('verticals:welding_simulations')}?{request.POST.get('query', '')}#dsSaved"
    if action == "save":
        design = request.POST.get("design")
        if design not in welding_cad.DESIGNS:
            messages.error(request, "Choose what you are making.")
            return redirect(back)
        if WeldingSavedDesign.objects.filter(business=business).count() >= 300:
            messages.error(request, "You have 300 saved designs. Delete some first.")
            return redirect(back)
        b = welding_cad.build(design, request.POST)
        if "error" in b:
            messages.error(request, b["error"])
            return redirect(back)
        pre = welding_cad.PRESETS.get(request.POST.get("preset", ""))
        name = ((request.POST.get("save_name") or "").strip()[:80]
                or (pre[1] if pre and pre[2] == design else b["design_name"]))
        WeldingSavedDesign.objects.create(
            business=business, created_by=request.user, name=name, design=design,
            params={k: str(v) for k, v in b["values"].items() if k != "units"}, qty=_qty(request.POST.get("qty")))
        messages.success(request, f"Saved “{name}” to My designs.")
        return redirect(back)
    try:
        obj = get_object_or_404(WeldingSavedDesign, id=int(request.POST.get("id")), business=business)
    except (TypeError, ValueError):
        raise Http404
    if action == "star":
        obj.favourite = not obj.favourite
        obj.save(update_fields=["favourite", "updated_at"])
    elif action == "delete":
        obj.delete()
        messages.success(request, f"Deleted “{obj.name}”.")
    return redirect(back)


def _saved_designs(business):
    from urllib.parse import urlencode

    from inventory.models_welding import WeldingSavedDesign
    from inventory.services import welding_cad

    out = []
    for d in WeldingSavedDesign.objects.filter(business=business)[:60]:
        if d.design not in welding_cad.DESIGNS:
            continue
        vals = d.params or {}
        out.append({"obj": d, "query": urlencode(dict(vals, design=d.design, qty=d.qty)),
                    "dims": " × ".join(str(vals[k]) for k in ("width", "height", "length") if k in vals),
                    "family": welding_cad.DESIGNS[d.design]["name"]})
    return out


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_GET
def welding_design_compare(request: HttpRequest) -> HttpResponse:
    """Two to four saved designs side by side: picture, size, steel, work and price."""
    from inventory.models_welding import WeldingSavedDesign
    from inventory.services import welding_cad

    ctx = base.base_context(request)
    business = ctx.get("business")
    ids = []
    for raw in request.GET.getlist("id")[:4]:
        try:
            ids.append(int(raw))
        except ValueError:
            continue
    found = {d.id: d for d in WeldingSavedDesign.objects.filter(business=business, id__in=ids)}
    prices = _cad_prices(business)
    rate, margin = request.GET.get("labour_rate"), request.GET.get("margin_pct") or 25
    cols = []
    for i in ids:
        d = found.get(i)
        if d is None or d.design not in welding_cad.DESIGNS:
            continue
        r = welding_cad.estimate(d.design, d.params, prices, labour_rate=rate, margin_pct=margin, qty=d.qty)
        if "error" in r:
            continue
        cols.append({"d": d, "r": r, "steel": sum(p["count"] for p in r["plan"].values()),
                     "waste": max((p["waste_pct"] for p in r["plan"].values()), default=0)})
    if cols:
        best = min((c["r"]["price"] for c in cols if c["r"]["complete"]), default=None)
        for c in cols:
            c["cheapest"] = best is not None and c["r"]["complete"] and c["r"]["price"] == best and len(cols) > 1
    ctx.update({"active_tab": "simulations", "cols": cols, "rate": rate or "", "margin": margin})
    return render(request, "verticals/welding/design_compare.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_GET
def welding_cut_sheet(request: HttpRequest) -> HttpResponse:
    """A4 PDF cutting sheet for the design on screen (?design=...) or a studio quote (?quote=id)."""
    from inventory.services import welding_cad
    from inventory.services.welding_cut_sheet import cut_sheet_pdf

    business = request.active_business
    prices = _cad_prices(business)
    if request.GET.get("quote"):
        try:
            quote = get_object_or_404(WeldingQuote, id=int(request.GET["quote"]), business=business)
        except ValueError:
            raise Http404
        specs = quote.specs or {}
        if specs.get("source") != "design_studio":
            raise Http404
        ref = quote.quote_number + (f" v{quote.version}" if (quote.version or 1) > 1 else "")
        if specs.get("design") == "multi":
            items = [{"design": it["design"], "params": it.get("dimensions") or {}, "qty": it.get("qty") or 1,
                      "label": it.get("label")} for it in specs.get("items", []) if it.get("design") in welding_cad.DESIGNS]
            r = welding_cad.estimate_many(items, prices)
            if "error" in r:
                raise Http404
            pdf = cut_sheet_pdf(r, title=specs.get("design_name") or "Quote", business=business.name, ref=ref,
                                items=r["items"])
        else:
            if specs.get("design") not in welding_cad.DESIGNS:
                raise Http404
            dims = specs.get("dimensions") or {}
            qty = _qty(specs.get("qty"))
            r = welding_cad.estimate(specs["design"], dims, prices, qty=qty)
            if "error" in r:
                raise Http404
            built = welding_cad.build(specs["design"], dims)
            pdf = cut_sheet_pdf(r, title=specs.get("design_name") or r["design_name"], business=business.name,
                                ref=ref, built=built)
        name = f"cutting_sheet_{quote.quote_number}.pdf"
    else:
        q = _design_query(request)
        design = q.get("design")
        if design not in welding_cad.DESIGNS:
            raise Http404
        qty = _qty(q.get("qty"))
        r = welding_cad.estimate(design, q, prices, qty=qty)
        if "error" in r:
            messages.error(request, r["error"])
            return redirect(f"{reverse('verticals:welding_simulations')}?{request.GET.urlencode()}")
        pre = welding_cad.PRESETS.get(q.get("preset", ""))
        title = (f"{qty} × " if qty > 1 else "") + (pre[1] if pre and pre[2] == design else r["design_name"])
        pdf = cut_sheet_pdf(r, title=title, business=business.name, built=welding_cad.build(design, q))
        name = f"cutting_sheet_{design}.pdf"
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="{name}"'
    return resp


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def simulator_to_quote(request: HttpRequest) -> HttpResponse:
    """Convert a simulator result into a new quote."""
    business = request.active_business
    
    template_code = request.POST.get("template_code", "")
    customer_data = _quote_customer_post_data(request.POST)
    customer_name = customer_data["customer_name"] or "Customer"
    margin_pct = Decimal(request.POST.get("margin_pct", "25"))
    
    # Get template
    template = WeldingTemplate.objects.filter(
        models.Q(business=None) | models.Q(business=business),
        code=template_code,
        is_active=True,
    ).first()
    
    if not template:
        messages.error(request, "Template not found.")
        return redirect("/verticals/welding/simulator/")
    
    # Get materials
    materials_qs = WeldingMaterial.objects.filter(business=business, is_active=True)
    materials_catalog = {m.code: material_to_data(m) for m in materials_qs}
    
    # Get tuning if exists
    tuning = None
    tuning_obj = WeldingEstimatorTuning.objects.filter(
        business=business,
        template=template,
    ).first()
    if tuning_obj:
        tuning = tuning_to_data(tuning_obj)
    
    # Generate quote
    result = generate_quote_from_template(
        template_code=template_code,
        specs={},
        materials_catalog=materials_catalog,
        tuning=tuning,
        labour_rate_per_hour=Decimal("5000"),
        overhead_pct=Decimal("10"),
        margin_pct=margin_pct,
    )
    
    # Create quote
    quote = WeldingQuote.objects.create(
        business=business,
        customer_name=customer_name,
        customer_contact_person=customer_data["customer_contact_person"],
        customer_phone=customer_data["customer_phone"],
        customer_email=customer_data["customer_email"],
        customer_address=customer_data["customer_address"],
        customer_notes=customer_data["customer_notes"],
        template=template,
        specs=quote_specs_with_customer_details(request.POST),
        bom=bom_items_to_json(result.bom),
        cost_breakdown=cost_breakdown_to_json(result.cost_breakdown),
        branding_snapshot=branding_snapshot_for_business(business),
        materials_cost=result.cost_breakdown["materials_cost"],
        labour_cost=result.cost_breakdown["labour_cost"],
        overhead_cost=result.cost_breakdown["overhead_cost"],
        subtotal=result.cost_breakdown["subtotal_before_margin"],
        total=result.cost_breakdown["total"],
        min_price=result.cost_breakdown["min_price"],
        status=WeldingQuoteStatus.DRAFT,
        created_by=request.user,
    )
    
    messages.success(request, f"Quote {quote.quote_number} created from simulator.")
    return redirect(f"/verticals/welding/quotes/{quote.id}/")


# ==============================================================================
# SALES PAGE
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def sales(request: HttpRequest) -> HttpResponse:
    """
    Welding Sales page - shows all revenue from invoices.
    Uses invoices/payments as the definition of sales.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    if not business:
        return redirect("verticals:no_business")
    
    today = timezone.localdate()
    month_start = today.replace(day=1)
    
    # Get filter parameters
    filter_range = request.GET.get("range", "mtd")
    
    if filter_range == "today":
        start_date = today
        end_date = today
        range_label = "Today"
    elif filter_range == "7d":
        start_date = today - timedelta(days=7)
        end_date = today
        range_label = "Last 7 Days"
    elif filter_range == "30d":
        start_date = today - timedelta(days=30)
        end_date = today
        range_label = "Last 30 Days"
    else:  # mtd
        start_date = month_start
        end_date = today
        range_label = "This Month"
    
    # Get all paid/partial invoices in date range
    invoices = WeldingInvoice.objects.filter(
        business=business,
        issue_date__gte=start_date,
        issue_date__lte=end_date,
    ).order_by("-issue_date")
    
    # Calculate KPIs
    total_invoiced = invoices.aggregate(
        total=Coalesce(Sum("total"), Decimal("0"))
    )["total"]
    
    total_paid = invoices.aggregate(
        total=Coalesce(Sum("amount_paid"), Decimal("0"))
    )["total"]
    
    total_outstanding = total_invoiced - total_paid
    
    num_invoices = invoices.count()
    average_sale = total_invoiced / num_invoices if num_invoices > 0 else Decimal("0")
    
    # Get paid invoices for the sales list
    paid_invoices = invoices.filter(
        status__in=[WeldingInvoiceStatus.PAID, WeldingInvoiceStatus.PARTIAL]
    )
    
    # Build sales trend data - FIXED: Backend-safe date grouping for SQLite
    from django.db import connection
    from django.db.models import DateField
    from django.db.models import Func as DbFunc
    
    sales_lookup = {}
    try:
        # SQLite-safe date grouping
        if connection.vendor == "sqlite":
            # Use SQLite's built-in date() function
            date_expr = DbFunc(F("issue_date"), function="date", output_field=DateField())
        else:
            # Use Django's efficient TruncDate for PostgreSQL/MySQL
            date_expr = TruncDate("issue_date")
        
        sales_by_day = (
            invoices.annotate(date=date_expr)
            .values("date")
            .annotate(revenue=Sum("amount_paid"), count=Count("id"))
            .order_by("date")
        )
        
        sales_lookup = {s["date"]: {"revenue": float(s["revenue"] or 0), "count": s["count"]} for s in sales_by_day}
    except Exception as e:
        # Fallback: If DB aggregation fails, do Python grouping for the small window
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Sales page date aggregation failed: {e}. Falling back to Python grouping.")
        
        # Python fallback for small date range (safe for all DBs)
        from collections import defaultdict
        daily_sales = defaultdict(lambda: {"revenue": 0, "count": 0})
        for inv in invoices:
            day = inv.issue_date
            daily_sales[day]["revenue"] += float(inv.amount_paid or 0)
            daily_sales[day]["count"] += 1
        sales_lookup = dict(daily_sales)
    
    # Build chart data
    sales_trend = []
    for i in range(14):
        d = today - timedelta(days=13 - i)
        date_str = d.strftime("%b %d")
        day_data = sales_lookup.get(d, {"revenue": 0, "count": 0})
        sales_trend.append({
            "date": date_str,
            "revenue": day_data["revenue"],
            "count": day_data["count"],
        })
    
    ctx.update({
        "active_tab": "sales",
        "page_title": "Sales",
        
        # Filter state
        "filter_range": filter_range,
        "range_label": range_label,
        
        # KPIs
        "total_invoiced": total_invoiced,
        "total_paid": total_paid,
        "total_outstanding": total_outstanding,
        "num_invoices": num_invoices,
        "average_sale": average_sale,
        
        # Sales list
        "invoices": invoices[:50],
        "paid_invoices": paid_invoices[:50],
        
        # Chart data
        "sales_trend_json": json.dumps(sales_trend),
    })
    
    return render(request, "verticals/welding/sales.html", ctx)


# Required import for Q objects
from django.db import models


# ==============================================================================
# REVENUE TRACKING
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def revenue_list(request: HttpRequest) -> HttpResponse:
    """Revenue tracking page for Welding vertical."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    if not business:
        return redirect("verticals:no_business")
    
    from inventory.models_welding import WeldingRevenue
    
    today = timezone.localdate()
    
    # Parse date range from request
    from inventory.verticals.base import parse_date_range_from_request
    date_range = parse_date_range_from_request(request)
    active_range = _normalize_range_key(date_range["active_range"])
    start_date = date_range["start_date"]
    end_date = date_range["end_date"]
    
    # Support custom start/end dates
    start_param = request.GET.get("start", "")
    end_param = request.GET.get("end", "")
    
    if start_param and end_param:
        try:
            from datetime import date as date_class
            start_date = date_class.fromisoformat(start_param)
            end_date = date_class.fromisoformat(end_param) + timedelta(days=1)  # Make end_date exclusive
            active_range = "custom"
            range_label = f"{start_date.strftime('%b %d')} - {(end_date - timedelta(days=1)).strftime('%b %d, %Y')}"
        except (ValueError, TypeError):
            # Invalid dates, fall back to active_range
            pass
    
    # Generate range label
    if active_range == "custom":
        pass  # Already set above
    elif active_range == "7d":
        range_label = "Last 7 Days"
    elif active_range == "30d":
        range_label = "Last 30 Days"
    else:  # mtd
        range_label = "Month to Date"
    
    # Get revenues in range
    revenues = WeldingRevenue.objects.filter(
        business=business,
        received_on__gte=start_date,
        received_on__lt=end_date,
    ).order_by("-received_on")
    
    # Calculate total
    total_revenue = revenues.aggregate(
        total=Coalesce(Sum("amount"), Decimal("0"))
    )["total"]
    
    ctx.update({
        "active_tab": "revenue",
        "page_title": "Revenue",
        "active_range": active_range,
        "range_label": range_label,
        "start_date_param": start_param,
        "end_date_param": end_param,
        "revenues": revenues,
        "total_revenue": total_revenue,
        "revenue_count": revenues.count(),
    })
    
    return render(request, "verticals/welding/revenue.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def revenue_add(request: HttpRequest) -> HttpResponse:
    """Add a revenue entry."""
    business = request.active_business
    
    from inventory.models_welding import WeldingRevenue
    
    if request.method == "POST":
        try:
            amount = Decimal(request.POST.get("amount", "0"))
            if amount <= 0:
                messages.error(request, "Amount must be greater than 0.")
                return redirect("/verticals/welding/revenue/")
            
            category = request.POST.get("category", "other")
            description = request.POST.get("description", "").strip()
            notes = request.POST.get("notes", "")
            received_on = request.POST.get("received_on") or timezone.localdate()
            
            if not description:
                messages.error(request, "Description is required.")
                return redirect("/verticals/welding/revenue/")
            
            revenue = WeldingRevenue.objects.create(
                business=business,
                amount=amount,
                category=category,
                description=description,
                notes=notes,
                received_on=received_on,
                created_by=request.user,
            )
            
            messages.success(request, f"Revenue entry added: MWK {amount:,.0f}")
            return redirect("/verticals/welding/revenue/")
        except Exception as e:
            messages.error(request, f"Error adding revenue: {e}")
            return redirect("/verticals/welding/revenue/")
    
    # GET - render form
    ctx = base.base_context(request)
    ctx.update({
        "active_tab": "revenue",
    })
    return render(request, "verticals/welding/revenue_add.html", ctx)


# ==============================================================================
# COSTS TRACKING
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def costs_list(request: HttpRequest) -> HttpResponse:
    """Costs tracking page for Welding vertical."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    
    if not business:
        return redirect("verticals:no_business")
    
    from inventory.models_welding import WeldingCost
    
    today = timezone.localdate()
    
    # Parse date range from request
    from inventory.verticals.base import parse_date_range_from_request
    date_range = parse_date_range_from_request(request)
    active_range = _normalize_range_key(date_range["active_range"])
    start_date = date_range["start_date"]
    end_date = date_range["end_date"]
    
    # Support custom start/end dates
    start_param = request.GET.get("start", "")
    end_param = request.GET.get("end", "")
    
    if start_param and end_param:
        try:
            from datetime import date as date_class
            start_date = date_class.fromisoformat(start_param)
            end_date = date_class.fromisoformat(end_param) + timedelta(days=1)  # Make end_date exclusive
            active_range = "custom"
            range_label = f"{start_date.strftime('%b %d')} - {(end_date - timedelta(days=1)).strftime('%b %d, %Y')}"
        except (ValueError, TypeError):
            # Invalid dates, fall back to active_range
            pass
    
    # Generate range label
    if active_range == "custom":
        pass  # Already set above
    elif active_range == "7d":
        range_label = "Last 7 Days"
    elif active_range == "30d":
        range_label = "Last 30 Days"
    else:  # mtd
        range_label = "Month to Date"
    
    # Get costs in range
    costs = WeldingCost.objects.filter(
        business=business,
        incurred_on__gte=start_date,
        incurred_on__lt=end_date,
    ).order_by("-incurred_on")
    
    # Calculate total
    total_costs = costs.aggregate(
        total=Coalesce(Sum("amount"), Decimal("0"))
    )["total"]
    
    ctx.update({
        "active_tab": "costs",
        "page_title": "Costs",
        "active_range": active_range,
        "range_label": range_label,
        "start_date_param": start_param,
        "end_date_param": end_param,
        "costs": costs,
        "total_costs": total_costs,
        "costs_count": costs.count(),
    })
    
    return render(request, "verticals/welding/costs.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def costs_add(request: HttpRequest) -> HttpResponse:
    """Add a cost entry."""
    business = request.active_business
    
    from inventory.models_welding import WeldingCost
    
    if request.method == "POST":
        try:
            amount = Decimal(request.POST.get("amount", "0"))
            if amount <= 0:
                messages.error(request, "Amount must be greater than 0.")
                return redirect("/verticals/welding/costs/")
            
            category = request.POST.get("category", "other")
            description = request.POST.get("description", "").strip()
            notes = request.POST.get("notes", "")
            incurred_on = request.POST.get("incurred_on") or timezone.localdate()
            
            if not description:
                messages.error(request, "Description is required.")
                return redirect("/verticals/welding/costs/")
            
            cost = WeldingCost.objects.create(
                business=business,
                amount=amount,
                category=category,
                description=description,
                notes=notes,
                incurred_on=incurred_on,
                created_by=request.user,
            )
            
            messages.success(request, f"Cost entry added: MWK {amount:,.0f}")
            return redirect("/verticals/welding/costs/")
        except Exception as e:
            messages.error(request, f"Error adding cost: {e}")
            return redirect("/verticals/welding/costs/")
    
    # GET - render form
    ctx = base.base_context(request)
    ctx.update({
        "active_tab": "costs",
    })
    return render(request, "verticals/welding/costs_add.html", ctx)


# ---------------------------------------------------------------------------
# Phase 2: Workshop Intelligence Dashboard
# ---------------------------------------------------------------------------

@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def workshop_intelligence(request):
    """Enhanced workshop analytics with production intelligence."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    if not business:
        return redirect("verticals:no_business")

    try:
        from inventory.services.welding_intelligence import (
            get_workshop_intelligence, get_production_insights,
        )
        workshop_data = get_workshop_intelligence(business)
        production_insights = get_production_insights(business)
    except Exception:
        workshop_data = {}
        production_insights = []

    ctx.update({
        "active_tab": "intelligence",
        "workshop": workshop_data,
        "insights": production_insights,
    })
    return render(request, "verticals/welding/workshop_intelligence.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def client_management(request):
    """Client analytics and management for welding workshop."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    if not business:
        return redirect("verticals:no_business")

    try:
        from inventory.services.welding_intelligence import get_client_analytics
        client_data = get_client_analytics(business)
    except Exception:
        client_data = {}

    ctx.update({
        "active_tab": "clients",
        "clients": client_data,
    })
    return render(request, "verticals/welding/client_management.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def branding_settings(request: HttpRequest) -> HttpResponse:
    """Manage per-business quotation branding for welding documents."""
    ctx = base.base_context(request)
    business = ctx.get("business")
    if not _welding_manager_required(request, business):
        messages.error(request, "Only owners and managers can update quotation branding.")
        return redirect("/verticals/welding/dashboard/")

    settings = get_or_create_branding_settings(business)
    if request.method == "POST":
        settings.company_name = (request.POST.get("company_name") or "").strip()
        settings.business_phone = (request.POST.get("business_phone") or "").strip()
        settings.business_email = (request.POST.get("business_email") or "").strip()
        settings.business_address = (request.POST.get("business_address") or "").strip()
        settings.city = (request.POST.get("city") or "").strip()
        settings.payment_instructions = (request.POST.get("payment_instructions") or "").strip()
        settings.default_terms = (request.POST.get("default_terms") or "").strip()
        settings.authorized_signature_name = (request.POST.get("authorized_signature_name") or "").strip()
        if request.FILES.get("company_logo"):
            settings.company_logo = request.FILES["company_logo"]
        if request.FILES.get("signature_image"):
            settings.signature_image = request.FILES["signature_image"]
        settings.save()
        messages.success(request, "Welding quotation branding saved.")
        return redirect("/verticals/welding/branding/")

    ctx.update({
        "active_tab": "branding",
        "settings": settings,
        "branding_profile": branding_profile_for_business(business),
    })
    return render(request, "verticals/welding/branding_settings.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_GET
def quote_print(request: HttpRequest, quote_id: int) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    quote = get_object_or_404(WeldingQuote, id=quote_id, business=business)
    totals = quote_totals(quote)
    ctx.update({
        "quote": quote,
        "line_items": quote.line_items.all(),
        "costs": quote.costs.all(),
        "totals": totals,
        "branding_profile": branding_profile_for_quote(quote, business),
    })
    return render(request, "verticals/welding/quote_print.html", ctx)


def _parse_visit_at(raw: str):
    if not raw:
        return timezone.now()
    try:
        parsed = timezone.datetime.fromisoformat(raw)
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed)
        return parsed
    except Exception:
        return timezone.now()


def _notebook_post_data(request) -> dict[str, object]:
    budget_raw = (request.POST.get("estimated_budget") or "").strip()
    budget = to_decimal(budget_raw) if budget_raw else None
    follow_up_raw = (request.POST.get("follow_up_date") or "").strip()
    follow_up = None
    if follow_up_raw:
        try:
            follow_up = date.fromisoformat(follow_up_raw)
        except ValueError:
            follow_up = None
    return {
        "site_customer_name": (request.POST.get("site_customer_name") or "").strip(),
        "customer_phone": (request.POST.get("customer_phone") or "").strip(),
        "customer_address": (request.POST.get("customer_address") or "").strip(),
        "visit_at": _parse_visit_at((request.POST.get("visit_at") or "").strip()),
        "job_type": request.POST.get("job_type") or WeldingNotebookJobType.CUSTOM,
        "measurements": (request.POST.get("measurements") or "").strip(),
        "materials_needed": (request.POST.get("materials_needed") or "").strip(),
        "estimated_budget": budget,
        "follow_up_date": follow_up,
        "status": request.POST.get("status") or WeldingNotebookStatus.DRAFT,
        "notes": (request.POST.get("notes") or "").strip(),
    }


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def notebook_list(request: HttpRequest) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    entries = WeldingNotebookEntry.objects.filter(business=business)
    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()
    if q:
        entries = entries.filter(
            models.Q(site_customer_name__icontains=q)
            | models.Q(customer_phone__icontains=q)
            | models.Q(customer_address__icontains=q)
            | models.Q(measurements__icontains=q)
            | models.Q(materials_needed__icontains=q)
        )
    if status in dict(WeldingNotebookStatus.choices):
        entries = entries.filter(status=status)
    page_obj = Paginator(entries, 20).get_page(request.GET.get("page", 1))
    ctx.update({
        "active_tab": "notebook",
        "page_obj": page_obj,
        "entries": page_obj.object_list,
        "q": q,
        "status": status,
        "status_choices": WeldingNotebookStatus.choices,
    })
    return render(request, "verticals/welding/notebook_list.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def notebook_create(request: HttpRequest) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    if request.method == "POST":
        data = _notebook_post_data(request)
        if not data["site_customer_name"]:
            messages.error(request, "Site or customer name is required.")
        else:
            entry = WeldingNotebookEntry.objects.create(
                business=business,
                location=getattr(request, "location", None),
                created_by=request.user,
                **data,
            )
            if request.FILES.get("image"):
                entry.image = request.FILES["image"]
                entry.save(update_fields=["image", "updated_at"])
            messages.success(request, "Notebook entry saved.")
            return redirect(f"/verticals/welding/notebook/{entry.id}/")
    ctx.update({
        "active_tab": "notebook",
        "entry": None,
        "job_type_choices": WeldingNotebookJobType.choices,
        "status_choices": WeldingNotebookStatus.choices,
    })
    return render(request, "verticals/welding/notebook_form.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
def notebook_detail(request: HttpRequest, entry_id: int) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    entry = get_object_or_404(WeldingNotebookEntry, id=entry_id, business=business)
    ctx.update({"active_tab": "notebook", "entry": entry})
    return render(request, "verticals/welding/notebook_detail.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def notebook_edit(request: HttpRequest, entry_id: int) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    entry = get_object_or_404(WeldingNotebookEntry, id=entry_id, business=business)
    if request.method == "POST":
        data = _notebook_post_data(request)
        if not data["site_customer_name"]:
            messages.error(request, "Site or customer name is required.")
        else:
            for field, value in data.items():
                setattr(entry, field, value)
            if request.FILES.get("image"):
                entry.image = request.FILES["image"]
            entry.save()
            messages.success(request, "Notebook entry updated.")
            return redirect(f"/verticals/welding/notebook/{entry.id}/")
    ctx.update({
        "active_tab": "notebook",
        "entry": entry,
        "job_type_choices": WeldingNotebookJobType.choices,
        "status_choices": WeldingNotebookStatus.choices,
    })
    return render(request, "verticals/welding/notebook_form.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_POST
def notebook_delete(request: HttpRequest, entry_id: int) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    entry = get_object_or_404(WeldingNotebookEntry, id=entry_id, business=business)
    entry.delete()
    messages.success(request, "Notebook entry deleted.")
    return redirect("/verticals/welding/notebook/")


@login_required
@require_business
@require_business_kind(BusinessKind.WELDING)
@require_http_methods(["GET", "POST"])
def marketplace_publish(request: HttpRequest) -> HttpResponse:
    ctx = base.base_context(request)
    business = ctx.get("business")
    if not _welding_manager_required(request, business):
        messages.error(request, "Only owners and managers can publish marketplace listings.")
        return redirect("/verticals/welding/dashboard/")

    source_type = (request.GET.get("source") or request.POST.get("source_type") or "").strip()
    source_id = request.GET.get("id") or request.POST.get("source_id")
    source = None
    if source_type == "quote" and source_id:
        source = get_object_or_404(WeldingQuote, id=source_id, business=business)
    elif source_type == "job" and source_id:
        source = get_object_or_404(WeldingJob, id=source_id, business=business)
    elif source_type == "notebook" and source_id:
        source = get_object_or_404(WeldingNotebookEntry, id=source_id, business=business)
    else:
        source_type = ""

    defaults = build_welding_listing_defaults(business, source, source_type)
    if request.method == "POST":
        media_file = request.FILES.get("media_file")
        if not media_file and source_type == "notebook" and getattr(source, "image", None):
            media_file = source.image
        listing = create_welding_marketplace_listing(
            business=business,
            user=request.user,
            title=request.POST.get("title") or defaults["title"],
            description=request.POST.get("description") or defaults["description"],
            price=request.POST.get("price") or defaults["price"],
            category=request.POST.get("category") or defaults["category"],
            location_text=request.POST.get("location_text") or defaults["location_text"],
            contact_phone=request.POST.get("contact_phone") or defaults["contact_phone"],
            contact_email=request.POST.get("contact_email") or defaults["contact_email"],
            status=request.POST.get("status") or "draft",
            media_file=media_file,
            images=request.FILES.getlist("images"),
            source_type=source_type,
            source_id=getattr(source, "pk", None),
        )
        messages.success(request, f"Marketplace listing saved as '{listing.title}'.")
        return redirect("/inventory/marketplace/manage/")

    ctx.update({
        "active_tab": "marketplace",
        "form_data": defaults,
        "source": source,
        "source_type": source_type,
        "category_choices": WELDING_MARKETPLACE_CATEGORIES,
        "show_search": False,
    })
    return render(request, "verticals/welding/marketplace_publish.html", ctx)
