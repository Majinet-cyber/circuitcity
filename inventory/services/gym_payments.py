"""
Gym membership payments.

* Plans are defined by each gym (GymPlan: name, days, price). Paying for a
  plan grants plan.duration_days x periods; an active membership is extended
  from its current end date, a lapsed one starts on the chosen date.
* Without a plan, the existing pro-rata rule applies: days are proportional
  to the amount paid against the member's monthly fee.
* Revenue is the membership (+ trainer fee) sold, once. What is not paid now
  becomes the member's balance (credit), not cash; a later balance payment
  moves receivable to cash and is never revenue again.
* Money goes through wallet.payment_allocation: cash / bank / Airtel /
  Mpamba reach Cash & Bank once (gym payments never reached it before).
* receipt_ref makes a double-submitted payment a no-op.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

CENT = Decimal("0.01")
SALE_METHOD = {"cash": "cash", "bank": "bank", "airtel_money": "mobile_money", "mpamba": "mobile_money",
               "credit": "cash"}


def _money(v, label="amount") -> Decimal:
    try:
        d = Decimal(str(v if v not in (None, "") else "0").replace(",", ""))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"Enter a valid {label}.")
    if d < 0:
        raise ValidationError(f"The {label} cannot be negative.")
    return d.quantize(CENT)


def member_outstanding(member) -> Decimal:
    """Credit given on this member's memberships minus balance payments."""
    from inventory.models_verticals import GymBalancePayment, GymPayment
    from wallet.models import SalePayment

    refs = [f"gym:receipt:{r}" for r in GymPayment.objects.filter(member=member).exclude(receipt_ref="")
            .values_list("receipt_ref", flat=True)]
    credit = SalePayment.objects.filter(business=member.business, reference__in=refs, method="credit",
                                        is_reversed=False).aggregate(t=Sum("amount"))["t"] or Decimal("0")
    paid = GymBalancePayment.objects.filter(member=member, is_reversed=False).aggregate(t=Sum("amount"))["t"] \
        or Decimal("0")
    return max(Decimal("0.00"), (credit - paid).quantize(CENT))


@transaction.atomic
def record_membership(*, business, user, member_id, plan_id=None, periods=1, membership_amount=None,
                      trainer=None, trainer_fee="0", payments: Optional[Dict] = None, payment_method: str = "cash",
                      start_date=None, receipt_ref: str = "", notes: str = "", paid_on=None) -> Dict:
    """paid_on: the payment date when recording a past payment (defaults to today)."""
    from inventory.models_verticals import GymMember, GymMemberStatus, GymPayment, GymPlan, GymWalletEntry
    from inventory.utils_gym import calculate_membership_period
    from wallet import payment_allocation as PA

    receipt_ref = (receipt_ref or "").strip()[:40] or uuid.uuid4().hex[:10].upper()
    done = GymPayment.objects.filter(member__business=business, receipt_ref=receipt_ref).first()
    if done:
        return {"ok": True, "duplicate": True, "payment": done, "receipt_ref": receipt_ref}

    member = GymMember.objects.select_for_update().filter(pk=member_id, business=business).first()
    if member is None:
        raise ValidationError("Member not found.")
    today = paid_on or timezone.localdate()
    trainer_fee = _money(trainer_fee, "trainer fee")
    if trainer_fee > 0 and trainer is None:
        raise ValidationError("Choose the trainer for the trainer fee.")

    plan = None
    if plan_id:
        plan = GymPlan.objects.filter(pk=plan_id, business=business, is_active=True).first()
        if plan is None:
            raise ValidationError("That membership plan is not available.")
        try:
            periods = int(periods or 1)
        except (TypeError, ValueError):
            raise ValidationError("Enter a whole number of periods.")
        if periods < 1:
            raise ValidationError("Periods must be at least 1.")
        membership = _money(membership_amount, "price") if membership_amount not in (None, "") else plan.price * periods
        days = plan.duration_days * periods
        start = member.membership_end + timedelta(days=1) if member.membership_end and member.membership_end >= today \
            else (start_date or today)
        end = start + timedelta(days=days - 1)
    else:
        membership = _money(membership_amount, "membership amount")
        if membership <= 0:
            raise ValidationError("Enter the membership amount or choose a plan.")
        start, end, days = calculate_membership_period(amount=membership, member=member, start_date=start_date,
                                                       today=today)

    due = (membership + trainer_fee).quantize(CENT)
    customer = dict(customer_name=member.name, customer_phone=member.phone or "")
    if payments:
        alloc = PA.validate(due, payments, **customer)
    else:
        method = {"mobile_money": "airtel_money", "tnm_mpamba": "mpamba"}.get(str(payment_method).lower(),
                                                                             str(payment_method).lower())
        alloc = PA.single(due, method if method in SALE_METHOD else "cash", **customer)

    payment = GymPayment.objects.create(
        member=member, plan=plan, receipt_ref=receipt_ref, membership_amount=membership, trainer=trainer,
        trainer_fee=trainer_fee, amount=due, payment_method=SALE_METHOD[alloc.primary_method],
        start_date=start, end_date=end, paid_by=user,
        notes=notes or (f"{plan.name} x{periods}" if plan else f"{days} days"),
    )
    member.last_payment_date = today
    member.membership_start, member.membership_end = start, end
    member.status = GymMemberStatus.ACTIVE
    fields = ["last_payment_date", "membership_start", "membership_end", "status"]
    if trainer is not None:
        member.trainer = trainer
        fields.append("trainer")
    member.save(update_fields=fields)

    PA.record(business, f"gym:receipt:{receipt_ref}", alloc, created_by=user, category="Gym membership")
    GymWalletEntry.objects.create(
        business=business, amount=due, entry_type="income", related_payment=payment, created_by=user,
        description=f"Membership {member.name} ({days} days)" + (" + trainer fee" if trainer_fee else ""))
    if trainer is not None and trainer_fee > 0 and getattr(trainer, "user", None):
        from wallet.models import Ledger, TxnType, WalletTransaction

        WalletTransaction.objects.get_or_create(
            reference=f"gym_payment_{payment.id}", defaults=dict(
                ledger=Ledger.AGENT, agent=trainer.user, type=TxnType.BONUS, amount=trainer_fee,
                note=f"Trainer fee from {member.name} (gym)", effective_date=today, created_by=user,
                business=business, meta={"kind": "gym_trainer_fee", "payment_id": payment.id}))
    return {"ok": True, "duplicate": False, "payment": payment, "receipt_ref": receipt_ref, "days": days,
            "due": due, "received": alloc.received, "credit": alloc.credit}


@transaction.atomic
def pay_balance(*, business, user, member_id, amount, method: str = "cash", receipt_ref: str = "",
                notes: str = "") -> Dict:
    from inventory.models_verticals import GymBalancePayment, GymMember
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction

    receipt_ref = (receipt_ref or "").strip()[:40] or f"GB-{uuid.uuid4().hex[:10].upper()}"
    done = GymBalancePayment.objects.filter(receipt_ref=receipt_ref, business=business).first()
    if done:
        return {"ok": True, "duplicate": True, "payment": done}
    member = GymMember.objects.select_for_update().filter(pk=member_id, business=business).first()
    if member is None:
        raise ValidationError("Member not found.")
    amount = _money(amount)
    if amount <= 0:
        raise ValidationError("Enter the amount received.")
    owed = member_outstanding(member)
    if amount > owed:
        raise ValidationError(f"{member.name} owes MWK {owed:,.0f}; MWK {amount:,.0f} is more than that.")
    cb_method = {"mobile_money": "airtel_money", "tnm_mpamba": "mpamba"}.get(method, method)
    if cb_method not in ("cash", "bank", "airtel_money", "mpamba"):
        raise ValidationError("Choose how the balance was paid.")
    bp = GymBalancePayment.objects.create(business=business, member=member, amount=amount, method=cb_method,
                                          receipt_ref=receipt_ref, received_by=user, notes=notes)
    record_cash_bank_transaction(
        business=business, amount=amount, direction=CashBankTransaction.Direction.CASH_IN,
        category="Membership balance payment", payment_method=cb_method,
        description=f"Balance payment from {member.name}"[:255], related_sale_reference=f"gym:balance:{bp.pk}",
        created_by=user)
    return {"ok": True, "duplicate": False, "payment": bp, "outstanding": owed - amount}


@transaction.atomic
def reverse_membership_payment(*, business, user, payment_id, reason: str = "") -> Dict:
    """Undo a membership payment: money reversed once, membership end date rolled back."""
    from inventory.models_verticals import GymPayment
    from wallet import payment_allocation as PA
    from wallet.business_memory import record_cash_bank_transaction
    from wallet.models import CashBankTransaction, SalePayment

    p = GymPayment.objects.select_for_update().filter(pk=payment_id, member__business=business,
                                                      is_deleted=False).select_related("member").first()
    if p is None:
        raise ValidationError("Payment not found or already removed.")
    if p.receipt_ref and SalePayment.objects.filter(business=business, reference=f"gym:receipt:{p.receipt_ref}",
                                                    is_reversed=False).exists():
        PA.reverse(business, f"gym:receipt:{p.receipt_ref}", created_by=user, reason=reason)
    else:
        for tx in CashBankTransaction.objects.filter(business=business, direction="cash_in",
                                                     related_sale_reference=f"gym:payment:{p.pk}"):
            record_cash_bank_transaction(
                business=business, amount=tx.amount, direction=CashBankTransaction.Direction.CASH_OUT,
                category="Membership refund", payment_method=tx.payment_method,
                description=f"Reversal of gym payment #{p.pk}", related_sale_reference=f"gym:payment:{p.pk}:reversal",
                created_by=user)
    GymPayment.all_objects.filter(pk=p.pk).update(is_deleted=True, deleted_at=timezone.now(), deleted_by=user,
                                                  delete_reason=(reason or "reversed")[:100])
    member = p.member
    last = GymPayment.objects.filter(member=member).exclude(pk=p.pk).order_by("-end_date").first()
    member.membership_end = last.end_date if last else None
    member.membership_start = last.start_date if last else None
    member.save(update_fields=["membership_end", "membership_start"])
    return {"ok": True}
