"""Cash & Bank page: renders, records money in / expenses, totals add up."""
from decimal import Decimal

import pytest

from inventory.business_kinds import BusinessKind
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction

pytestmark = pytest.mark.critical


@pytest.mark.django_db
def test_cash_bank_page_records_and_totals():
    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    client = setup_authenticated_client(user, business, location)

    r = client.post("/wallet/cash-bank/", {"direction": "cash_in", "amount": "50000", "payment_method": "bank",
                                           "category": "Owner capital", "description": "Opening float"})
    assert r.status_code == 302
    r = client.post("/wallet/cash-bank/", {"direction": "cash_out", "amount": "12000", "payment_method": "cash",
                                           "category": "Rent", "description": "Shop rent"})
    assert r.status_code == 302
    assert CashBankTransaction.objects.filter(business=business).count() == 2

    page = client.get("/wallet/cash-bank/?range=month")
    assert page.status_code == 200
    s = page.context["summary"]
    assert s["total_cash_in"] == Decimal("50000.00") and s["total_cash_out"] == Decimal("12000.00")
    assert page.context["net_movement"] == Decimal("38000.00")
    assert sum(d["in"] for d in page.context["flow"]) == 50000.0
    html = page.content.decode()
    assert "Money available now" in html and "Cash Command Center" not in html and "Score" not in html
