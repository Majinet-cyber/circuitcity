# wallet/views_costs.py
"""
Admin cost management views.
Managers can create, view, edit, and delete business costs (fixed/variable, recurring/once-off).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import WalletTransaction, TxnType, Ledger
from .services_costs import (
    get_business_costs_for_period,
    add_business_cost,
    get_cost_breakdown_by_category
)
from .utils_costs import ensure_monthly_recurring_costs

try:
    from tenants.utils import get_active_business
except ImportError:
    def get_active_business(request):
        return getattr(request, 'business', None) or getattr(request, 'active_business', None)

try:
    from core.decorators import manager_required
except ImportError:
    def manager_required(view_func):
        """Fallback decorator"""
        from functools import wraps
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not (request.user.is_staff or getattr(request.user, 'is_superuser', False)):
                raise PermissionDenied("Manager access required")
            return view_func(request, *args, **kwargs)
        return _wrapped


def _cost_business(request):
    """Active business, or the user's only active business when none is chosen."""
    business = get_active_business(request)
    if business:
        return business
    try:
        from tenants.models import Membership
        ms = list(Membership.objects.filter(user=request.user, status="ACTIVE").select_related("business")[:2])
        if len(ms) == 1:
            return ms[0].business
    except Exception:
        pass
    return None


def _is_manager(user, business=None) -> bool:
    """Check if user is a manager."""
    if not user or not user.is_authenticated:
        return False
    
    if user.is_staff or user.is_superuser:
        return True
    
    try:
        if hasattr(user, 'profile') and getattr(user.profile, 'is_manager', False):
            return True
    except Exception:
        pass
    
    if business:
        try:
            from tenants.models import Membership
            membership = Membership.objects.filter(
                user=user,
                business=business,
                role='MANAGER',
                status='ACTIVE'
            ).first()
            if membership:
                return True
        except Exception:
            pass
    
    return False


@login_required
@require_http_methods(["GET"])
def admin_cost_list(request: HttpRequest) -> HttpResponse:
    """
    List all costs for the active business.
    Shows fixed vs variable costs, recurring vs once-off.
    """
    business = _cost_business(request)
    if not business:
        messages.error(request, "No active business selected")
        return redirect("wallet:admin_home")
    
    if not _is_manager(request.user, business):
        messages.error(request, "Manager access required")
        return redirect("wallet:admin_home")
    
    from .services_costs import period_cost_lines, recurring_start, recurring_stop, _is_placeholder

    period = request.GET.get('period', 'month')
    cost_summary = get_business_costs_for_period(business, period=period)
    breakdown = get_cost_breakdown_by_category(
        business, cost_summary['period_start'], cost_summary['period_end']
    ) or {}

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_lines = period_cost_lines(business, month_start, today)
    month_costs_total = sum((l["amount"] for l in month_lines), Decimal("0"))

    monthly_costs = []
    monthly_total = Decimal("0")
    for c in WalletTransaction.objects.filter(
        business=business, ledger=Ledger.COMPANY,
        type=TxnType.COST_RECURRING, is_recurring=True,
    ).order_by('-created_at'):
        if _is_placeholder(c):
            continue
        meta = c.meta or {}
        stop = recurring_stop(c)
        active = stop is None or stop >= today
        monthly_costs.append({
            "id": c.pk,
            "name": meta.get("cost_name") or c.note,
            "note": meta.get("cost_note", ""),
            "amount": abs(c.amount),
            "start": recurring_start(c),
            "stop": stop,
            "active": active,
        })
        if active:
            monthly_total += abs(c.amount)

    once_off = []
    for c in WalletTransaction.objects.filter(
        business=business, ledger=Ledger.COMPANY, type=TxnType.COST_ONCE_OFF,
        effective_date__gte=today - timedelta(days=90),
    ).order_by('-effective_date', '-created_at')[:60]:
        meta = c.meta or {}
        once_off.append({
            "id": c.pk,
            "name": meta.get("cost_name") or c.note,
            "note": meta.get("cost_note", ""),
            "amount": abs(c.amount),
            "date": c.effective_date,
        })

    # This month's sales profit (before costs), from the vertical's own figures
    sales_profit = None
    try:
        from inventory.analytics.registry import get_adapter
        kind = getattr(business, "business_kind", None) or getattr(business, "vertical", None) or "phones"
        k = get_adapter(kind, business).kpis(business, month_start, today)
        sales_profit = Decimal(str(k.get("profit") or 0)) + Decimal(str(k.get("costs") or 0))
    except Exception:
        sales_profit = None

    net_month = None
    covered_pct = None
    if sales_profit is not None:
        net_month = sales_profit - month_costs_total
        if month_costs_total > 0:
            covered_pct = max(0, min(100, int(sales_profit / month_costs_total * 100)))

    context = {
        'business': business,
        'period': period,
        'cost_summary': cost_summary,
        'fixed_costs': breakdown.get('fixed') or [],
        'variable_costs': breakdown.get('variable') or [],
        'fixed_total': breakdown.get('fixed_total') or Decimal('0'),
        'variable_total': breakdown.get('variable_total') or Decimal('0'),
        # Real cost rows (not the old auto-created monthly copies)
        'costs': WalletTransaction.objects.filter(
            business=business, ledger=Ledger.COMPANY,
            type__in=[TxnType.COST_ONCE_OFF, TxnType.COST_RECURRING],
        ).exclude(type=TxnType.COST_RECURRING, is_recurring=False).order_by('-created_at'),
        'monthly_costs': monthly_costs,
        'monthly_total': monthly_total,
        'once_off_costs': once_off,
        'month_lines': month_lines,
        'month_costs_total': month_costs_total,
        'month_start': month_start,
        'today': today,
        'sales_profit': sales_profit,
        'net_month': net_month,
        'covered_pct': covered_pct,
        'show_search': False,
    }

    # Explicitly render the app-specific template to avoid ambiguity
    return render(request, 'wallet/admin_costs.html', context)


@login_required
@require_http_methods(["GET", "POST"])
def admin_cost_create(request: HttpRequest) -> HttpResponse:
    """
    Create a new business cost.
    """
    business = _cost_business(request)
    if not business:
        messages.error(request, "No active business selected")
        return redirect("wallet:admin_home")
    
    if not _is_manager(request.user, business):
        messages.error(request, "Manager access required")
        return redirect("wallet:admin_home")
    
    if request.method == "POST":
        try:
            # Get form data
            name = request.POST.get('name', '').strip()
            amount_str = request.POST.get('amount', '0').strip()
            cost_category = request.POST.get('cost_category', 'variable')
            # The form sends 1/0 (select); checkboxes send 'on'. Only 'on' was
            # accepted, so every recurring cost was saved as once-off.
            is_recurring = str(request.POST.get('is_recurring', '')).strip().lower() in ('1', 'on', 'true', 'yes')
            effective_date_str = request.POST.get('effective_date', '')
            note = request.POST.get('note', '').strip()
            if 'cost_category' not in request.POST:
                cost_category = 'fixed' if is_recurring else 'variable'
            
            # Validate
            if not name:
                messages.error(request, "Give the cost a name, e.g. Rent")
                return redirect("wallet:admin_cost_list")
            
            try:
                amount = Decimal(amount_str.replace(',', ''))
                if amount <= 0:
                    raise InvalidOperation("Amount must be positive")
            except (InvalidOperation, ValueError):
                messages.error(request, "Invalid amount: enter an amount above zero")
                return redirect("wallet:admin_cost_list")
            
            # Parse effective date
            if effective_date_str:
                try:
                    effective_date = date.fromisoformat(effective_date_str)
                except ValueError:
                    effective_date = timezone.localdate()
            else:
                effective_date = timezone.localdate()
            
            # Create cost
            add_business_cost(
                business=business,
                name=name,
                amount=amount,
                cost_category=cost_category,
                is_recurring=is_recurring,
                effective_date=effective_date,
                created_by=request.user,
                note=note
            )
            
            if is_recurring:
                messages.success(
                    request,
                    f"{name} saved: MK {amount:,.0f} every month from {effective_date:%d %b}. "
                    f"It counts against this month's profit now, and your sales win it back."
                )
            else:
                messages.success(request, f"{name} saved: MK {amount:,.0f} on {effective_date:%d %b}.")
            return redirect("wallet:admin_cost_list")
            
        except Exception as e:
            messages.error(request, f"Error creating cost: {str(e)}")
            return redirect("wallet:admin_cost_list")  # form lives on the list page (no separate template)
    
    # GET: the add form lives on the costs page
    return admin_cost_list(request)


@login_required
@require_http_methods(["GET", "POST"])
def admin_cost_edit(request: HttpRequest, cost_id: int) -> HttpResponse:
    """
    Edit an existing cost.
    """
    business = _cost_business(request)
    if not business:
        messages.error(request, "No active business selected")
        return redirect("wallet:admin_home")
    
    if not _is_manager(request.user, business):
        messages.error(request, "Manager access required")
        return redirect("wallet:admin_home")
    
    try:
        cost = WalletTransaction.objects.get(
            pk=cost_id,
            business=business,
            ledger=Ledger.COMPANY,
            type__in=[TxnType.COST_ONCE_OFF, TxnType.COST_RECURRING]
        )
    except WalletTransaction.DoesNotExist:
        messages.error(request, "Cost not found")
        return redirect("wallet:admin_cost_list")
    
    if request.method == "POST":
        try:
            # Get form data
            name = request.POST.get('name', '').strip()
            amount_str = request.POST.get('amount', '0').strip()
            cost_category = request.POST.get('cost_category', 'variable')
            # The form sends 1/0 (select); checkboxes send 'on'. Only 'on' was
            # accepted, so every recurring cost was saved as once-off.
            is_recurring = str(request.POST.get('is_recurring', '')).strip().lower() in ('1', 'on', 'true', 'yes')
            effective_date_str = request.POST.get('effective_date', '')
            note = request.POST.get('note', '').strip()
            
            # Validate
            if not name:
                messages.error(request, "Cost name is required")
                return redirect("wallet:admin_cost_list")  # form lives on the list page (no separate template)
            
            try:
                amount = Decimal(amount_str)
                if amount <= 0:
                    raise InvalidOperation("Amount must be positive")
            except (InvalidOperation, ValueError):
                messages.error(request, "Invalid amount")
                return redirect("wallet:admin_cost_list")  # form lives on the list page (no separate template)
            
            # Parse effective date
            if effective_date_str:
                try:
                    effective_date = date.fromisoformat(effective_date_str)
                except ValueError:
                    effective_date = cost.effective_date
            else:
                effective_date = cost.effective_date
            
            # Update cost
            cost.amount = -abs(amount)  # Store as negative
            cost.note = f"{name}" + (f" - {note}" if note else "")
            cost.effective_date = effective_date
            cost.is_recurring = is_recurring
            cost.type = TxnType.COST_RECURRING if is_recurring else TxnType.COST_ONCE_OFF
            cost.effective_from = effective_date if is_recurring else None
            
            # Update metadata
            meta = cost.meta or {}
            meta['cost_category'] = cost_category
            meta['cost_name'] = name
            cost.meta = meta
            
            cost.save()
            
            messages.success(request, f"Cost '{name}' updated successfully")
            return redirect("wallet:admin_cost_list")
            
        except Exception as e:
            messages.error(request, f"Error updating cost: {str(e)}")
    
    # GET request - show form with existing data
    meta = cost.meta or {}
    cost_name = meta.get('cost_name', cost.note)
    cost_category = meta.get('cost_category', 'variable')
    
    context = {
        'business': business,
        'cost': cost,
        'cost_name': cost_name,
        'cost_amount': abs(cost.amount),
        'cost_category': cost_category,
        'is_edit': True,
    }
    
    # Editing happens inline on the cost list (there is no separate form template).
    return redirect("wallet:admin_cost_list")


@login_required
@require_http_methods(["POST"])
def admin_cost_delete(request: HttpRequest, cost_id: int) -> HttpResponse:
    """
    Delete a cost.
    """
    business = _cost_business(request)
    if not business:
        messages.error(request, "No active business selected")
        return redirect("wallet:admin_home")
    
    if not _is_manager(request.user, business):
        messages.error(request, "Manager access required")
        return redirect("wallet:admin_home")
    
    try:
        cost = WalletTransaction.objects.get(
            pk=cost_id,
            business=business,
            ledger=Ledger.COMPANY,
            type__in=[TxnType.COST_ONCE_OFF, TxnType.COST_RECURRING]
        )
        
        cost_name = (cost.meta or {}).get('cost_name', cost.note)
        cost.delete()
        
        messages.success(request, f"Cost '{cost_name}' deleted successfully")
        
    except WalletTransaction.DoesNotExist:
        messages.error(request, "Cost not found")
    except Exception as e:
        messages.error(request, f"Error deleting cost: {str(e)}")
    
    return redirect("wallet:admin_cost_list")



@login_required
@require_http_methods(["POST"])
def admin_cost_stop(request: HttpRequest, cost_id: int) -> HttpResponse:
    """Stop a monthly cost from now on (past months keep it), or restart it."""
    business = _cost_business(request)
    if not business or not _is_manager(request.user, business):
        messages.error(request, "Manager access required")
        return redirect("wallet:admin_cost_list")
    cost = get_object_or_404(
        WalletTransaction, pk=cost_id, business=business, ledger=Ledger.COMPANY,
        type=TxnType.COST_RECURRING, is_recurring=True,
    )
    meta = dict(cost.meta or {})
    name = meta.get("cost_name") or cost.note
    if request.POST.get("action") == "restart":
        meta.pop("ended_on", None)
        messages.success(request, f"{name} is running again every month.")
    else:
        today = timezone.localdate()
        meta["ended_on"] = today.isoformat()
        messages.success(request, f"{name} stopped. It no longer counts after {today:%d %b}; past months keep it.")
    cost.meta = meta
    cost.save(update_fields=["meta"])
    return redirect("wallet:admin_cost_list")
