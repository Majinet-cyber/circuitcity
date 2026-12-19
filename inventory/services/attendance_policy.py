"""Time-away policy: propose, explain, decide. Nothing here changes pay except `approve`, which a
manager (never the person concerned) has to do, under a policy that names its written basis.

Only minutes that GPS readings actually covered count. Breaks, off-site work, unseen periods, tapped
(unverified) events, open shifts and corrected records are never eligible."""
from __future__ import annotations

import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from inventory.models_attendance import AttendanceAdjustment as Adj
from inventory.models_attendance import AttendanceAdjustmentEvent, AttendancePolicy, TimeLog
from inventory.services import attendance as A

log_ = logging.getLogger(__name__)
CENT = Decimal("0.01")
COUNTED = (Adj.PROPOSED, Adj.DISPUTED, Adj.APPROVED)  # statuses that use up a daily limit


class PolicyError(ValueError):
    """Shown to the person as written."""


def enabled() -> bool:
    return bool(getattr(settings, "EMAJINET_TIME_POLICY", False))


def can_decide(user, biz_id) -> bool:
    """Managers of this business and its owner. Platform staff do not decide anyone's pay."""
    from tenants.models import Business, Membership

    if not user.is_authenticated:
        return False
    return (Membership.objects.filter(user=user, business_id=biz_id, status="ACTIVE", role="MANAGER").exists()
            or Business.objects.filter(pk=biz_id, created_by=user).exists())


# ---------------------------------------------------------------- policy versions
def latest(location):
    return AttendancePolicy.objects.filter(location=location).order_by("-version").first()


def policy_at(location_id, when):
    """The version in force when the incident started."""
    p = (AttendancePolicy.objects.filter(location_id=location_id, effective_at__lte=when)
         .order_by("-version").first())
    return p if p and p.enabled else None


def _money(value, label):
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise PolicyError(f"Enter {label} as a number.")
    if not d.is_finite() or d <= 0:
        raise PolicyError(f"{label[0].upper()}{label[1:]} must be more than zero.")
    if d > Decimal("10000000"):
        raise PolicyError(f"{label[0].upper()}{label[1:]} is too large.")
    return d.quantize(CENT, ROUND_HALF_UP)


def save_policy(location, *, user, on, grace=5, method=AttendancePolicy.FLAG, rate=None, max_per_day=None,
                authority="", exempt=()):
    """Adds a version that applies from now on. Earlier incidents keep the rule they happened under."""
    from inventory.models import Location
    from tenants.models import Membership

    try:
        grace = int(grace)
    except (TypeError, ValueError):
        raise PolicyError("Choose how many minutes are allowed.")
    if not 0 <= grace <= 240:
        raise PolicyError("Allowed minutes must be between 0 and 240.")
    if method not in dict(AttendancePolicy.METHODS):
        raise PolicyError("Choose what happens after the allowed minutes.")
    authority = (authority or "").strip()[:2000]
    if method == AttendancePolicy.FLAG:
        rate = max_per_day = None
    rate, cap = _money(rate, "the amount per minute"), _money(max_per_day, "the daily limit")
    if on and method == AttendancePolicy.PER_MINUTE:
        if not rate:
            raise PolicyError("Enter the amount per minute.")
        if not cap:
            raise PolicyError("Enter the most that can be proposed in one day.")
        if len(authority) < 15:
            raise PolicyError("Write the basis for deducting pay, such as the contract clause staff have signed.")
    staff = set(Membership.objects.filter(business_id=location.business_id).values_list("user_id", flat=True))
    exempt = sorted({int(x) for x in exempt if str(x).isdigit()} & staff)
    with transaction.atomic():
        Location.objects.select_for_update().get(pk=location.pk)
        prev = latest(location)
        return AttendancePolicy.objects.create(
            business_id=location.business_id, location=location, version=(prev.version + 1 if prev else 1),
            enabled=bool(on), grace_minutes=grace, method=method, rate_per_minute=rate, max_per_day=cap,
            exempt_user_ids=exempt, authority=authority, effective_at=timezone.now(), created_by=user)


# ---------------------------------------------------------------- incidents
def incidents(events, now=None):
    """Closed, GPS-confirmed times away: [(away_log, return_log, confirmed_minutes)]."""
    out = []
    for shift in A.split_shifts(events, now or timezone.now()):
        away = None
        for ev in shift.events:
            if ev.kind == "AWAY":
                away = ev
            elif away is not None:
                if (ev.kind == "RETURN" and ev.verified and ev.source == "auto"
                        and away.verified and away.source == "auto" and away.confirmed_secs):
                    span = max(0, int((ev.ts - away.ts).total_seconds()))
                    out.append((away, ev, min(away.confirmed_secs, span) // 60))
                away = None
    return out


def sync(biz_id, start, end, user_id=None) -> int:
    """Propose one adjustment per eligible incident that started in [start, end). Safe to repeat."""
    if not enabled():
        return 0
    pad = timedelta(hours=A.LOOKBACK_HOURS)
    evs = (TimeLog.objects.filter(business_id=biz_id, ts__gte=start - pad, ts__lt=end + pad)
           .order_by("user_id", "ts", "id"))
    if user_id:
        evs = evs.filter(user_id=user_id)
    by_user: dict = {}
    for ev in evs:
        by_user.setdefault(ev.user_id, []).append(ev)
    made = 0
    for uid, logs in by_user.items():
        for away, back, minutes in incidents(logs):
            if not (start <= away.ts < end):
                continue
            p = policy_at(away.location_id, away.ts)
            if p is None or uid in (p.exempt_user_ids or []) or minutes <= p.grace_minutes:
                continue
            if Adj.objects.filter(away_log=away).exists():
                continue
            try:
                with transaction.atomic():
                    # Serialise on the policy row so the daily limit sees every other proposal.
                    AttendancePolicy.objects.select_for_update().get(pk=p.pk)
                    eligible = minutes - p.grace_minutes
                    adj = Adj.objects.create(
                        business_id=biz_id, user_id=uid, location_id=away.location_id, policy=p, away_log=away,
                        started_at=away.ts, ended_at=back.ts, confirmed_minutes=minutes,
                        grace_minutes=p.grace_minutes, eligible_minutes=eligible,
                        amount=_amount(p, uid, away.ts, eligible))
                    _event(adj, None, "proposed", f"{minutes} min confirmed away, {p.grace_minutes} allowed, "
                                                  f"{eligible} to review (policy version {p.version})")
                    transaction.on_commit(lambda a=adj: _notify_person(a))
                    made += 1
            except IntegrityError:
                pass  # another request proposed the same incident first
    return made


def _amount(p, user_id, when, eligible):
    if p.method != AttendancePolicy.PER_MINUTE or not p.rate_per_minute:
        return None
    day = timezone.localtime(when).replace(hour=0, minute=0, second=0, microsecond=0)
    used = (Adj.objects.filter(business_id=p.business_id, user_id=user_id, status__in=COUNTED,
                               started_at__gte=day, started_at__lt=day + timedelta(days=1))
            .aggregate(s=Sum("amount"))["s"] or Decimal("0"))
    due = (p.rate_per_minute * eligible).quantize(CENT, ROUND_HALF_UP)
    return min(due, max(Decimal("0"), p.max_per_day - used)) if p.max_per_day else due


def _event(adj, actor, action, note=""):
    AttendanceAdjustmentEvent.objects.create(adjustment=adj, actor=actor, action=action, note=(note or "")[:2000])


def _notify_person(adj):
    """The person is told first-hand, and can explain."""
    try:
        from notifications.models import Notification

        when = timezone.localtime(adj.started_at)
        Notification.objects.create(
            user_id=adj.user_id, business_id=adj.business_id, category="general", audience="AGENT", level="info",
            message=f"Time away on {when:%d %b} at {when:%H:%M} was noted for review. You can explain it in Time Logs.",
            meta={"kind": "attendance_adjustment", "adjustment_id": adj.id})
    except Exception:
        log_.exception("attendance: could not notify about adjustment %s", adj.id)


# ---------------------------------------------------------------- decisions
def _locked(adj_id, biz_id):
    return Adj.objects.select_for_update().get(pk=adj_id, business_id=biz_id)


def explain(adj_id, biz_id, *, user, text):
    text = (text or "").strip()[:2000]
    if not text:
        raise PolicyError("Write what happened.")
    with transaction.atomic():
        adj = _locked(adj_id, biz_id)
        if adj.user_id != user.id:
            raise PolicyError("Only the person concerned can explain this.")
        if adj.status not in (Adj.PROPOSED, Adj.DISPUTED, Adj.APPROVED):
            raise PolicyError("This has already been closed.")
        adj.explanation = text
        if adj.status == Adj.PROPOSED:
            adj.status = Adj.DISPUTED
        adj.save(update_fields=["explanation", "status"])
        _event(adj, user, "explained", text)
        return adj


def _check_decider(adj, user, biz_id):
    if not can_decide(user, biz_id):
        raise PolicyError("Only a manager can decide this.")
    if adj.user_id == user.id:
        raise PolicyError("Someone else has to decide this one, because it is about you.")


def waive(adj_id, biz_id, *, user, note=""):
    with transaction.atomic():
        adj = _locked(adj_id, biz_id)
        _check_decider(adj, user, biz_id)
        if adj.status == Adj.WAIVED:
            return adj
        if adj.status not in (Adj.PROPOSED, Adj.DISPUTED):
            raise PolicyError("This has already been decided.")
        adj.status, adj.decided_by, adj.decided_at = Adj.WAIVED, user, timezone.now()
        adj.save(update_fields=["status", "decided_by", "decided_at"])
        _event(adj, user, "waived", note)
        return adj


def _payroll_date(adj):
    """The incident's own day, or the first day of the next month whose payslip is not made yet."""
    from wallet.models import Payslip

    d = timezone.localtime(adj.started_at).date()
    while Payslip.objects.filter(agent_id=adj.user_id, year=d.year, month=d.month).exists():
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return d


def approve(adj_id, biz_id, *, user, note=""):
    """The only place attendance can reduce pay. One approval, one wallet entry, however often it is sent."""
    from wallet.models import Ledger, TxnType, WalletTransaction

    with transaction.atomic():
        adj = _locked(adj_id, biz_id)
        _check_decider(adj, user, biz_id)
        if adj.status == Adj.APPROVED:
            return adj
        if adj.status not in (Adj.PROPOSED, Adj.DISPUTED):
            raise PolicyError("This has already been decided.")
        if not adj.amount or adj.policy.method != AttendancePolicy.PER_MINUTE or not adj.policy.authority.strip():
            raise PolicyError("This is for review only. There is no amount to approve.")
        if adj.status == Adj.DISPUTED and not (note or "").strip():
            raise PolicyError("They explained this. Write why you are approving it anyway.")
        when = timezone.localtime(adj.started_at)
        adj.wallet_txn = WalletTransaction.objects.create(
            ledger=Ledger.AGENT, agent_id=adj.user_id, business_id=adj.business_id, type=TxnType.PENALTY,
            amount=-adj.amount, reference=f"ATT-ADJ-{adj.id}", effective_date=_payroll_date(adj), created_by=user,
            note=f"Time away {when:%d %b %Y %H:%M}, {adj.eligible_minutes} min (approved)",
            meta={"attendance_adjustment_id": adj.id, "policy_version": adj.policy.version})
        adj.status, adj.decided_by, adj.decided_at = Adj.APPROVED, user, timezone.now()
        adj.save(update_fields=["status", "decided_by", "decided_at", "wallet_txn"])
        _event(adj, user, "approved", note)
        return adj


def reverse(adj_id, biz_id, *, user, note=""):
    """Give the money back with a second entry. The original stays in the record."""
    from wallet.models import Ledger, Payslip, TxnType, WalletTransaction

    if not (note or "").strip():
        raise PolicyError("Write why this is being reversed.")
    with transaction.atomic():
        adj = _locked(adj_id, biz_id)
        _check_decider(adj, user, biz_id)
        if adj.status == Adj.REVERSED:
            return adj
        if adj.status != Adj.APPROVED or adj.wallet_txn_id is None:
            raise PolicyError("Only an approved deduction can be reversed.")
        orig = adj.wallet_txn
        paid = Payslip.objects.filter(agent_id=adj.user_id, year=orig.effective_date.year,
                                      month=orig.effective_date.month).exists()
        # No payslip yet: the two entries cancel out in that month. Otherwise it is paid back in the next open month.
        adj.reversal_txn = WalletTransaction.objects.create(
            ledger=Ledger.AGENT, agent_id=adj.user_id, business_id=adj.business_id,
            type=TxnType.BONUS if paid else TxnType.PENALTY, amount=-orig.amount,
            reference=f"ATT-ADJ-{adj.id}-REV", effective_date=_payroll_date(adj) if paid else orig.effective_date,
            created_by=user, note=f"Time-away deduction returned ({orig.reference})",
            meta={"attendance_adjustment_id": adj.id, "reverses": orig.id})
        adj.status, adj.decided_by, adj.decided_at = Adj.REVERSED, user, timezone.now()
        adj.save(update_fields=["status", "decided_by", "decided_at", "reversal_txn"])
        _event(adj, user, "reversed", note)
        return adj


def record_corrected(biz_id, user_id, times, *, user) -> None:
    """A manager changed an event: open proposals touching the old or new time no longer stand."""
    edge = timedelta(minutes=1)
    with transaction.atomic():
        rows = (Adj.objects.select_for_update()
                .filter(business_id=biz_id, user_id=user_id, started_at__lte=max(times) + edge,
                        ended_at__gte=min(times) - edge))
        for adj in rows:
            if adj.status in (Adj.PROPOSED, Adj.DISPUTED):
                adj.status = Adj.VOID
                adj.save(update_fields=["status"])
                _event(adj, user, "void", "The time record was corrected")
            elif adj.status == Adj.APPROVED:
                _event(adj, user, "evidence", "The time record was corrected after approval. Check whether to reverse.")
