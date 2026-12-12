# inventory/verticals/mobilemoney.py
"""
Mobile Money vertical — agent float management, transactions, credits,
commissions, reconciliation, and inter-agent settlements.

Real operational tool for Airtel Money and TNM Mpamba agents in Malawi.
"""
from __future__ import annotations

from datetime import date as dt_date, timedelta
import logging
from functools import wraps
from uuid import UUID, uuid4
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction as db_transaction
from django.db.models import DecimalField, Q, Sum, Value, Count, F
from django.db.models.functions import Coalesce, TruncDate
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from inventory.helpers import get_active_business
from inventory.models_mobilemoney import (
    AgentSettlement,
    AgentSettlementType,
    CommissionRule,
    CommissionRuleType,
    CreditType,
    MobileMoneyCredit,
    MobileMoneyNetwork,
    MobileMoneyReconciliation,
    MobileMoneyTransaction,
    MobileMoneyTxType,
    TX_MOVEMENTS,
    MobileMoneyOpening,
    MobileMoneyPreferences,
    MobileMoneyRepayment,
)
from inventory.services.mobile_money_ledger import (
    PROVIDER_TYPES,
    balanced_streak,
    day_open,
    day_summary,
    position,
    wallet_total,
)
from tenants.models import Business
from tenants.scope import get_membership
from tenants.utils import require_business

# ── Shared helpers ────────────────────────────────────────────────────────────

_DEC = DecimalField(max_digits=12, decimal_places=2)
_ZERO = Decimal("0.00")
_MAX_MONEY = Decimal("9999999999.99")  # max_digits=12, decimal_places=2

logger = logging.getLogger(__name__)
_SAVE_FAILED = "Could not save that. Nothing was recorded; please try again."


class _InputError(ValueError):
    """A customer-safe message about what was typed."""


def _money(
    request, name: str, label: str, *, default: str = "0", allow_blank: bool = True, places: str = "0.01"
) -> Decimal | None:
    """Read an amount typed by the user: commas allowed; garbage, NaN, infinity or negatives refused."""
    raw = (request.POST.get(name) or "").replace(",", "").strip()
    if not raw:
        if not allow_blank:
            return None
        raw = default
    try:
        value = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise _InputError(f"{label} must be a number.")
    if not value.is_finite():
        raise _InputError(f"{label} must be a number.")
    if value < 0:
        raise _InputError(f"{label} cannot be negative.")
    if value > _MAX_MONEY:
        raise _InputError(f"{label} is too large.")
    rounded = value.quantize(Decimal(places))
    if rounded != value:
        raise _InputError(f"{label} allows at most {-Decimal(places).as_tuple().exponent} decimal places.")
    return rounded


def _choice(request, name: str, choices, default: str, label: str) -> str:
    value = request.POST.get(name) or default
    if value not in {c[0] for c in choices}:
        raise _InputError(f"Choose a valid {label}.")
    return value


def _compute_movements(tx_type: str, amount: Decimal) -> tuple[Decimal, Decimal]:
    """Return (cash_movement, float_movement) for a transaction type."""
    signs = TX_MOVEMENTS.get(tx_type, (0, 0))
    return Decimal(str(signs[0])) * amount, Decimal(str(signs[1])) * amount


def _matching_rule(business, network, tx_type, amount):
    rules = (
        CommissionRule.objects.filter(
            business=business,
            network=network,
            tx_type=tx_type,
            is_active=True,
            min_amount__lte=amount,
        )
        .filter(Q(max_amount__isnull=True) | Q(max_amount__gte=amount))
        .order_by("min_amount", "pk")
    )
    first = None
    for rule in rules:
        first = first or rule
        if rule.calculate(amount) > 0:
            return rule
    return first


def _auto_commission(business, network: str, tx_type: str, amount: Decimal) -> Decimal:
    rule = _matching_rule(business, network, tx_type, amount)
    return rule.calculate(amount) if rule else _ZERO


def _generate_insights(ctx: dict) -> list[str]:
    """Generate smart operational insights based on dashboard context."""
    insights = []
    diff = ctx.get("recon_difference", _ZERO)
    if diff < -Decimal("5000"):
        insights.append(f"You are short by MWK {abs(diff):,.0f} — check your reconciliation")
    elif diff > Decimal("5000"):
        insights.append(f"You have an overage of MWK {diff:,.0f} — verify your cash count")

    overdue = ctx.get("overdue_count", 0)
    if overdue:
        insights.append(f"{overdue} overdue credit{'s' if overdue != 1 else ''} need follow-up")

    float_bal = ctx.get("float_balance", _ZERO)
    float_min = ctx.get("float_threshold", Decimal("20000"))
    if float_min is not None and _ZERO < float_bal < float_min:
        insights.append("Float is low — consider topping up before evening traffic")

    airtel_comm = ctx.get("airtel_commission_today", _ZERO)
    tnm_comm = ctx.get("tnm_commission_today", _ZERO)
    if airtel_comm > tnm_comm and tnm_comm > 0:
        insights.append("Airtel Money generated more commission today")
    elif tnm_comm > airtel_comm and airtel_comm > 0:
        insights.append("TNM Mpamba generated more commission today")

    total_debts = ctx.get("total_agent_debts", _ZERO)
    if total_debts > Decimal("50000"):
        insights.append(f"Agent debts total MWK {total_debts:,.0f} — plan repayment soon")

    return insights


def _access(view):
    @login_required
    @require_business
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        business = get_active_business(request)
        if not business or business.business_kind != "mobile_money":
            raise PermissionDenied
        membership = get_membership(request.user, business)
        owner = business.created_by_id == request.user.pk
        if not (membership or owner or request.user.is_superuser):
            raise PermissionDenied
        request.mm_manager = (
            owner or request.user.is_superuser or bool(membership and membership.role == "MANAGER")
        )
        return view(request, *args, **kwargs)

    return wrapped


def _lock(business):
    # Serialise counts, opening balances and postings on the same business row.
    Business.objects.select_for_update().only("pk").get(pk=business.pk)


def _key(request):
    raw = request.POST.get("request_id")
    try:
        return UUID(raw) if raw else uuid4()  # Older callers do not supply a form key.
    except (ValueError, TypeError):
        raise _InputError("Reload the form to get a fresh recording reference.")


def _required_money(request, name, label):
    value = _money(request, name, label, allow_blank=False)
    if value is None:
        raise _InputError(f"Enter {label.lower()}, including zero where applicable.")
    return value


def _wallet_counts(request, required=False):
    keys = MobileMoneyNetwork.choices
    if not required and not any(request.POST.get(f"wallet_{k}", "").strip() for k, _ in keys):
        return None
    return {k: str(_required_money(request, f"wallet_{k}", label + " float")) for k, label in keys}


def _prefs(business):
    return MobileMoneyPreferences.objects.filter(business=business).first() or MobileMoneyPreferences(
        business=business
    )


def _page(request, name, context):
    tabs = (
        ("dashboard", "Overview"),
        ("transactions", "Record"),
        ("commissions", "Commissions"),
        ("credits", "Credits & debts"),
        ("settlements", "Settlements"),
        ("reconciliation", "End of day"),
    )
    links = [
        dict(
            label=label,
            url=reverse(f"mobilemoney:{key}"),
            active=key == ("transactions" if name == "receipt" else name),
        )
        for key, label in tabs
    ]
    return render(
        request,
        f"verticals/mobilemoney/{name}.html",
        {
            "mm_links": links,
            "business": get_active_business(request),
            "active_tab": name,
            "can_manage": request.mm_manager,
            "networks": MobileMoneyNetwork.choices,
            "request_id": uuid4(),
            **context,
        },
    )


def _error(request, exc, operation, business):
    if isinstance(exc, _InputError):
        messages.error(request, str(exc))
    else:
        logger.exception("mobilemoney: %s failed for business %s", operation, business.pk)
        messages.error(request, _SAVE_FAILED)


def _store_once(model, business, key, values):
    record = model.objects.filter(business=business, request_id=key).first()
    if record:
        if any(getattr(record, field) != value for field, value in values.items()):
            raise _InputError("This form was already recorded with different details. Open a new form.")
        return record, False
    return model.objects.create(business=business, request_id=key, **values), True


@_access
def dashboard(request):
    business = get_active_business(request)
    today = timezone.localdate()
    current = position(business, today)
    prefs = _prefs(business)
    txs = MobileMoneyTransaction.objects.filter(business=business)
    day = txs.filter(created_at__date=today).aggregate(
        count=Count("pk"),
        commission_total=Sum("commission"),
        cash_in=Sum("amount", filter=Q(tx_type__in=("cash_in", "send_money"))),
        cash_out=Sum("amount", filter=Q(tx_type__in=("cash_out", "receive_money"))),
        airtel=Sum("commission", filter=Q(network="airtel")),
        tnm=Sum("commission", filter=Q(network="tnm")),
        purchased=Sum("amount", filter=Q(tx_type=MobileMoneyTxType.FLOAT_PURCHASE)),
    )
    credits = MobileMoneyCredit.objects.filter(business=business)
    open_credits = credits.exclude(status=MobileMoneyCredit.STATUS_PAID)
    outstanding = {
        r["credit_type"]: r["amount"]
        for r in open_credits.values("credit_type").annotate(
            amount=Sum(F("amount_credited") - F("amount_repaid"))
        )
    }
    owed = outstanding.get(CreditType.CUSTOMER_CREDIT, _ZERO)
    owe = outstanding.get(CreditType.AGENT_DEBT, _ZERO)
    closes = MobileMoneyReconciliation.objects.filter(business=business)
    latest = closes.first()
    warnings = []
    if current.established:
        for label, value, threshold in (
            ("Cash", current.cash, prefs.cash_threshold),
            ("Electronic float", current.float, prefs.float_threshold),
        ):
            if threshold is not None and value < threshold:
                warnings.append(f"{label} needs MWK {threshold - value:,.2f} to reach your minimum.")
    actions = [
        (key, label, reverse("mobilemoney:transactions") + f"?type={key}")
        for key, label in (
            ("cash_in", "Cash in"),
            ("cash_out", "Cash out"),
            ("float_purchase", "Buy float"),
            ("airtime", "Airtime"),
        )
    ]
    actions += [
        ("credit", "Record credit", reverse("mobilemoney:credits") + "?new=1"),
        ("close", "End of day", reverse("mobilemoney:reconciliation")),
    ]
    return _page(
        request,
        "dashboard",
        {
            "quick_actions": [dict(icon=i, label=l, url=u) for i, l, u in actions],
            "today": today,
            "position": current,
            "cash_in_hand": current.cash,
            "float_balance": current.float,
            "wallets": (
                [(label, current.wallets[k]) for k, label in MobileMoneyNetwork.choices]
                if current.wallets
                else None
            ),
            "today_tx_count": day["count"],
            "today_commission": day["commission_total"] or _ZERO,
            "float_purchased": day["purchased"] or _ZERO,
            "latest_recon": latest,
            "credits_outstanding": owed,
            "total_agent_debts": owe,
            "net_balance": current.cash + current.float + owed - owe if current.established else None,
            "pending_settlements": AgentSettlement.objects.filter(
                business=business, is_settled=False
            ).count(),
            "overdue_count": open_credits.filter(due_date__lt=today).count(),
            "recent_transactions": txs.order_by("-created_at", "-pk")[:5],
            "streak": balanced_streak(closes, today),
            "closed_month": closes.filter(date__range=(today.replace(day=1), today)).count(),
            "recovered": MobileMoneyRepayment.objects.filter(
                credit__business=business,
                credit__credit_type=CreditType.CUSTOMER_CREDIT,
                created_at__date__range=(today.replace(day=1), today),
            ).aggregate(total=Sum("amount"))["total"]
            or _ZERO,
            "turnover_in": day["cash_in"] or _ZERO,
            "turnover_out": day["cash_out"] or _ZERO,
            "insights": _generate_insights(
                {
                    "recon_difference": latest.difference if latest else _ZERO,
                    "airtel_commission_today": day["airtel"] or _ZERO,
                    "tnm_commission_today": day["tnm"] or _ZERO,
                    "float_threshold": None,
                    "total_agent_debts": owe,
                }
            ),
            "warnings": warnings,
            "is_demo": False,
            "prefs": prefs,
            "opening": MobileMoneyOpening.objects.filter(business=business).first(),
        },
    )


@_access
def setup(request):
    business = get_active_business(request)
    if not request.mm_manager:
        raise PermissionDenied
    today = timezone.localdate()
    if request.method == "POST":
        try:
            with db_transaction.atomic():
                _lock(business)
                if request.POST.get("action") == "preferences":
                    prefs = _prefs(business)
                    prefs.primary_network = _choice(
                        request, "primary_network", MobileMoneyNetwork.choices, "airtel", "provider"
                    )
                    for field, label in (
                        ("cash_threshold", "Cash minimum"),
                        ("float_threshold", "Float minimum"),
                        ("daily_goal", "Daily goal"),
                        ("monthly_goal", "Monthly goal"),
                    ):
                        setattr(prefs, field, _money(request, field, label, allow_blank=False))
                    prefs.save()
                elif request.POST.get("action") == "opening":
                    if MobileMoneyOpening.objects.filter(business=business).exists():
                        raise _InputError("The opening balance has already been recorded.")
                    if MobileMoneyReconciliation.objects.filter(business=business, date__gte=today).exists():
                        raise _InputError(
                            "This day is already closed. Set up opening balances on the next open day."
                        )
                    cash = _required_money(request, "cash", "Opening cash")
                    wallets = _wallet_counts(request, required=True)
                    previous = day_open(business, today)
                    if previous.established and (
                        cash != previous.cash or wallet_total(wallets) != previous.float
                    ):
                        raise _InputError(
                            "The opening must match the carried balances. Record a count difference at closing."
                        )
                    if previous.wallets and any(
                        Decimal(wallets[k]) != v for k, v in previous.wallets.items()
                    ):
                        raise _InputError(
                            "Keep each carried provider balance. Record any wallet difference at closing."
                        )
                    MobileMoneyOpening.objects.create(
                        business=business, date=today, cash=cash, wallets=wallets, created_by=request.user
                    )
                else:
                    raise _InputError("Choose an opening count or settings to save.")
            messages.success(
                request,
                (
                    "Opening balances recorded."
                    if request.POST.get("action") == "opening"
                    else "Settings saved."
                ),
            )
            return redirect("mobilemoney:dashboard")
        except Exception as exc:
            _error(request, exc, "setup", business)
    opening = MobileMoneyOpening.objects.filter(business=business).select_related("created_by").first()
    prefs = _prefs(business)
    fields = (
        ("cash_threshold", "Cash minimum"),
        ("float_threshold", "Float minimum"),
        ("daily_goal", "Daily commission goal"),
        ("monthly_goal", "Monthly commission goal"),
    )
    return _page(
        request,
        "setup",
        {
            "today": today,
            "prefs": prefs,
            "previous": day_open(business, today),
            "opening": opening,
            "opening_wallets": (
                [(label, Decimal(opening.wallets[k])) for k, label in MobileMoneyNetwork.choices]
                if opening
                else []
            ),
            "preference_fields": [
                dict(name=key, label=label, value=getattr(prefs, key)) for key, label in fields
            ],
        },
    )


@_access
def transactions(request):
    business = get_active_business(request)
    prior_provider = request.session.get(f"mm_provider_{business.pk}") or _prefs(business).primary_network
    default_type = request.GET.get("type", "cash_in")
    if request.method == "POST":
        try:
            tx_type = _choice(request, "tx_type", MobileMoneyTxType.choices, "cash_in", "transaction type")
            network = _choice(request, "network", MobileMoneyNetwork.choices, prior_provider, "network")
            amount = _required_money(request, "amount", "Amount")
            if amount <= 0:
                raise _InputError("Amount must be greater than 0.")
            commission = _money(request, "commission", "Commission", allow_blank=False)
            charges = _money(request, "charges", "Charges")
            key = _key(request)
            cash_delta, float_delta = _compute_movements(tx_type, amount)
            details = {
                name: request.POST.get(name, "").strip()
                for name in ("customer_name", "customer_phone", "reference_number", "notes")
            }
            for field, limit in (("customer_name", 150), ("customer_phone", 20), ("reference_number", 50)):
                if len(details[field]) > limit:
                    raise _InputError(
                        f"{field.replace('_', ' ').capitalize()} must be {limit} characters or fewer."
                    )
            with db_transaction.atomic():
                _lock(business)
                existing = MobileMoneyTransaction.objects.filter(business=business, request_id=key).first()
                if existing:
                    if (
                        existing.amount != amount
                        or existing.tx_type != tx_type
                        or existing.network != network
                        or existing.charges != charges
                        or any(getattr(existing, k) != v for k, v in details.items())
                        or (commission is not None and existing.commission != commission)
                        or (commission is None) != (existing.commission_source != "manual")
                    ):
                        raise _InputError(
                            "This form was already recorded with different details. Start a new transaction."
                        )
                    return redirect("mobilemoney:receipt", pk=existing.pk)
                now = timezone.now()
                today = timezone.localdate(now)
                if MobileMoneyReconciliation.objects.filter(business=business, date=today).exists():
                    raise _InputError("Today is closed. The recorded closing count is final.")
                if (
                    details["reference_number"]
                    and MobileMoneyTransaction.objects.filter(
                        business=business, network=network, reference_number=details["reference_number"]
                    ).exists()
                ):
                    raise _InputError(
                        "This provider reference is already in the ledger. Check recent transactions."
                    )
                current = position(business, today)
                if float_delta < 0 and (
                    current.float + float_delta < -500000
                    or (current.wallets and current.wallets[network] + float_delta < -500000)
                ):
                    raise _InputError(
                        "This entry would take recorded float below the -MWK 500,000 safeguard."
                    )
                source = "manual"
                if commission is None:
                    rule = _matching_rule(business, network, tx_type, amount)
                    commission, source = (rule.calculate(amount), "rule") if rule else (_ZERO, "none")
                if max(commission, charges) > Decimal("99999999.99"):
                    raise _InputError("Commission or charges exceed the supported amount.")
                tx = MobileMoneyTransaction.objects.create(
                    business=business,
                    request_id=key,
                    tx_type=tx_type,
                    network=network,
                    amount=amount,
                    cash_movement=cash_delta,
                    float_movement=float_delta,
                    commission=commission,
                    commission_source=source,
                    charges=charges,
                    created_by=request.user,
                    cash_after=current.cash + cash_delta if current.established else None,
                    float_after=current.float + float_delta if current.established else None,
                    created_at=now,
                    **details,
                )
            request.session[f"mm_provider_{business.pk}"] = network
            return redirect("mobilemoney:receipt", pk=tx.pk)
        except Exception as exc:
            _error(request, exc, "transaction", business)
    default_type = request.POST.get("tx_type") or default_type
    return _page(
        request,
        "transactions",
        {
            "request_id": request.POST.get("request_id") or uuid4(),
            "chosen_provider": request.POST.get("network") or prior_provider,
            "chosen_type": default_type if default_type in MobileMoneyTxType.values else "cash_in",
            "primary_types": [(k.value, k.label) for k in PROVIDER_TYPES],
            "secondary_types": [(k, v) for k, v in MobileMoneyTxType.choices if k not in PROVIDER_TYPES],
            "movements": TX_MOVEMENTS,
            "quick_amounts": (5000, 10000, 20000, 50000, 100000),
            "transactions": MobileMoneyTransaction.objects.filter(business=business).order_by(
                "-created_at", "-pk"
            )[:60],
            "closed": MobileMoneyReconciliation.objects.filter(
                business=business, date=timezone.localdate()
            ).exists(),
        },
    )


@_access
def receipt(request, pk):
    tx = get_object_or_404(MobileMoneyTransaction, business=get_active_business(request), pk=pk)
    return _page(request, "receipt", {"tx": tx})


# ── CREDITS / DEBTS ───────────────────────────────────────────────────────────


@_access
def credits(request):
    business = get_active_business(request)
    today = timezone.localdate()

    if request.method == "POST":
        action = request.POST.get("action", "create")

        if action == "create":
            try:
                credit_type = _choice(
                    request, "credit_type", CreditType.choices, CreditType.CUSTOMER_CREDIT, "type"
                )
                customer_name = request.POST.get("customer_name", "").strip()
                customer_phone = request.POST.get("customer_phone", "").strip()
                amount_credited = _money(request, "amount_credited", "Amount")
                due_date_str = request.POST.get("due_date", "").strip()
                reason = request.POST.get("reason", "").strip()
                notes = request.POST.get("notes", "").strip()

                if not customer_name:
                    messages.error(request, "Name is required.")
                    return redirect("mobilemoney:credits")
                if amount_credited <= 0:
                    messages.error(request, "Amount must be greater than 0.")
                    return redirect("mobilemoney:credits")

                due_date = None
                if due_date_str:
                    try:
                        due_date = dt_date.fromisoformat(due_date_str)
                    except ValueError:
                        raise _InputError("Enter the due date as a date.")

                with db_transaction.atomic():
                    _lock(business)
                    _store_once(
                        MobileMoneyCredit,
                        business,
                        _key(request),
                        dict(
                            credit_type=credit_type,
                            customer_name=customer_name,
                            customer_phone=customer_phone,
                            amount_credited=amount_credited,
                            due_date=due_date,
                            reason=reason,
                            notes=notes,
                            created_by=request.user,
                        ),
                    )
                type_label = "Credit" if credit_type == CreditType.CUSTOMER_CREDIT else "Debt"
                messages.success(
                    request, f"{type_label} recorded for {customer_name}: MWK {amount_credited:,.0f}"
                )
            except _InputError as exc:
                messages.error(request, str(exc))
            except Exception:
                logger.exception("mobilemoney: recording a credit failed (business=%s)", business.pk)
                messages.error(request, _SAVE_FAILED)
        return redirect("mobilemoney:credits")

    open_statuses = [
        MobileMoneyCredit.STATUS_PENDING,
        MobileMoneyCredit.STATUS_PARTIAL,
        MobileMoneyCredit.STATUS_OVERDUE,
    ]
    customer_credits = MobileMoneyCredit.objects.filter(
        business=business, credit_type=CreditType.CUSTOMER_CREDIT
    ).order_by("-created_at")
    agent_debts = MobileMoneyCredit.objects.filter(
        business=business, credit_type=CreditType.AGENT_DEBT
    ).order_by("-created_at")

    credits_summary = customer_credits.filter(status__in=open_statuses).aggregate(
        total=Coalesce(Sum("amount_credited") - Sum("amount_repaid"), Value(0), output_field=_DEC)
    )
    debts_summary = agent_debts.filter(status__in=open_statuses).aggregate(
        total=Coalesce(Sum("amount_credited") - Sum("amount_repaid"), Value(0), output_field=_DEC)
    )
    overdue_credits = customer_credits.filter(due_date__lt=today).exclude(
        status=MobileMoneyCredit.STATUS_PAID
    )
    overdue_debts = agent_debts.filter(due_date__lt=today).exclude(status=MobileMoneyCredit.STATUS_PAID)

    ctx = {
        "business": business,
        "active_tab": "credits",
        "today": today,
        "customer_credits": customer_credits.prefetch_related("repayments"),
        "agent_debts": agent_debts.prefetch_related("repayments"),
        "credits_outstanding": Decimal(str(credits_summary["total"] or 0)),
        "debts_outstanding": Decimal(str(debts_summary["total"] or 0)),
        "overdue_credits": overdue_credits,
        "overdue_debts": overdue_debts,
        "credit_type_choices": CreditType.choices,
    }
    return _page(request, "credits", ctx)


@_access
def credit_repayment(request, credit_id):
    """Record a repayment against an existing credit/debt."""
    business = get_active_business(request)
    credit = get_object_or_404(MobileMoneyCredit, pk=credit_id, business=business)

    if request.method == "POST":
        try:
            amount = _money(request, "amount", "Repayment amount")
            if amount <= 0:
                messages.error(request, "Repayment amount must be greater than 0.")
                return redirect("mobilemoney:credits")
            with db_transaction.atomic():
                # Lock the row: two quick taps (or two staff) must not both add to the balance.
                credit = MobileMoneyCredit.objects.select_for_update().get(pk=credit.pk, business=business)
                key = _key(request)
                if MobileMoneyRepayment.objects.filter(credit=credit, request_id=key).exists():
                    messages.info(request, "This repayment was already recorded.")
                    return redirect("mobilemoney:credits")
                outstanding = credit.amount_credited - credit.amount_repaid
                if outstanding <= 0:
                    messages.error(
                        request, f"{credit.customer_name} has already paid in full. Nothing was recorded."
                    )
                    return redirect("mobilemoney:credits")
                recorded = min(amount, outstanding)
                MobileMoneyRepayment.objects.create(
                    credit=credit, request_id=key, amount=recorded, created_by=request.user
                )
                credit.amount_repaid += recorded
                credit.update_status()
                credit.save()
            note = (
                f" Only MWK {recorded:,.0f} was owed, so the extra MWK {amount - recorded:,.0f} "
                f"was not recorded."
                if recorded < amount
                else ""
            )
            messages.success(
                request,
                f"Repayment of MWK {recorded:,.0f} recorded for {credit.customer_name}. "
                f"Balance remaining: MWK {credit.balance:,.0f}.{note}",
            )
        except _InputError as exc:
            messages.error(request, str(exc))
        except Exception:
            logger.exception("mobilemoney: recording a repayment failed (credit=%s)", credit.pk)
            messages.error(request, _SAVE_FAILED)
    return redirect("mobilemoney:credits")


# ── COMMISSIONS ───────────────────────────────────────────────────────────────


@_access
def commissions(request):
    business = get_active_business(request)
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    if request.method == "POST":
        if not request.mm_manager:
            raise PermissionDenied
        action = request.POST.get("action", "")
        if action in ("add_rule", "edit_rule"):
            try:
                network = _choice(request, "network", MobileMoneyNetwork.choices, "airtel", "network")
                tx_type = _choice(
                    request, "tx_type", MobileMoneyTxType.choices, "cash_in", "transaction type"
                )
                rule_type = _choice(
                    request,
                    "rule_type",
                    CommissionRule._meta.get_field("rule_type").choices,
                    "percentage",
                    "rule type",
                )
                fixed_amount = _money(request, "fixed_amount", "Fixed amount")
                # Stored as a fraction: 0.0150 is 1.5%.
                percentage_rate = _money(request, "percentage_rate", "Percentage rate", places="0.0001")
                if percentage_rate > 1:
                    raise _InputError("Enter the rate as a fraction: 0.0150 means 1.5%.")
                min_amount = _money(request, "min_amount", "Minimum amount")
                max_amount = _money(request, "max_amount", "Maximum amount", allow_blank=False)
                if max_amount is not None and max_amount < min_amount:
                    raise _InputError("Maximum amount must be more than the minimum.")

                if fixed_amount > Decimal("99999999.99"):
                    raise _InputError("Fixed amount is too large.")
                rule_values = dict(
                    network=network,
                    tx_type=tx_type,
                    rule_type=rule_type,
                    fixed_amount=fixed_amount,
                    percentage_rate=percentage_rate,
                    min_amount=min_amount,
                    max_amount=max_amount,
                )
                with db_transaction.atomic():
                    _lock(business)
                    if action == "edit_rule":
                        rule_id = request.POST.get("rule_id", "")
                        if not rule_id.isdigit() or not CommissionRule.objects.filter(
                            business=business, pk=rule_id, is_active=True
                        ).update(is_active=False):
                            raise _InputError("This rule is no longer active.")
                    CommissionRule.objects.create(business=business, **rule_values)
                messages.success(request, "Commission rule saved.")
            except _InputError as exc:
                messages.error(request, str(exc))
            except Exception:
                logger.exception("mobilemoney: adding a commission rule failed (business=%s)", business.pk)
                messages.error(request, _SAVE_FAILED)
        elif action == "deactivate_rule":
            rule_id = request.POST.get("rule_id")
            try:
                if not str(rule_id or "").isdigit():
                    raise CommissionRule.DoesNotExist
                rule = CommissionRule.objects.get(pk=rule_id, business=business)
                rule.is_active = False
                rule.save(update_fields=["is_active"])
                messages.success(request, "Commission rule deactivated.")
            except CommissionRule.DoesNotExist:
                messages.error(request, "Rule not found.")
        return redirect("mobilemoney:commissions")

    all_txns = MobileMoneyTransaction.objects.filter(business=business)

    # Period summaries
    def _period_commission(qs):
        return Decimal(
            str(qs.aggregate(t=Coalesce(Sum("commission"), Value(0), output_field=_DEC))["t"] or 0)
        )

    today_comm = _period_commission(all_txns.filter(created_at__date=today))
    week_comm = _period_commission(all_txns.filter(created_at__date__range=(week_start, today)))
    month_comm = _period_commission(all_txns.filter(created_at__date__range=(month_start, today)))
    all_time_comm = _period_commission(all_txns)

    # Provider breakdown (month)
    month_qs = all_txns.filter(created_at__date__range=(month_start, today))
    airtel_month = _period_commission(month_qs.filter(network=MobileMoneyNetwork.AIRTEL))
    tnm_month = _period_commission(month_qs.filter(network=MobileMoneyNetwork.TNM))

    # TX type breakdown (month)
    tx_breakdown = (
        month_qs.values("tx_type")
        .annotate(total_comm=Coalesce(Sum("commission"), Value(0), output_field=_DEC), count=Count("id"))
        .order_by("-total_comm")
    )
    tx_label_map = dict(MobileMoneyTxType.choices)
    for row in tx_breakdown:
        row["tx_label"] = tx_label_map.get(row["tx_type"], row["tx_type"])

    # Active commission rules
    rules = CommissionRule.objects.filter(business=business).order_by("network", "tx_type", "min_amount")

    trend_start = today - timedelta(days=29)
    daily = dict(
        all_txns.filter(created_at__date__range=(trend_start, today))
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(earned=Sum("commission"))
        .values_list("day", "earned")
    )
    days = [trend_start + timedelta(days=i) for i in range(30)]
    prefs = _prefs(business)
    sources = dict(MobileMoneyTransaction._meta.get_field("commission_source").choices)
    source_rows = (
        month_qs.values("commission_source").annotate(earned=Sum("commission")).order_by("commission_source")
    )
    selected_rule = None
    edit_id = request.GET.get("edit", "")
    if request.mm_manager and edit_id.isdigit():
        selected_rule = get_object_or_404(CommissionRule, business=business, pk=edit_id, is_active=True)

    ctx = {
        "business": business,
        "active_tab": "commissions",
        "today": today,
        "today_commission": today_comm,
        "week_commission": week_comm,
        "month_commission": month_comm,
        "periods": [
            dict(label="Today", value=today_comm, goal=prefs.daily_goal),
            dict(label="This week", value=week_comm),
            dict(label="This month", value=month_comm, goal=prefs.monthly_goal),
            dict(label="All time", value=all_time_comm),
        ],
        "edit_rule": selected_rule,
        "has_trend": bool(daily),
        "trend": {
            "labels": [day.isoformat() for day in days],
            "amounts": [str(daily.get(day, 0)) for day in days],
        },
        "trend_rows": sorted(daily.items(), reverse=True),
        "sources": [(sources[row["commission_source"]], row["earned"]) for row in source_rows],
        "providers": [
            (dict(MobileMoneyNetwork.choices)[r["network"]], r["earned"])
            for r in month_qs.values("network").annotate(earned=Sum("commission")).order_by("-earned")
        ],
        "all_time_commission": all_time_comm,
        "airtel_month_commission": airtel_month,
        "tnm_month_commission": tnm_month,
        "tx_breakdown": list(tx_breakdown),
        "commission_rules": rules,
        "networks": MobileMoneyNetwork.choices,
        "tx_types": MobileMoneyTxType.choices,
        "rule_types": CommissionRuleType.choices,
    }
    return _page(request, "commissions", ctx)


@_access
def reconciliation(request):
    business = get_active_business(request)
    today = timezone.localdate()
    selected = today
    last = MobileMoneyReconciliation.objects.filter(business=business).first()
    try:
        selected = dt_date.fromisoformat(
            (request.POST if request.method == "POST" else request.GET).get("date") or str(today)
        )
        if selected > today:
            raise _InputError("You cannot reconcile a day that has not happened yet.")
        if request.method == "POST":
            with db_transaction.atomic():
                _lock(business)
                if MobileMoneyReconciliation.objects.filter(business=business, date__gte=selected).exists():
                    raise _InputError(
                        "This day, or a later day, is already closed. The original count is preserved."
                    )
                if MobileMoneyOpening.objects.filter(business=business, date__gt=selected).exists():
                    raise _InputError("Choose a day on or after the opening balance.")
                beginning = day_open(business, selected)
                if beginning.established:
                    opening_cash, opening_float = beginning.cash, beginning.float
                else:
                    if not request.mm_manager:
                        raise _InputError("Ask a manager to establish opening balances first.")
                    opening_cash = _required_money(request, "opening_cash", "Opening cash")
                    opening_float = _required_money(request, "opening_float", "Opening float")
                actual_cash = _required_money(request, "actual_closing_cash", "Cash counted")
                wallets = _wallet_counts(request)
                counted_float = _money(
                    request, "actual_closing_float", "Counted electronic float", allow_blank=False
                )
                expected_wallets = None
                if wallets:
                    expected_wallets = position(business, selected).wallets
                    total = wallet_total(wallets)
                    if counted_float is not None and counted_float != total:
                        raise _InputError("The provider counts must add up to the counted electronic float.")
                    counted_float = total
                day = day_summary(business, selected)
                statement = request.POST.get("statement_entry_count", "").strip()
                if statement and (not statement.isascii() or not statement.isdigit() or len(statement) > 9):
                    raise _InputError(
                        "Enter the provider statement count as a whole number from 0 to 999999999."
                    )
                record = MobileMoneyReconciliation(
                    business=business,
                    date=selected,
                    opening_cash=opening_cash,
                    opening_float=opening_float,
                    total_cash_in=day["cash_in"],
                    total_cash_out=day["cash_out"],
                    total_float_in=day["float_in"],
                    total_float_out=day["float_out"],
                    total_commissions=day["commissions"],
                    actual_closing_cash=actual_cash,
                    actual_closing_float=counted_float,
                    counted_wallets=wallets,
                    expected_wallets=(
                        {key: str(value) for key, value in expected_wallets.items()}
                        if expected_wallets is not None else None
                    ),
                    recorded_entry_count=day["provider_count"],
                    statement_entry_count=int(statement) if statement else None,
                    notes=request.POST.get("notes", "").strip(),
                    created_by=request.user,
                )
                # Preflight legacy column limits, including the derived closing amounts.
                expected_cash = opening_cash + day["cash_in"] - day["cash_out"]
                for value in (
                    opening_cash,
                    opening_float,
                    expected_cash,
                    actual_cash - expected_cash,
                    day["cash_in"],
                    day["cash_out"],
                    day["float_in"],
                    day["float_out"],
                ):
                    if abs(value) > _MAX_MONEY:
                        raise _InputError("This count exceeds the supported closing amount.")
                if day["commissions"] > Decimal("99999999.99"):
                    raise _InputError("Today's commissions exceed the supported closing amount.")
                record.save(force_insert=True)
            messages.success(request, "Day closed. Your count and any differences have been saved.")
            return redirect("mobilemoney:reconciliation")
    except ValueError as exc:
        messages.error(
            request, str(exc) if isinstance(exc, _InputError) else "Enter the reconciliation date as a date."
        )
        if selected > today:
            selected = today
    except Exception as exc:
        _error(request, exc, "daily close", business)
    beginning = day_open(business, selected)
    day = day_summary(business, selected)
    locked = bool(last and last.date >= selected)
    expected_wallets = position(business, selected).wallets if beginning.wallets and not locked else None
    return _page(
        request,
        "reconciliation",
        {
            "today": today,
            "selected": selected,
            "opening": beginning,
            "day": day,
            "latest_recon": last,
            "locked": locked,
            "expected_wallets": expected_wallets,
            "can_close": beginning.established or request.mm_manager,
            "expected_cash": beginning.cash + day["cash_in"] - day["cash_out"],
            "expected_float": beginning.float + day["float_in"] - day["float_out"],
            "movements": {
                "cash": str(day["cash_in"] - day["cash_out"]),
                "float": str(day["float_in"] - day["float_out"]),
            },
            "day_transactions": MobileMoneyTransaction.objects.filter(
                business=business, created_at__date=selected
            ),
            "reconciliations": MobileMoneyReconciliation.objects.filter(business=business).order_by("-date")[
                :30
            ],
        },
    )


# ── AGENT SETTLEMENTS ─────────────────────────────────────────────────────────


@_access
def settlements(request):
    business = get_active_business(request)

    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "create":
            try:
                settlement_type = _choice(
                    request,
                    "settlement_type",
                    AgentSettlementType.choices,
                    AgentSettlementType.BORROWED_FLOAT,
                    "settlement type",
                )
                agent_name = request.POST.get("agent_name", "").strip()
                agent_phone = request.POST.get("agent_phone", "").strip()
                amount = _money(request, "amount", "Amount")
                direction = _choice(
                    request,
                    "direction",
                    AgentSettlement.DIRECTION_CHOICES,
                    AgentSettlement.DIRECTION_RECEIVED,
                    "direction",
                )
                notes = request.POST.get("notes", "").strip()

                if not agent_name:
                    messages.error(request, "Agent name is required.")
                    return redirect("mobilemoney:settlements")
                if amount <= 0:
                    messages.error(request, "Amount must be greater than 0.")
                    return redirect("mobilemoney:settlements")

                with db_transaction.atomic():
                    _lock(business)
                    _store_once(
                        AgentSettlement,
                        business,
                        _key(request),
                        dict(
                            settlement_type=settlement_type,
                            agent_name=agent_name,
                            agent_phone=agent_phone,
                            amount=amount,
                            direction=direction,
                            notes=notes,
                            created_by=request.user,
                        ),
                    )
                type_label = dict(AgentSettlementType.choices).get(settlement_type, settlement_type)
                messages.success(request, f"{type_label} with {agent_name}: MWK {amount:,.0f} recorded.")
            except _InputError as exc:
                messages.error(request, str(exc))
            except Exception:
                logger.exception("mobilemoney: recording a settlement failed (business=%s)", business.pk)
                messages.error(request, _SAVE_FAILED)

        elif action == "mark_settled":
            settlement_id = str(request.POST.get("settlement_id") or "")
            s = (
                AgentSettlement.objects.filter(pk=settlement_id, business=business).first()
                if settlement_id.isdigit()
                else None
            )
            if s is None:
                messages.error(request, "Settlement not found.")
            # Only an open settlement changes: a second tap never moves its settled date.
            elif AgentSettlement.objects.filter(business=business, pk=s.pk, is_settled=False).update(
                is_settled=True, settled_at=timezone.now(), settled_by=request.user
            ):
                messages.success(request, f"Settlement with {s.agent_name} marked as settled.")
            else:
                messages.info(request, f"Settlement with {s.agent_name} was already settled.")
        return redirect("mobilemoney:settlements")

    all_settlements = AgentSettlement.objects.filter(business=business).order_by("-created_at")
    pending = all_settlements.filter(is_settled=False)
    settled = all_settlements.filter(is_settled=True)[:20]

    # How much do we owe vs how much are we owed
    pending_we_owe = _ZERO
    pending_owed_us = _ZERO
    for s in pending:
        impact = s.balance_impact
        if impact < 0:
            pending_we_owe += abs(impact)
        else:
            pending_owed_us += impact

    ctx = {
        "business": business,
        "active_tab": "settlements",
        "pending_settlements": pending,
        "settled_settlements": settled,
        "pending_we_owe": pending_we_owe,
        "pending_owed_us": pending_owed_us,
        "settlement_types": AgentSettlementType.choices,
        "direction_choices": AgentSettlement.DIRECTION_CHOICES,
    }
    return _page(request, "settlements", ctx)
