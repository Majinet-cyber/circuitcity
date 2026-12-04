"""
PHASE 6: Liquor Agent Assignment Views
Manager and agent views for stock assignment system.
"""
from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError, PermissionDenied
from django.db.models import Sum, Q
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from tenants.utils import require_business
from tenants.utils_roles import is_manager as check_is_manager
from inventory.authz import require_business_kind
from inventory.business_kinds import BusinessKind
from inventory.helpers import get_active_business
from inventory.models import MerchProduct
from inventory.models_liquor_assignment import (
    LiquorStockAssignment,
    LiquorDailyReconciliation,
    LiquorAgentTarget,
)
from inventory.services_liquor_assignment import (
    assign_stock_to_agent,
    record_bottle_sale,
    return_bottles_to_stock,
    generate_daily_reconciliation,
    finalize_reconciliation,
    get_agent_performance,
    get_top_performing_agents,
)
from . import base


# ==============================================================================
# MANAGER: STOCK ASSIGNMENT
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def assignment_list(request):
    """
    Manager view: List all active and recent assignments.
    Filter by agent, status, date range.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")

    # CRITICAL FIX: Guard against None business
    if not business:
        messages.error(request, "No active business found. Please select a business.")
        return redirect("/")

    # Permission check - use helper function
    if not check_is_manager(request.user, business):
        messages.error(request, "Only managers can view assignments")
        return redirect("verticals:liquor_dashboard")

    # Get filter parameters
    agent_id = request.GET.get("agent")
    status = request.GET.get("status", "").upper()

    # Base query
    assignments = (
        LiquorStockAssignment.objects.filter(business=business)
        .select_related("agent", "product", "assigned_by")
        .order_by("-assigned_at")
    )

    # Apply filters
    if agent_id:
        assignments = assignments.filter(agent_id=agent_id)
    if status and status in ["ACTIVE", "SOLD_OUT", "RETURNED", "RECONCILED"]:
        assignments = assignments.filter(status=status)

    # Get all agents for filter dropdown
    from django.contrib.auth import get_user_model

    User = get_user_model()
    agents = User.objects.filter(liquor_stock_assigned__business=business).distinct().order_by("username")

    # Summary stats
    active_assignments = assignments.filter(status="ACTIVE")
    total_bottles_active = active_assignments.aggregate(total=Sum("bottles_assigned"))["total"] or 0
    total_bottles_sold = active_assignments.aggregate(total=Sum("bottles_sold"))["total"] or 0

    ctx.update(
        {
            "page_title": "Stock Assignments",
            "assignments": assignments[:100],  # Limit for performance
            "agents": agents,
            "selected_agent": agent_id,
            "selected_status": status,
            "total_bottles_active": total_bottles_active,
            "total_bottles_sold": total_bottles_sold,
            "status_choices": LiquorStockAssignment.STATUS_CHOICES,
        }
    )

    return render(request, "verticals/liquor/assignment_list.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def assignment_create(request):
    """
    Manager view: Create new stock assignment to an agent.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")

    # CRITICAL FIX: Guard against None business
    if not business:
        messages.error(request, "No active business found. Please select a business.")
        return redirect("/")

    # Permission check - use helper function
    if not check_is_manager(request.user, business):
        messages.error(request, "Only managers can assign stock")
        return redirect("verticals:liquor_dashboard")

    if request.method == "POST":
        try:
            agent_id = int(request.POST.get("agent_id"))
            product_id = int(request.POST.get("product_id"))
            bottles_count = int(request.POST.get("bottles_count"))
            notes = request.POST.get("notes", "").strip()

            # Get agent
            from django.contrib.auth import get_user_model

            User = get_user_model()
            agent = User.objects.get(pk=agent_id)

            # Create assignment
            assignment = assign_stock_to_agent(
                business=business,
                agent=agent,
                product_id=product_id,
                bottles_count=bottles_count,
                assigned_by=request.user,
                notes=notes,
            )

            messages.success(
                request, f"✅ Assigned {bottles_count} bottles of {assignment.product.name} to {agent.username}"
            )
            return redirect("liquor:assignment_list")

        except (ValueError, KeyError) as e:
            messages.error(request, f"Invalid input: {e}")
        except ValidationError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f"Error creating assignment: {e}")

    # Get available products (liquor with stock)
    products = MerchProduct.objects.filter(
        business=business, kind=BusinessKind.LIQUOR, is_active=True, quantity_in_stock__gt=0
    ).order_by("name")

    # Get agents
    from django.contrib.auth import get_user_model

    User = get_user_model()
    agent_group_name = f"biz:{business.pk}:AGENT"
    agents = User.objects.filter(groups__name=agent_group_name).distinct().order_by("username")

    ctx.update(
        {
            "page_title": "Assign Stock",
            "products": products,
            "agents": agents,
        }
    )

    return render(request, "verticals/liquor/assignment_create.html", ctx)


# ==============================================================================
# AGENT: MY STOCK
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def my_stock(request):
    """
    Agent view: View my assigned stock and performance.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")

    # Get active assignments
    my_assignments = (
        LiquorStockAssignment.objects.filter(business=business, agent=request.user, status="ACTIVE")
        .select_related("product", "assigned_by")
        .order_by("-assigned_at")
    )
    my_assignments = list(my_assignments)

    # Get recent sold-out assignments (last 7 days)
    recent_soldout = (
        LiquorStockAssignment.objects.filter(
            business=business,
            agent=request.user,
            status="SOLD_OUT",
            assigned_at__gte=timezone.now() - timezone.timedelta(days=7),
        )
        .select_related("product")
        .order_by("-assigned_at")[:10]
    )

    # Get performance metrics
    performance = get_agent_performance(business=business, agent=request.user, days=30)

    # Today's performance
    today = timezone.localdate()
    today_recon = LiquorDailyReconciliation.objects.filter(business=business, agent=request.user, date=today).first()

    # Calculate totals from active assignments
    total_bottles = sum(a.bottles_remaining for a in my_assignments)
    total_value = sum(a.bottles_remaining * a.unit_sell_price for a in my_assignments)

    # What I sold today (my own sales, voided ones excluded by the default manager)
    from inventory.models_verticals import LiquorSale

    start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()))
    my_sales = list(LiquorSale.objects.filter(business=business, sold_by=request.user, sold_at__gte=start)
                    .select_related("product").order_by("-sold_at")[:200])
    sold_today_total = sum((x.total_price or 0) for x in my_sales)
    credit_today = sum((x.total_price or 0) for x in my_sales if x.is_credit)
    drinks_today = sum((x.quantity or 0) for x in my_sales)
    best_today = {}
    for x in my_sales:
        b = best_today.setdefault(x.product_id, {"name": x.product.name, "qty": 0, "total": 0})
        b["qty"] += x.quantity or 0
        b["total"] += x.total_price or 0
    best_today = sorted(best_today.values(), key=lambda b: -b["total"])[:5]
    for a in my_assignments:
        a.sold_pct = int(round(100 * a.bottles_sold / a.bottles_assigned)) if a.bottles_assigned else 0
        a.low = 0 < a.bottles_remaining <= max(2, a.bottles_assigned // 5)

    ctx.update(
        {
            "sold_today_total": sold_today_total,
            "cash_today": sold_today_total - credit_today,
            "credit_today": credit_today,
            "drinks_today": drinks_today,
            "sales_today_count": len({(x.cart_ref or x.pk) for x in my_sales}),
            "best_today": best_today,
            "recent_mine": my_sales[:6],
            "page_title": "My Assigned Stock",
            "my_assignments": my_assignments,
            "recent_soldout": recent_soldout,
            "total_bottles_in_hand": total_bottles,
            "total_inventory_value": total_value,
            "performance": performance,
            "today_recon": today_recon,
        }
    )

    return render(request, "verticals/liquor/my_stock.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
@require_POST
def return_stock(request, assignment_id):
    """
    Agent action: Return unsold bottles from an assignment.
    """
    business = get_active_business(request)

    try:
        bottles_count = int(request.POST.get("bottles_count", 0))

        # Get assignment
        assignment = get_object_or_404(LiquorStockAssignment, id=assignment_id, business=business, agent=request.user)

        # Return bottles
        result = return_bottles_to_stock(assignment=assignment, bottles_count=bottles_count, returned_by=request.user)

        messages.success(request, f"✅ Returned {bottles_count} bottles of {result['product'].name} to stock")

    except ValidationError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, f"Error returning stock: {e}")

    return redirect("liquor:my_stock")


# ==============================================================================
# MANAGER: RECONCILIATION
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def reconciliation_dashboard(request):
    """
    Manager view: Daily reconciliation dashboard.
    Shows all agents' performance for a specific date.
    
    CRITICAL FIX: Returns 200 with empty data even if no assignments exist.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")

    # CRITICAL FIX: Guard against None business
    if not business:
        messages.error(request, "No active business found. Please select a business.")
        return redirect("/")

    # Permission check - use helper function
    if not check_is_manager(request.user, business):
        messages.error(request, "Only managers can view reconciliation")
        return redirect("verticals:liquor_dashboard")

    # Get date (default today)
    date_str = request.GET.get("date")
    if date_str:
        try:
            date = timezone.datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            date = timezone.localdate()
    else:
        date = timezone.localdate()

    # Get agents with assignments on this date
    from django.contrib.auth import get_user_model
    from decimal import Decimal

    User = get_user_model()

    # CRITICAL FIX: Safely handle empty querysets
    try:
        agent_ids = (
            LiquorStockAssignment.objects.filter(business=business, assigned_at__date=date)
            .values_list("agent_id", flat=True)
            .distinct()
        )
        
        agents = User.objects.filter(pk__in=agent_ids)
    except Exception as e:
        # Log error but don't crash
        import logging
        logging.getLogger(__name__).error(f"Error fetching agents for reconciliation: {e}", exc_info=True)
        agents = []

    # Generate reconciliation for each agent
    reconciliations = []
    for agent in agents:
        try:
            recon = generate_daily_reconciliation(business=business, agent=agent, date=date)
            reconciliations.append(
                {
                    "agent": agent,
                    "recon": recon,
                    "assignments": LiquorStockAssignment.objects.filter(
                        business=business, agent=agent, assigned_at__date=date
                    ).select_related("product"),
                }
            )
        except Exception as e:
            # Log error but continue with other agents
            import logging
            logging.getLogger(__name__).error(f"Error generating reconciliation for agent {agent.username}: {e}", exc_info=True)
            continue

    # CRITICAL FIX: Summary stats with safe defaults (handle empty reconciliations)
    total_assigned = 0
    total_sold = 0
    total_revenue = Decimal("0.00")
    
    if reconciliations:
        try:
            total_assigned = sum(r["recon"].total_bottles_assigned for r in reconciliations)
            total_sold = sum(r["recon"].total_bottles_sold for r in reconciliations)
            total_revenue = sum(r["recon"].total_revenue for r in reconciliations)
        except Exception as e:
            # Log error but use defaults
            import logging
            logging.getLogger(__name__).error(f"Error computing reconciliation totals: {e}", exc_info=True)

    ctx.update(
        {
            "page_title": "Daily Reconciliation",
            "date": date,
            "reconciliations": reconciliations,
            "total_assigned": total_assigned,
            "total_sold": total_sold,
            "total_revenue": total_revenue,
            # Add empty state flag
            "has_data": len(reconciliations) > 0,
        }
    )

    return render(request, "verticals/liquor/reconciliation.html", ctx)


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
@require_POST
def finalize_reconciliation_view(request, reconciliation_id):
    """
    Manager action: Finalize a daily reconciliation.
    """
    business = get_active_business(request)

    # CRITICAL FIX: Guard against None business
    if not business:
        messages.error(request, "No active business found. Please select a business.")
        return redirect("/")

    # Permission check - use helper function
    if not check_is_manager(request.user, business):
        messages.error(request, "Only managers can finalize reconciliation")
        return redirect("verticals:liquor_dashboard")

    try:
        notes = request.POST.get("notes", "").strip()

        recon = finalize_reconciliation(reconciliation_id=reconciliation_id, reconciled_by=request.user, notes=notes)

        messages.success(request, f"✅ Reconciliation for {recon.agent.username} on {recon.date} finalized")

    except PermissionDenied as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, f"Error finalizing reconciliation: {e}")

    return redirect("liquor:reconciliation")


# ==============================================================================
# REPORTS
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def agent_performance_report(request):
    """
    Manager view: Agent performance report with rankings.
    """
    ctx = base.base_context(request)
    business = ctx.get("business")

    # CRITICAL FIX: Safely handle missing business
    if not business:
        messages.error(request, "No active business found. Please select a business.")
        return redirect("/")

    # Permission check - use helper function
    if not check_is_manager(request.user, business):
        messages.error(request, "Only managers can view performance reports")
        return redirect("verticals:liquor_dashboard")

    # Get time period
    try:
        days = int(request.GET.get("days", 30))
    except (ValueError, TypeError):
        days = 30

    # CRITICAL FIX: Safe call to get_top_performing_agents with exception handling
    try:
        top_agents = get_top_performing_agents(business=business, days=days, limit=20)
    except Exception as e:
        # Log error for debugging
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Failed to get top performing agents: {str(e)}", exc_info=True)
        
        # Return empty list and show graceful message
        top_agents = []
        messages.info(request, "No performance data available yet. Agent performance will appear once sales are recorded.")

    ctx.update(
        {
            "page_title": "Agent Performance",
            "top_agents": top_agents,
            "days": days,
        }
    )

    return render(request, "verticals/liquor/agent_performance.html", ctx)


# ==============================================================================
# AJAX ENDPOINTS
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.LIQUOR)
def api_product_stock(request, product_id):
    """
    AJAX: Get current stock level for a product.
    """
    business = get_active_business(request)

    try:
        product = MerchProduct.objects.get(id=product_id, business=business)

        return JsonResponse(
            {
                "success": True,
                "product_id": product.id,
                "name": product.name,
                "quantity_in_stock": product.quantity_in_stock or 0,
                "cost_price": float(product.cost_price or 0),
                "selling_price": float(product.selling_price or 0),
            }
        )

    except MerchProduct.DoesNotExist:
        return JsonResponse({"success": False, "error": "Product not found"}, status=404)
