"""A budget request is paid once: double taps, resubmits and rejected requests never move money."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from tenants.models import Business, Membership
from wallet.models import BudgetRequest, WalletTransaction

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


@pytest.fixture
def setup(client):
    User = get_user_model()
    m = User.objects.create_user(username="bud-m", email="bud-m@example.com", password="Bud-pass-2026!")
    a = User.objects.create_user(username="bud-a", email="bud-a@example.com", password="Bud-pass-2026!")
    biz = Business.objects.create(name="Budget Shop", business_kind="phones", created_by=m)
    Membership.objects.create(user=m, business=biz, role="MANAGER", status="ACTIVE")
    Membership.objects.create(user=a, business=biz, role="AGENT", status="ACTIVE")
    client.force_login(m)
    s = client.session
    s["active_business_id"] = biz.id
    s.save()
    return biz, a


def _post(client, b, action):
    return client.post(reverse("wallet:admin_budgets"), {"budget_id": b.pk, "action": action})


def test_pay_twice_pays_once(client, setup):
    biz, agent = setup
    b = BudgetRequest.objects.create(agent=agent, title="Airtime", amount=Decimal("25000"))
    _post(client, b, "pay")
    _post(client, b, "pay")                               # double tap / resubmitted form
    b.refresh_from_db()
    assert b.status == BudgetRequest.Status.PAID
    assert WalletTransaction.objects.filter(agent=agent, type="budget").count() == 2  # agent + company, once


def test_rejected_budget_cannot_be_paid(client, setup):
    biz, agent = setup
    b = BudgetRequest.objects.create(agent=agent, title="Transport", amount=Decimal("10000"))
    _post(client, b, "reject")
    _post(client, b, "pay")
    b.refresh_from_db()
    assert b.status == BudgetRequest.Status.REJECTED
    assert not WalletTransaction.objects.filter(agent=agent, type="budget").exists()


def test_paid_budget_cannot_be_rejected_afterwards(client, setup):
    biz, agent = setup
    b = BudgetRequest.objects.create(agent=agent, title="Fuel", amount=Decimal("5000"))
    _post(client, b, "approve")
    _post(client, b, "pay")
    _post(client, b, "reject")
    b.refresh_from_db()
    assert b.status == BudgetRequest.Status.PAID
