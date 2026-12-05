"""Mobile-money forms: bad input is refused in plain words, nothing internal leaks,
and a repeated tap never records money twice."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from inventory.models_mobilemoney import (
    AgentSettlement,
    CommissionRule,
    MobileMoneyCredit,
    MobileMoneyReconciliation,
    MobileMoneyTransaction,
)
from tenants.models import Business

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


@pytest.fixture
def agent():
    user = get_user_model().objects.create_user(username="mm-safe", email="mm-safe@example.com",
                                                password="Mm-safe-pass-2026!")
    biz = Business.objects.create(name="Safe Agent", kind="mobile_money", owner=user)
    c = Client()
    c.force_login(user)
    session = c.session
    session["active_business_id"] = biz.id
    session.save()
    return c, biz


def _msgs(resp):
    return [str(m) for m in get_messages(resp.wsgi_request)]


@pytest.mark.parametrize("amount", ["abc", "NaN", "Infinity", "-5000", "1e20"])
def test_bad_amounts_are_refused_without_internal_text(agent, amount):
    c, biz = agent
    resp = c.post(reverse("mobilemoney:transactions"), {"tx_type": "cash_in", "network": "airtel",
                                                         "amount": amount})
    assert not MobileMoneyTransaction.objects.filter(business=biz).exists()
    text = " ".join(_msgs(resp))
    assert "Amount" in text
    assert "InvalidOperation" not in text and "decimal" not in text.lower() and "<class" not in text


def test_unknown_transaction_type_is_refused(agent):
    c, biz = agent
    resp = c.post(reverse("mobilemoney:transactions"), {"tx_type": "steal", "network": "airtel",
                                                         "amount": "5000"})
    assert not MobileMoneyTransaction.objects.filter(business=biz).exists()
    assert any("valid transaction type" in m for m in _msgs(resp))


def test_reconciliation_refuses_garbage_and_future_days(agent):
    c, biz = agent
    url = reverse("mobilemoney:reconciliation")
    resp = c.post(url, {"date": str(timezone.localdate()), "opening_cash": "12,000",
                        "opening_float": "x", "actual_closing_cash": "0"})
    assert any(m == "Opening float must be a number." for m in _msgs(resp))
    tomorrow = timezone.localdate() + timedelta(days=1)
    resp = c.post(url, {"date": str(tomorrow), "opening_cash": "0", "opening_float": "0",
                        "actual_closing_cash": "0"})
    assert any("not happened yet" in m for m in _msgs(resp))
    assert not MobileMoneyReconciliation.objects.filter(business=biz).exists()

    resp = c.post(url, {"date": str(timezone.localdate()), "opening_cash": "10,000",
                        "opening_float": "50000", "actual_closing_cash": "10000"})
    recon = MobileMoneyReconciliation.objects.get(business=biz)
    assert recon.opening_cash == Decimal("10000") and recon.difference == 0


def test_unexpected_failure_shows_a_generic_message(agent, monkeypatch):
    c, biz = agent

    def boom(*a, **k):
        raise RuntimeError("relation secret_table does not exist")

    monkeypatch.setattr(MobileMoneyReconciliation.objects, "update_or_create", boom)
    resp = c.post(reverse("mobilemoney:reconciliation"), {"opening_cash": "0", "opening_float": "0",
                                                           "actual_closing_cash": "0"})
    text = " ".join(_msgs(resp))
    assert "secret_table" not in text and "Nothing was recorded" in text


def test_repayment_never_goes_past_the_balance_and_says_so(agent):
    c, biz = agent
    credit = MobileMoneyCredit.objects.create(business=biz, customer_name="Grace", amount_credited=Decimal("10000"))
    url = reverse("mobilemoney:credit_repayment", args=[credit.pk])
    resp = c.post(url, {"amount": "15000"})
    credit.refresh_from_db()
    assert credit.amount_repaid == Decimal("10000") and credit.status == MobileMoneyCredit.STATUS_PAID
    assert any("extra MWK 5,000 was not recorded" in m for m in _msgs(resp))

    resp = c.post(url, {"amount": "1000"})                        # a second tap
    credit.refresh_from_db()
    assert credit.amount_repaid == Decimal("10000")
    assert any("already paid in full" in m for m in _msgs(resp))


def test_settling_twice_keeps_the_first_settled_time(agent):
    c, biz = agent
    url = reverse("mobilemoney:settlements")
    c.post(url, {"action": "create", "agent_name": "Peter", "amount": "20,000"})
    s = AgentSettlement.objects.get(business=biz)
    assert s.amount == Decimal("20000")
    c.post(url, {"action": "mark_settled", "settlement_id": s.pk})
    s.refresh_from_db()
    first = s.settled_at
    assert s.is_settled and first
    resp = c.post(url, {"action": "mark_settled", "settlement_id": s.pk})
    s.refresh_from_db()
    assert s.settled_at == first
    assert any("already settled" in m for m in _msgs(resp))
    resp = c.post(url, {"action": "mark_settled", "settlement_id": "abc"})
    assert resp.status_code == 302 and any("not found" in m for m in _msgs(resp))


def test_settlement_with_invalid_direction_is_refused(agent):
    c, biz = agent
    resp = c.post(reverse("mobilemoney:settlements"), {"action": "create", "agent_name": "Peter",
                                                        "amount": "100", "direction": "sideways"})
    assert not AgentSettlement.objects.filter(business=biz).exists()
    assert any("valid direction" in m for m in _msgs(resp))


def test_percentage_rule_keeps_its_four_decimals(agent):
    c, biz = agent
    url = reverse("mobilemoney:commissions")
    c.post(url, {"action": "add_rule", "network": "airtel", "tx_type": "cash_in", "rule_type": "percentage",
                 "percentage_rate": "0.0150"})
    rule = CommissionRule.objects.get(business=biz)
    assert rule.percentage_rate == Decimal("0.0150")
    assert rule.calculate(Decimal("100000")) == Decimal("1500.00")
    page = c.get(url).content.decode()
    assert "1.5%" in page

    resp = c.post(url, {"action": "add_rule", "network": "airtel", "tx_type": "cash_in",
                        "rule_type": "percentage", "percentage_rate": "15"})
    assert CommissionRule.objects.filter(business=biz).count() == 1
    assert any("0.0150 means 1.5%" in m for m in _msgs(resp))
