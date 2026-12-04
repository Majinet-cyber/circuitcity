"""One rule for business costs: a monthly cost (rent) counts in full from its start date."""
from datetime import date
from decimal import Decimal

import pytest

from tenants.models import Business
from wallet.models import WalletTransaction
from wallet.services_costs import add_business_cost, period_cost_total

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz():
    return Business.objects.create(name="Rule Shop", slug="rule-shop", status="ACTIVE")


def test_rent_counts_from_start_then_each_month(biz):
    add_business_cost(business=biz, name="Rent", amount=Decimal("150000"), cost_category="fixed",
                      is_recurring=True, effective_date=date(2026, 11, 15))
    assert period_cost_total(biz, date(2026, 11, 1), date(2026, 11, 14)) == 0
    assert period_cost_total(biz, date(2026, 11, 15), date(2026, 11, 15)) == Decimal("150000")
    assert period_cost_total(biz, date(2026, 11, 1), date(2026, 11, 30)) == Decimal("150000")
    assert period_cost_total(biz, date(2026, 12, 1), date(2026, 12, 4)) == Decimal("150000")
    # Three months -> three charges (it was counted once before)
    assert period_cost_total(biz, date(2026, 11, 1), date(2027, 1, 31)) == Decimal("450000")


def test_not_counted_twice_with_old_monthly_copies(biz):
    t = add_business_cost(business=biz, name="Rent", amount=Decimal("100000"), cost_category="fixed",
                          is_recurring=True, effective_date=date(2026, 12, 1))
    # An auto-created copy from the old generator must not double the month
    WalletTransaction.objects.create(business=biz, ledger=t.ledger, type=t.type, amount=t.amount, note=t.note,
                                     is_recurring=False, effective_date=date(2026, 12, 1),
                                     meta={"auto_created": True, "recurring_template_id": t.pk})
    assert period_cost_total(biz, date(2026, 12, 1), date(2026, 12, 31)) == Decimal("100000")


def test_stopped_cost_ends(biz):
    t = add_business_cost(business=biz, name="Guard", amount=Decimal("50000"), cost_category="fixed",
                          is_recurring=True, effective_date=date(2026, 10, 1))
    t.meta = dict(t.meta, ended_on="2026-11-20")
    t.save()
    assert period_cost_total(biz, date(2026, 11, 1), date(2026, 11, 30)) == Decimal("50000")
    assert period_cost_total(biz, date(2026, 12, 1), date(2026, 12, 31)) == 0


def test_once_off_on_its_date(biz):
    add_business_cost(business=biz, name="Repair", amount=Decimal("20000"), effective_date=date(2026, 12, 3))
    assert period_cost_total(biz, date(2026, 12, 3), date(2026, 12, 3)) == Decimal("20000")
    assert period_cost_total(biz, date(2026, 12, 4), date(2026, 12, 31)) == 0
