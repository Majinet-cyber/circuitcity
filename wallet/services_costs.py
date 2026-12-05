# wallet/services_costs.py
"""
Cost management services for the admin wallet.
Managers can track fixed and variable costs (recurring or once-off).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from django.db.models import Sum, Q
from django.utils import timezone

from .models import WalletTransaction, TxnType, Ledger


def get_business_costs_for_period(
    business,
    period: str = 'month',
    start_date: Optional[date] = None,
    end_date: Optional[date] = None
) -> dict:
    """
    Calculate total costs for a business in a given period.
    
    Args:
        business: Business instance
        period: 'month', 'week', 'year', or 'custom'
        start_date: Start date for custom period
        end_date: End date for custom period
    
    Returns:
        Dictionary with cost totals:
        {
            'fixed_costs_total': Decimal,
            'variable_costs_total': Decimal,
            'overall_costs_total': Decimal,
            'recurring_costs': Decimal,
            'once_off_costs': Decimal,
            'period_start': date,
            'period_end': date,
        }
    """
    today = timezone.localdate()
    
    # Determine period dates
    if period == 'month':
        period_start = today.replace(day=1)
        # Last day of month
        if today.month == 12:
            period_end = today.replace(month=12, day=31)
        else:
            next_month = today.replace(month=today.month + 1, day=1)
            period_end = next_month - timedelta(days=1)
    elif period == 'week':
        # Start of week (Monday)
        period_start = today - timedelta(days=today.weekday())
        period_end = period_start + timedelta(days=6)
    elif period == 'year':
        period_start = today.replace(month=1, day=1)
        period_end = today.replace(month=12, day=31)
    elif period == 'custom' and start_date and end_date:
        period_start = start_date
        period_end = end_date
    else:
        # Default to current month
        period_start = today.replace(day=1)
        if today.month == 12:
            period_end = today.replace(month=12, day=31)
        else:
            next_month = today.replace(month=today.month + 1, day=1)
            period_end = next_month - timedelta(days=1)
    
    lines = period_cost_lines(business, period_start, period_end)
    recurring_total = sum((r["amount"] for r in lines if r["is_recurring"]), Decimal("0.00"))
    once_off_total = sum((r["amount"] for r in lines if not r["is_recurring"]), Decimal("0.00"))
    fixed_total = sum((r["amount"] for r in lines if r["category"] == "fixed"), Decimal("0.00"))
    variable_total = sum((r["amount"] for r in lines if r["category"] != "fixed"), Decimal("0.00"))
    overall_total = fixed_total + variable_total

    return {
        'fixed_costs_total': fixed_total,
        'variable_costs_total': variable_total,
        'overall_costs_total': overall_total,
        'recurring_costs': recurring_total,
        'once_off_costs': once_off_total,
        'period_start': period_start,
        'period_end': period_end,
    }


def add_business_cost(
    business,
    name: str,
    amount: Decimal,
    cost_category: str = 'variable',  # 'fixed' or 'variable'
    is_recurring: bool = False,
    effective_date: Optional[date] = None,
    created_by=None,
    note: str = '',
) -> WalletTransaction:
    """
    Add a cost entry for a business.
    
    Args:
        business: Business instance
        name: Name/description of the cost
        amount: Cost amount (positive value, will be stored as negative)
        cost_category: 'fixed' or 'variable'
        is_recurring: Whether this is a recurring cost
        effective_date: Date the cost is effective from
        created_by: User who created this cost
        note: Additional notes
    
    Returns:
        WalletTransaction instance
    """
    if effective_date is None:
        effective_date = timezone.localdate()
    
    # Costs are stored as negative amounts
    cost_amount = -abs(amount)
    
    # Determine transaction type
    txn_type = TxnType.COST_RECURRING if is_recurring else TxnType.COST_ONCE_OFF
    
    # Build note with name
    full_note = f"{name}"
    if note:
        full_note += f" - {note}"
    
    # Create transaction
    txn = WalletTransaction.objects.create(
        business=business,
        ledger=Ledger.COMPANY,
        type=txn_type,
        amount=cost_amount,
        note=full_note,
        effective_date=effective_date,
        effective_from=effective_date if is_recurring else None,
        is_recurring=is_recurring,
        created_by=created_by,
        meta={
            'cost_category': cost_category,
            'cost_name': name,
            'cost_note': note,
        }
    )
    try:
        from .business_memory import record_cash_bank_transaction
        from .models import CashBankTransaction

        record_cash_bank_transaction(
            business=business,
            amount=amount,
            direction=CashBankTransaction.Direction.CASH_OUT,
            category="Business expense",
            payment_method="cash",
            tx_date=effective_date,
            description=full_note,
            related_sale_reference=f"cost:{txn.pk}",
            created_by=created_by,
        )
    except Exception:
        pass
    
    return txn


def get_recurring_costs_for_month(business, year: int, month: int) -> Decimal:
    """
    Calculate total recurring costs that should be applied for a specific month.
    
    This includes:
    - Recurring costs created in or before this month
    - That are still active (no end date or end date >= month)
    
    Args:
        business: Business instance
        year: Year (e.g., 2024)
        month: Month (1-12)
    
    Returns:
        Total recurring costs for the month
    """
    from datetime import date
    
    # Get start and end of target month
    month_start = date(year, month, 1)
    if month == 12:
        month_end = date(year, 12, 31)
    else:
        month_end = date(year, month + 1, 1) - timedelta(days=1)
    
    # Get all recurring costs that apply to this month
    recurring_costs = WalletTransaction.objects.filter(
        business=business,
        ledger=Ledger.COMPANY,
        type=TxnType.COST_RECURRING,
        is_recurring=True,
        effective_from__lte=month_end  # Started on or before the month
    )
    
    total = abs(
        recurring_costs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    )
    
    return total


def get_cost_breakdown_by_category(business, start_date: date, end_date: date) -> dict:
    """
    Get a detailed breakdown of costs by category.
    
    Returns:
        {
            'fixed': [list of cost dicts],
            'variable': [list of cost dicts],
            'fixed_total': Decimal,
            'variable_total': Decimal,
        }
    """
    fixed_costs, variable_costs = [], []
    fixed_total = variable_total = Decimal("0.00")
    for line in period_cost_lines(business, start_date, end_date):
        row = dict(line, type="Monthly" if line["is_recurring"] else "Once-off")
        if line["category"] == "fixed":
            fixed_costs.append(row)
            fixed_total += line["amount"]
        else:
            variable_costs.append(row)
            variable_total += line["amount"]

    return {
        'fixed': fixed_costs,
        'variable': variable_costs,
        'fixed_total': fixed_total,
        'variable_total': variable_total,
    }



# ---------------------------------------------------------------------------
# One rule for "what costs hit profit in this period" (every dashboard uses it)
# ---------------------------------------------------------------------------
# * A once-off cost counts on its date.
# * A monthly cost (rent, salaries ...) is charged in full on its start date in
#   its first month, then on the 1st of every later month until it is stopped.
#   So adding rent makes this month's profit dip straight away; sales then
#   recover it. Nothing has to be "generated" for this to work.
# * Auto-created monthly copies of older versions (is_recurring=False rows of
#   type COST_RECURRING with meta.auto_created) are ignored: the monthly cost
#   itself is the source of truth, so nothing is counted twice.

def _as_date(value):
    if value is None:
        return None
    if hasattr(value, "date") and callable(getattr(value, "date")):
        try:
            return timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
        except Exception:
            return value.date()
    return value


def _months_between(first: date, last: date):
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        yield date(y, m, 1)
        m += 1
        if m == 13:
            y, m = y + 1, 1


def recurring_start(cost) -> Optional[date]:
    return _as_date(cost.effective_from) or _as_date(cost.effective_date) or _as_date(cost.created_at)


def recurring_stop(cost) -> Optional[date]:
    raw = (cost.meta or {}).get("ended_on")
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def recurring_charge_dates(cost, start: date, end: date) -> list:
    """Dates in [start, end] on which this monthly cost is charged."""
    first = recurring_start(cost)
    if first is None or end < start:
        return []
    stop = recurring_stop(cost)
    out = []
    for month in _months_between(max(first, start).replace(day=1), end):
        charge = first if (month.year, month.month) == (first.year, first.month) else month
        if stop and charge > stop:
            break
        if start <= charge <= end:
            out.append(charge)
    return out


def _is_placeholder(cost) -> bool:
    meta = cost.meta or {}
    return bool(meta.get("is_template") or meta.get("seeded")) and abs(cost.amount or 0) <= Decimal("0.01")


def monthly_costs_qs(business):
    return WalletTransaction.objects.filter(
        business=business, ledger=Ledger.COMPANY,
        type=TxnType.COST_RECURRING, is_recurring=True,
    )


def once_off_costs_qs(business, start: date, end: date):
    return WalletTransaction.objects.filter(
        business=business, ledger=Ledger.COMPANY,
        type=TxnType.COST_ONCE_OFF,
        effective_date__gte=start, effective_date__lte=end,
    )


def period_cost_lines(business, start, end) -> list:
    """Every cost charge in [start, end] (dates inclusive), newest first."""
    start, end = _as_date(start), _as_date(end)
    if not business or start is None or end is None:
        return []
    lines = []
    for c in once_off_costs_qs(business, start, end):
        meta = c.meta or {}
        lines.append({
            "id": c.pk, "name": meta.get("cost_name") or c.note or "Cost",
            "amount": abs(c.amount or Decimal("0")), "date": c.effective_date,
            "is_recurring": False, "category": meta.get("cost_category", "variable"),
        })
    for c in monthly_costs_qs(business):
        if _is_placeholder(c):
            continue
        meta = c.meta or {}
        for d in recurring_charge_dates(c, start, end):
            lines.append({
                "id": c.pk, "name": meta.get("cost_name") or c.note or "Monthly cost",
                "amount": abs(c.amount or Decimal("0")), "date": d,
                "is_recurring": True, "category": meta.get("cost_category", "fixed"),
            })
    lines.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return lines


def period_cost_total(business, start, end) -> Decimal:
    """Total business costs (admin wallet) that hit profit in [start, end]."""
    return sum((r["amount"] for r in period_cost_lines(business, start, end)), Decimal("0.00"))
