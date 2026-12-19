"""Farm: profit per enterprise, Decimal-exact, on the Reports screen and in the CSV."""
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models_farm import FarmEntryType, FarmLedgerEntry
from inventory.verticals.farm_reports import enterprise_pnl

pytestmark = pytest.mark.django_db
D = Decimal


def _farm():
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.FARM, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def _e(business, kind, ent, amount, category="other"):
    return FarmLedgerEntry.objects.create(business=business, entry_type=kind, enterprise_type=ent,
                                          category=category, amount_mwk=D(amount))


def test_profit_per_enterprise_and_isolation():
    client, farm = _farm()
    _, other = _farm()
    _e(farm, FarmEntryType.SALE, "maize", "500000.00")
    _e(farm, FarmEntryType.EXPENSE, "maize", "320000.50")
    _e(farm, FarmEntryType.SALE, "chickens", "150000")
    _e(farm, FarmEntryType.OTHER_INCOME, "chickens", "10000")
    _e(farm, FarmEntryType.EXPENSE, "chickens", "190000")
    _e(farm, FarmEntryType.EXPENSE, "", "5000")
    _e(other, FarmEntryType.SALE, "maize", "999999")  # another farm: never counted

    rows = {r["key"]: r for r in enterprise_pnl(FarmLedgerEntry.objects.filter(business=farm))}
    assert rows["maize"]["profit"] == D("179999.50")
    assert rows["maize"]["margin"] == D("36.0")
    assert rows["chickens"]["income"] == D("160000") and rows["chickens"]["profit"] == D("-30000")
    assert rows["general"]["margin"] is None and rows["general"]["profit"] == D("-5000")
    assert list(rows) == ["maize", "general", "chickens"]  # best first

    html = client.get(reverse("verticals:farm_reports")).content.decode()
    assert 'data-testid="enterprise-pnl"' in html
    assert "180,000" in html and "999,999" not in html  # 179,999.50 shown rounded
