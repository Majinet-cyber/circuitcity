"""
Gym: owner-defined plans, renewals, partial payments and balances, split
payments, duplicate protection, reversals, and money reaching Cash & Bank.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models_verticals import GymMember, GymPayment, GymPlan
from inventory.services import gym_payments as svc
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction

pytestmark = pytest.mark.critical
D = Decimal
def _today():
    return timezone.localdate()  # per call: a run may cross midnight


def _cash(business, direction="cash_in"):
    return CashBankTransaction.objects.filter(business=business, direction=direction).aggregate(
        t=Sum("amount"))["t"] or D("0")


@pytest.fixture
def gym(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.GYM, role="MANAGER")
    monthly = GymPlan.objects.create(business=business, name="Monthly", duration_days=30, price=D("55000"))
    daily = GymPlan.objects.create(business=business, name="Day pass", duration_days=1, price=D("3000"))
    member = GymMember.objects.create(business=business, name="Tiyamike Banda", phone="0999000111",
                                      membership_fee=D("55000"))
    return user, business, location, dict(monthly=monthly, daily=daily, member=member)


def test_plan_payment_grants_plan_days_and_posts_cash(gym):
    user, business, _, x = gym
    r = svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk)
    p = r["payment"]
    assert (p.amount, p.start_date, p.end_date) == (D("55000.00"), _today(), _today() + timedelta(days=29))
    assert _cash(business) == D("55000.00")
    # renewal extends from the current end date, not from today
    r2 = svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk)
    assert r2["payment"].start_date == _today() + timedelta(days=30)
    x["member"].refresh_from_db()
    assert x["member"].membership_end == _today() + timedelta(days=59)


def test_partial_payment_leaves_balance_not_cash_and_balance_is_not_revenue(gym):
    user, business, _, x = gym
    svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk,
                          payments={"cash": "30000", "credit": "25000"})
    assert _cash(business) == D("30000.00")
    assert svc.member_outstanding(x["member"]) == D("25000.00")
    svc.pay_balance(business=business, user=user, member_id=x["member"].pk, amount="10000", method="airtel_money")
    assert svc.member_outstanding(x["member"]) == D("15000.00")
    assert _cash(business) == D("40000.00")
    # revenue is the membership sold, once
    assert GymPayment.objects.filter(member=x["member"]).aggregate(t=Sum("amount"))["t"] == D("55000.00")
    with pytest.raises(ValidationError):  # cannot pay more than owed
        svc.pay_balance(business=business, user=user, member_id=x["member"].pk, amount="20000")


def test_split_payment_and_duplicate_submit(gym):
    user, business, _, x = gym
    pay = {"cash": "20000", "bank": "20000", "mpamba": "15000"}
    svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk,
                          payments=pay, receipt_ref="G1")
    again = svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk,
                                  payments=pay, receipt_ref="G1")
    assert again["duplicate"]
    assert GymPayment.objects.count() == 1 and _cash(business) == D("55000.00")
    with pytest.raises(ValidationError):  # split must equal the price
        svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk,
                              payments={"cash": "1000"})


def test_custom_daily_plan_and_periods(gym):
    user, business, _, x = gym
    r = svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["daily"].pk,
                              periods=3)
    assert r["payment"].amount == D("9000.00") and r["days"] == 3


def test_set_paid_records_the_real_amount(gym):
    """'Set paid' used to book MWK 0 (save() reset amount from zeroed fields)."""
    user, business, _, x = gym
    x["member"].set_paid(paid_by=user)
    p = GymPayment.objects.get(member=x["member"])
    assert p.amount == D("55000.00") and _cash(business) == D("55000.00")


def test_reversal_refunds_and_rolls_back_membership(gym):
    user, business, _, x = gym
    r = svc.record_membership(business=business, user=user, member_id=x["member"].pk, plan_id=x["monthly"].pk)
    svc.reverse_membership_payment(business=business, user=user, payment_id=r["payment"].pk, reason="wrong member")
    x["member"].refresh_from_db()
    assert x["member"].membership_end is None
    assert _cash(business, "cash_out") == D("55000.00")
    assert not GymPayment.objects.filter(member=x["member"]).exists()


def test_plans_page_manager_only_and_payment_over_http(gym):
    user, business, location, x = gym
    client = setup_authenticated_client(user, business, location)
    client.post("/gym/plans/", {"name": "Student 3 months", "duration_days": "90", "price": "120000"})
    plan = GymPlan.objects.get(business=business, name="Student 3 months")
    client.post("/gym/payment/add/", {"member": x["member"].pk, "plan": plan.pk, "periods": 1,
                                      "payment_method": "cash", "start_date": _today().isoformat()})
    p = GymPayment.objects.get(member=x["member"])
    assert (p.amount, (p.end_date - p.start_date).days + 1) == (D("120000.00"), 90)

    agent, _, _ = bootstrap_business_with_user(BusinessKind.GYM, role="AGENT")
    from tenants.models import Membership

    Membership.objects.create(user=agent, business=business, role="AGENT", status="ACTIVE", location=location)
    agent_client = setup_authenticated_client(agent, business, location)
    agent_client.post("/gym/plans/", {"name": "Free forever", "duration_days": "999", "price": "1"})
    assert not GymPlan.objects.filter(name="Free forever").exists()
