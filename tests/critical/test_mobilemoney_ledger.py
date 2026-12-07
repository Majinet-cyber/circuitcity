from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from inventory.models import Location
from inventory.models_mobilemoney import (
    AgentSettlement,
    CommissionRule,
    MobileMoneyCredit,
    MobileMoneyOpening,
    MobileMoneyPreferences,
    MobileMoneyReconciliation,
    MobileMoneyRepayment,
    MobileMoneyTransaction,
)
from inventory.services.mobile_money_ledger import balanced_streak, position
from tenants.models import Business, Membership

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def login(user, business):
    client = Client()
    client.force_login(user)
    session = client.session
    session["active_business_id"] = business.pk
    session.save()
    return client


@pytest.fixture
def shop():
    owner = get_user_model().objects.create_user(username="ledger-owner")
    business = Business.objects.create(name="Ledger outlet", kind="mobile_money", owner=owner)
    return business, login(owner, business)


def url(name, *args):
    return reverse("mobilemoney:" + name, args=args)


def open_day(client, **overrides):
    return client.post(
        url("setup"),
        {
            "action": "opening",
            "cash": "100000",
            "wallet_airtel": "80000",
            "wallet_tnm": "30000",
            "wallet_bank": "0",
            "wallet_other": "0",
            **overrides,
        },
    )


def post(client, kind, network, amount, **kwargs):
    return client.post(
        url("transactions"),
        {"tx_type": kind, "network": network, "amount": amount, "request_id": str(uuid4()), **kwargs},
    )


def test_two_wallets_opening_principal_and_receipt_replay(shop):
    business, client = shop
    assert open_day(client).status_code == 302
    open_day(client, cash="900000")
    assert MobileMoneyOpening.objects.get(business=business).cash == 100000
    key = str(uuid4())
    receipt = post(
        client, "cash_in", "airtel", "50000.25", request_id=key, charges="12.50", commission="50.75"
    )
    assert receipt.status_code == 302
    again = post(client, "cash_in", "airtel", "50000.25", request_id=key, charges="12.50", commission="50.75")
    assert again.url == receipt.url
    post(client, "cash_in", "airtel", "60000", request_id=key)
    assert MobileMoneyTransaction.objects.filter(business=business).count() == 1
    assert post(client, "cash_out", "tnm", "10000").status_code == 302
    assert post(client, "float_purchase", "tnm", "20000").status_code == 302
    ctx = client.get(url("dashboard")).context
    assert ctx["position"].cash == Decimal("120000.25")
    assert ctx["position"].wallets == {"airtel": Decimal("29999.75"), "tnm": 60000, "bank": 0, "other": 0}
    assert ctx["position"].float == Decimal("89999.75") and ctx["today_commission"] == Decimal("50.75")
    assert ctx["float_purchased"] == 20000 and ctx["today_tx_count"] == 3
    original = client.get(receipt.url).context["tx"]
    assert original.cash_after == Decimal("150000.25") and original.float_after == Decimal("59999.75")
    assert original.commission_source == "manual"
    assert client.get(url("transactions")).context["chosen_provider"] == "tnm"


def test_commission_sources_goals_rate_replacement_and_invalid_amounts(shop):
    business, client = shop
    client.post(
        url("setup"),
        {
            "action": "preferences",
            "primary_network": "tnm",
            "daily_goal": "500",
            "monthly_goal": "20000",
            "cash_threshold": "120000",
            "float_threshold": "125000",
        },
    )
    assert client.get(url("transactions")).context["chosen_provider"] == "tnm"
    open_day(client)
    rule = {
        "action": "add_rule",
        "network": "airtel",
        "tx_type": "cash_in",
        "rule_type": "percentage",
        "percentage_rate": "0.0125",
    }
    client.post(url("commissions"), rule)
    assert post(client, "cash_in", "airtel", "10000").status_code == 302
    assert post(client, "cash_in", "tnm", "300").status_code == 302
    assert post(client, "cash_in", "airtel", "300", commission="0").status_code == 302
    key = CommissionRule.objects.get(business=business).pk
    client.post(
        url("commissions"), {**rule, "action": "edit_rule", "rule_id": key, "percentage_rate": "0.0200"}
    )
    assert post(client, "cash_in", "airtel", "1000").status_code == 302
    txs = MobileMoneyTransaction.objects.filter(business=business).order_by("pk")
    assert list(txs.values_list("commission_source", "commission")) == [
        ("rule", 125),
        ("none", 0),
        ("manual", 0),
        ("rule", 20),
    ]
    for amount in ("0", "-1", "0.001", "not money", "NaN", "10000000000"):
        post(client, "cash_in", "airtel", amount)
    post(client, "cash_in", "tnm", "10", commission="100000000")
    assert txs.count() == 4
    ctx = client.get(url("commissions")).context
    assert ctx["today_commission"] == ctx["week_commission"] == ctx["month_commission"] == 145
    assert Decimal(ctx["trend"]["amounts"][-1]) == 145
    assert ctx["periods"][0]["goal"] == 500 and ctx["periods"][2]["goal"] == 20000
    assert len(client.get(url("dashboard")).context["warnings"]) == 2


def test_per_provider_floor_and_reference_scope(shop):
    business, client = shop
    open_day(client, wallet_tnm="1000000", wallet_airtel="0")
    post(client, "cash_in", "airtel", "500000.01")
    assert not MobileMoneyTransaction.objects.filter(business=business).exists()
    post(client, "cash_out", "airtel", "12", reference_number="A001")
    post(client, "cash_out", "airtel", "12", reference_number="A001")
    post(client, "cash_out", "tnm", "12", reference_number="A001")
    assert MobileMoneyTransaction.objects.filter(business=business).count() == 2


@pytest.mark.parametrize(
    "count, cash, counted_float, split, streak",
    [
        ("exact", "100000", "110000", True, 1),
        ("variance", "99999.75", "109999", False, 0),
        ("cash_only", "100000", "", True, 0),
    ],
)
def test_closing_is_immutable_and_split_is_only_shown_when_known(
    shop, count, cash, counted_float, split, streak
):
    business, client = shop
    open_day(client)
    form = {"actual_closing_cash": cash, "actual_closing_float": counted_float, "notes": count}
    assert client.post(url("reconciliation"), form).status_code == 302
    first = MobileMoneyReconciliation.objects.get(business=business)
    assert first.expected_closing_cash == 100000 and first.expected_closing_float == 110000
    assert first.difference == Decimal(cash) - 100000
    client.post(url("reconciliation"), {"actual_closing_cash": "1", "actual_closing_float": "2"})
    first.refresh_from_db()
    assert first.actual_closing_cash == Decimal(cash) and first.notes == count
    post(client, "cash_out", "airtel", "5000")
    assert not MobileMoneyTransaction.objects.filter(business=business).exists()
    current = position(business, timezone.localdate())
    assert current.cash == Decimal(cash) and current.float == Decimal(counted_float or "110000")
    assert (current.wallets is not None) is split
    assert client.get(url("dashboard")).context["streak"] == streak


def test_legacy_close_and_audited_split_carry_across_missing_days(shop):
    business, client = shop
    today = timezone.localdate()
    MobileMoneyReconciliation.objects.create(
        business=business,
        date=today - timedelta(days=3),
        opening_cash=100,
        actual_closing_cash=95,
        opening_float=70,
        total_float_in=10,
    )
    MobileMoneyTransaction.objects.create(
        business=business,
        network="tnm",
        tx_type="cash_in",
        amount=5,
        cash_movement=5,
        float_movement=-5,
        created_at=timezone.now() - timedelta(days=2),
    )
    before = position(business, today)
    assert (before.cash, before.float, before.wallets) == (100, 75, None)
    assert open_day(client, cash="100", wallet_airtel="60", wallet_tnm="16").status_code == 200
    assert not MobileMoneyOpening.objects.filter(business=business).exists()
    assert open_day(client, cash="100", wallet_airtel="60", wallet_tnm="15").status_code == 302
    assert position(business, today).wallets["tnm"] == 15
    client.post(
        url("reconciliation"),
        {
            "actual_closing_cash": "100",
            "wallet_airtel": "58",
            "wallet_tnm": "15",
            "wallet_bank": "0",
            "wallet_other": "0",
        },
    )
    assert position(business, today).wallets["airtel"] == 58
    assert MobileMoneyReconciliation.objects.get(business=business, date=today).float_difference == -2


def test_opposite_provider_differences_survive_a_matching_total(shop):
    business, client = shop
    open_day(client)
    post(client, "cash_in", "airtel", "5000")
    close_url = url("reconciliation")
    assert client.post(close_url, {
        "actual_closing_cash": "105000", "actual_closing_float": "105000",
        "wallet_airtel": "74000", "wallet_tnm": "31000", "wallet_bank": "0", "wallet_other": "0",
    }).status_code == 302
    saved = MobileMoneyReconciliation.objects.get(business=business)
    assert saved.difference == saved.float_difference == 0
    assert not saved.counts_balanced and saved.wallet_mismatch
    assert [row["difference"] for row in saved.wallet_comparisons] == [-1000, 1000, 0, 0]
    history = client.get(close_url)
    assert b"Difference recorded" in history.content and b"Difference K -1,000" in history.content
    assert b"Difference K 1,000" in history.content
    dashboard = client.get(url("dashboard"))
    assert b"Provider wallet differences" in dashboard.content and dashboard.context["streak"] == 0
    tomorrow = position(business, timezone.localdate() + timedelta(days=1))
    assert tomorrow.wallets == {"airtel": 74000, "tnm": 31000, "bank": 0, "other": 0}


def test_opening_counts_and_receipts_are_business_scoped(shop):
    business, client = shop
    agent = get_user_model().objects.create_user(username="counter")
    location = Location.objects.create(business=business, name="Kiosk", is_default=True)
    Membership.objects.create(user=agent, business=business, location=location, role="AGENT")
    staff = login(agent, business)
    assert open_day(staff).status_code == 403
    assert staff.post(url("commissions"), {"action": "add_rule"}).status_code == 403
    assert not CommissionRule.objects.filter(business=business).exists()
    assert b"Add commission rule" not in staff.get(url("commissions")).content
    open_day(client)
    receipt = post(staff, "cash_out", "tnm", "1")
    assert receipt.status_code == 302 and client.get(receipt.url).status_code == 200
    owner2 = get_user_model().objects.create_user(username="second-outlet")
    second = Business.objects.create(name="Second outlet", kind="mobile_money", owner=owner2)
    other = login(owner2, second)
    assert other.get(receipt.url).status_code == 404
    assert other.get(url("dashboard")).context["today_tx_count"] == 0
    assert other.get(url("dashboard")).context["position"].established is False
    assert not MobileMoneyPreferences.objects.exists()
    credit = MobileMoneyCredit.objects.create(business=business, customer_name="Customer", amount_credited=30)
    assert other.post(url("credit_repayment", credit.pk), {"amount": "4"}).status_code == 404
    assert not MobileMoneyRepayment.objects.exists()


def test_partial_repayment_and_settlement_retries_keep_audit_history(shop):
    business, client = shop
    form = {
        "customer_name": "Customer",
        "amount_credited": "1000.25",
        "due_date": str(timezone.localdate() - timedelta(days=1)),
        "request_id": str(uuid4()),
    }
    for _ in range(2):
        client.post(url("credits"), form)
    credit = MobileMoneyCredit.objects.get(business=business)
    key = str(uuid4())
    for _ in range(2):
        client.post(url("credit_repayment", credit.pk), {"amount": "250.25", "request_id": key})
    credit.refresh_from_db()
    assert credit.balance == 750 and credit.repayments.count() == 1 and credit.is_overdue
    assert client.get(url("dashboard")).context["recovered"] == Decimal("250.25")
    client.post(url("credit_repayment", credit.pk), {"amount": "800", "request_id": str(uuid4())})
    credit.refresh_from_db()
    assert credit.amount_repaid == credit.amount_credited and credit.repayments.count() == 2
    form = {"agent_name": "Agent", "amount": "300", "request_id": str(uuid4())}
    for _ in range(2):
        client.post(url("settlements"), form)
    entry = AgentSettlement.objects.get(business=business)
    for _ in range(2):
        client.post(url("settlements"), {"action": "mark_settled", "settlement_id": entry.pk})
        entry.refresh_from_db()
        if _ == 0:
            settled_at = entry.settled_at
    assert (
        entry.is_settled and entry.settled_at == settled_at and entry.settled_by_id == business.created_by_id
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_post_and_retry_commit_only_one_entry(shop):
    business, _ = shop
    clients = [login(business.created_by, business) for _ in range(2)]
    replay_key = str(uuid4())
    barrier = Barrier(2)

    def submit(client):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return post(client, "cash_in", "airtel", "25.50", request_id=replay_key).status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(submit, clients))
    # SQLite may return its normal write-contention response. Retrying must converge on the same entry.
    assert all(status in (200, 302) for status in statuses)
    if connection.vendor == "postgresql":
        assert statuses == [302, 302]
    assert post(clients[0], "cash_in", "airtel", "25.50", request_id=replay_key).status_code == 302
    tx = MobileMoneyTransaction.objects.get(business=business)
    assert tx.cash_movement == Decimal("25.50") and tx.float_movement == Decimal("-25.50")


def test_statement_count_discrepancy_survives_an_exact_cash_and_float_close(shop):
    business, client = shop
    open_day(client)
    post(client, "cash_in", "airtel", "1")
    post(client, "failed", "airtel", "10")
    client.post(
        url("reconciliation"),
        {
            "actual_closing_cash": "100001",
            "actual_closing_float": "109999",
            "statement_entry_count": "2",
        },
    )
    close = MobileMoneyReconciliation.objects.get(business=business)
    assert close.difference == close.float_difference == 0
    assert (close.recorded_entry_count, close.statement_entry_count) == (1, 2)
    assert (
        balanced_streak(MobileMoneyReconciliation.objects.filter(business=business), timezone.localdate())
        == 0
    )
    history = client.get(url("reconciliation"))
    assert b"counts differ" in history.content and b"Difference recorded" in history.content


def test_legacy_posting_after_close_is_carried_exactly_once(shop):
    business, client = shop
    today = timezone.localdate()
    now = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
    close_date = timezone.localdate(now)
    MobileMoneyTransaction.objects.create(
        business=business,
        tx_type="cash_in",
        network="airtel",
        amount=20,
        cash_movement=20,
        float_movement=-20,
        created_at=now - timedelta(hours=1),
    )
    close = MobileMoneyReconciliation.objects.create(
        business=business,
        date=close_date,
        created_at=now,
        opening_cash=100,
        opening_float=100,
        total_cash_in=20,
        total_float_out=20,
        actual_closing_cash=120,
    )
    MobileMoneyTransaction.objects.create(
        business=business,
        tx_type="cash_out",
        network="tnm",
        amount=10,
        cash_movement=-10,
        float_movement=10,
        created_at=now + timedelta(hours=1),
    )
    assert position(business, close_date).cash == 110
    assert position(business, close_date).float == 90
    # An older re-close could already have snapshotted the late entry without changing created_at.
    close.total_cash_out, close.total_float_in, close.actual_closing_cash = 10, 10, 110
    close.save()
    current = position(business, close_date)
    assert (current.cash, current.float) == (110, 90)
