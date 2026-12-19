"""HQ command centre: real stored statuses, Emajinet revenue separate from merchant
takings, activity = recorded money (not visits), prioritised actions."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from billing.models import Invoice, Subscription, SubscriptionPlan
from hq.services import command_centre as cc
from inventory.business_kinds import BusinessKind

pytestmark = pytest.mark.django_db
D = Decimal


def _biz(age_days=0):
    from tests.critical.conftest import bootstrap_business_with_user

    _, b, _ = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    if age_days:
        type(b).objects.filter(pk=b.pk).update(created_at=timezone.now() - timedelta(days=age_days))
    return b


def _sub(b, plan, status, **kw):
    Subscription.objects.update_or_create(business=b, defaults={"plan": plan, "status": status, **kw})


def test_revenue_subscriptions_activity_and_actions():
    from wallet.models import CashBankTransaction

    monthly = SubscriptionPlan.objects.create(code="t-m", name="Growth", amount=D("20000"), interval="month")
    yearly = SubscriptionPlan.objects.create(code="t-y", name="Pro yearly", amount=D("240000"), interval="year")
    now = timezone.now()
    a, b, c, d = _biz(30), _biz(30), _biz(30), _biz(30)
    _sub(a, monthly, "active")
    _sub(b, yearly, "active")
    _sub(c, monthly, "trialing", trial_end=now + timedelta(days=3))
    _sub(d, monthly, "past_due")
    from billing.models import InvoiceItem

    def inv(biz, status, amount, **kw):  # totals are recalculated from line items on save
        i = Invoice.objects.create(business=biz, status=status, **kw)
        InvoiceItem.objects.create(invoice=i, description="Plan", unit_price=D(amount))
        i.save()
        return i

    inv(a, "overdue", "20000", due_date=now.date() - timedelta(days=2))
    inv(b, "paid", "240000", paid_at=now - timedelta(days=1))
    CashBankTransaction.objects.create(business=a, direction="cash_in", category="sale", amount=D("5000"))

    rev = cc.revenue(now)
    assert rev["mrr"] == D("40000.00")  # 20,000 + 240,000/12; trials and past_due excluded
    assert rev["arr"] == D("480000.00")
    assert rev["outstanding_count"] == 1 and rev["overdue_count"] == 1   # old filter found 0
    assert rev["collected_30d"] == D("240000")
    assert rev["outstanding_total"] == D("20000")

    subs = cc.subscriptions(now)
    assert subs["trial"] >= 1 and subs["trials_expiring_count"] >= 1 and subs["at_risk"] >= 1

    act = cc.activity(now)
    assert act["active_1d"] >= 1
    assert act["never_started"] >= 3  # b, c, d recorded nothing and are 30 days old

    titles = " ".join(x["title"] for x in cc.build(now)["actions"])
    assert "overdue invoice" in titles and "trial" in titles and "never started" in titles
    levels = [x["level"] for x in cc.build(now)["actions"]]
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    assert levels == sorted(levels, key=order.get)


def test_dashboard_shows_today(client):
    admin = get_user_model().objects.create_superuser("cc-admin", "cc@example.com", "pw-Cc-123456")
    client.force_login(admin)
    html = client.get(reverse("hq:home")).content.decode()
    assert 'data-testid="hq-today"' in html and "What needs you today" in html
