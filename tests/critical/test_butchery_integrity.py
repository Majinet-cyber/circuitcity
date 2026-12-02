"""
Butchery: weight conversions, costing, carcass processing without double
counting, wastage, reversals and payments.
"""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from inventory.business_kinds import BusinessKind
from inventory.models_butchery import ButcheryExpense, ButcheryIntake, ButcheryProduct, ButcherySale
from inventory.services import butchery as svc
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction

pytestmark = pytest.mark.critical
D = Decimal


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.BUTCHERY, role="MANAGER")
    beef = ButcheryProduct.objects.create(business=business, name="Beef steak", category="beef", meat_type="beef",
                                          unit="kg", cost_price=D("8000"), selling_price=D("12000"),
                                          stock_quantity=D("10.000"))
    return user, business, location, beef


@pytest.mark.parametrize("value,unit,kg", [
    ("250", "g", "0.250"), ("500", "g", "0.500"), ("750", "g", "0.750"), ("1500", "g", "1.500"),
    ("1.5", "kg", "1.500"), ("750g", "kg", "0.750"), ("0.25kg", "g", "0.250"),
])
def test_gram_to_kilogram(value, unit, kg):
    assert svc.parse_quantity(value, unit) == D(kg)


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "0.4g", ""])
def test_invalid_quantities_rejected(bad):
    with pytest.raises(ValidationError):
        svc.parse_quantity(bad, "g")


def test_spec_example_750g_beef(shop):
    user, business, _, beef = shop
    r = svc.sell(business=business, user=user, lines=[{"product_id": beef.pk, "quantity": "750", "unit": "g"}])
    assert (r["total"], r["cogs"], r["profit"]) == (D("9000.00"), D("6000.00"), D("3000.00"))
    beef.refresh_from_db()
    assert beef.stock_quantity == D("9.250")
    sale = ButcherySale.objects.get(business=business)
    assert sale.quantity == D("0.750") and sale.profit == D("3000.00")


def test_cannot_oversell_and_nothing_partial(shop):
    user, business, _, beef = shop
    mince = ButcheryProduct.objects.create(business=business, name="Mince", unit="kg", cost_price=D("6000"),
                                           selling_price=D("9000"), stock_quantity=D("1.000"))
    with pytest.raises(ValidationError):
        svc.sell(business=business, user=user, lines=[
            {"product_id": beef.pk, "quantity": "2", "unit": "kg"},
            {"product_id": mince.pk, "quantity": "1.2", "unit": "kg"},
        ])
    beef.refresh_from_db()
    assert beef.stock_quantity == D("10.000") and ButcherySale.objects.count() == 0


def test_pieces_must_be_whole(shop):
    user, business, _, _ = shop
    sausage = ButcheryProduct.objects.create(business=business, name="Sausage", unit="pcs", cost_price=D("300"),
                                             selling_price=D("500"), stock_quantity=D("20"))
    with pytest.raises(ValidationError):
        svc.sell(business=business, user=user, lines=[{"product_id": sausage.pk, "quantity": "1.5", "unit": "pcs"}])
    r = svc.sell(business=business, user=user, lines=[{"product_id": sausage.pk, "quantity": "4", "unit": "pcs"}])
    assert r["total"] == D("2000.00")


def test_mixed_cart_split_payment_and_duplicate(shop):
    user, business, _, beef = shop
    lamb = ButcheryProduct.objects.create(business=business, name="Lamb chops", unit="kg", cost_price=D("10000"),
                                          selling_price=D("16000"), stock_quantity=D("5.000"))
    lines = [{"product_id": beef.pk, "quantity": "1500", "unit": "g"}, {"product_id": lamb.pk, "quantity": "0.5"}]
    pay = {"cash": "10000", "airtel_money": "8000", "credit": "8000"}
    r = svc.sell(business=business, user=user, lines=lines, payments=pay, customer_name="Esnart", receipt_ref="R-1")
    assert r["total"] == D("26000.00") and r["received"] == D("18000.00") and r["credit"] == D("8000.00")
    again = svc.sell(business=business, user=user, lines=lines, payments=pay, customer_name="Esnart", receipt_ref="R-1")
    assert again["duplicate"] and ButcherySale.objects.count() == 2
    assert CashBankTransaction.objects.filter(business=business).aggregate(t=Sum("amount"))["t"] == D("18000.00")


def test_reverse_sale_restores_stock_and_money(shop):
    user, business, _, beef = shop
    svc.sell(business=business, user=user, lines=[{"product_id": beef.pk, "quantity": "2"}], receipt_ref="R-2")
    svc.reverse_sale(business=business, receipt_ref="R-2", user=user, reason="Returned")
    beef.refresh_from_db()
    assert beef.stock_quantity == D("10.000")
    assert ButcherySale.objects.get(receipt_ref="R-2").is_rolled_back
    cash = CashBankTransaction.objects.filter(business=business)
    assert cash.filter(direction="cash_in").aggregate(t=Sum("amount"))["t"] == cash.filter(
        direction="cash_out").aggregate(t=Sum("amount"))["t"] == D("24000.00")
    with pytest.raises(ValidationError):
        svc.reverse_sale(business=business, receipt_ref="R-2", user=user)


def test_wastage_reduces_stock_and_records_cost_once(shop):
    user, business, _, beef = shop
    res = svc.record_wastage(business=business, product_id=beef.pk, quantity="500", unit="g", reason="spoilage",
                             user=user)
    assert res["value"] == D("4000.00")
    beef.refresh_from_db()
    assert beef.stock_quantity == D("9.500")
    assert ButcheryExpense.objects.get(business=business, category="wastage").amount == D("4000.00")
    with pytest.raises(ValidationError):
        svc.record_wastage(business=business, product_id=beef.pk, quantity="20", user=user)


def test_carcass_cannot_be_counted_twice(shop):
    user, business, _, beef = shop
    mince = ButcheryProduct.objects.create(business=business, name="Mince", unit="kg", selling_price=D("9000"))
    intake = ButcheryIntake.objects.create(business=business, meat_type="beef", intake_weight_kg=D("100"),
                                           total_cost=D("700000"))  # 7,000 / kg
    svc.allocate_intake(business=business, intake_id=intake.pk, allocations=[{"product_id": mince.pk, "kg": "40"}])
    assert intake.remaining_kg == D("60.000")
    # processing can only use what is left
    with pytest.raises(ValidationError):
        svc.process_intake(business=business, intake_id=intake.pk, input_kg="61",
                           lines=[{"product_id": beef.pk, "kg": "50"}])
    res = svc.process_intake(business=business, intake_id=intake.pk, input_kg="60", waste_kg="12",
                             lines=[{"product_id": beef.pk, "kg": "48"}])
    # 60 kg at 7,000 = 420,000 spread over 48 kg of cuts = 8,750 / kg
    assert res["cost_per_kg"] == D("8750.00")
    assert intake.remaining_kg == D("0.000")
    with pytest.raises(ValidationError):
        svc.allocate_intake(business=business, intake_id=intake.pk, allocations=[{"product_id": mince.pk, "kg": "1"}])
    beef.refresh_from_db()
    mince.refresh_from_db()
    # stock + value: 10 kg @8000 + 48 kg @8750 (weighted) ; mince 40 kg @7000
    assert beef.stock_quantity == D("58.000")
    assert beef.cost_price == ((D("10") * 8000 + D("48") * D("8750")) / D("58")).quantize(D("0.01"))
    assert mince.stock_quantity == D("40.000") and mince.cost_price == D("7000.00")
    total_value = svc.stock_value(business)
    assert abs(total_value - (D("80000") + D("420000") + D("280000"))) <= D("1.00")  # rounding of average


def test_till_page_sells_grams_over_http(shop):
    user, business, location, beef = shop
    client = setup_authenticated_client(user, business, location)
    client.post("/butchery/sell/", {"product_id": [beef.pk], "quantity": ["250"], "qty_unit": ["g"],
                                    "unit_price": [""], "payment_method": "cash", "receipt_ref": "WEB-1"})
    beef.refresh_from_db()
    assert beef.stock_quantity == D("9.750")
    assert ButcherySale.objects.get(receipt_ref="WEB-1").quantity == D("0.250")


def test_daily_ledger_does_not_delete_till_sales(shop):
    user, business, location, beef = shop
    from django.utils import timezone

    svc.sell(business=business, user=user, lines=[{"product_id": beef.pk, "quantity": "1"}], receipt_ref="TILL-1")
    client = setup_authenticated_client(user, business, location)
    day = timezone.localdate().isoformat()
    client.post(f"/butchery/daily-sales/?date={day}", {"action": "save_draft", "date": day, "product_id": [beef.pk],
                                                       "mwk_sales": ["24000"], "unit_price": ["12000"],
                                                       "line_notes": [""]})
    assert ButcherySale.objects.filter(receipt_ref="TILL-1").exists()
    beef.refresh_from_db()
    assert beef.stock_quantity == D("7.000")  # 1 kg till + 2 kg ledger
    # re-saving the ledger replaces it without double-deducting
    client.post(f"/butchery/daily-sales/?date={day}", {"action": "save_draft", "date": day, "product_id": [beef.pk],
                                                       "mwk_sales": ["24000"], "unit_price": ["12000"],
                                                       "line_notes": [""]})
    beef.refresh_from_db()
    assert beef.stock_quantity == D("7.000")


def test_wastage_and_reverse_over_http(shop):
    user, business, location, beef = shop
    client = setup_authenticated_client(user, business, location)
    page = client.get("/butchery/products/").content.decode()
    assert "Record wastage" in page
    client.post("/butchery/wastage/", {"product_id": beef.pk, "quantity": "250", "qty_unit": "g", "reason": "expired"})
    beef.refresh_from_db()
    assert beef.stock_quantity == D("9.750")
    svc.sell(business=business, user=user, lines=[{"product_id": beef.pk, "quantity": "1"}], receipt_ref="H-1")
    assert "Reverse" in client.get("/butchery/sales/").content.decode()
    client.post("/butchery/sales/H-1/reverse/", {"reason": "test"})
    beef.refresh_from_db()
    assert beef.stock_quantity == D("9.750")
    # a manual "wastage" expense is refused (it would cost the stock without removing it)
    client.post("/butchery/expenses/", {"description": "x", "amount": "100", "category": "wastage"})
    assert ButcheryExpense.objects.filter(business=business, category="wastage").count() == 1


def test_staff_cannot_reverse(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.BUTCHERY, role="AGENT")
    p = ButcheryProduct.objects.create(business=business, name="Beef", unit="kg", cost_price=D("8000"),
                                       selling_price=D("12000"), stock_quantity=D("5"))
    svc.sell(business=business, user=user, lines=[{"product_id": p.pk, "quantity": "1"}], receipt_ref="S-1")
    client = setup_authenticated_client(user, business, location)
    client.post("/butchery/sales/S-1/reverse/", {"reason": "x"})
    assert not ButcherySale.objects.get(receipt_ref="S-1").is_rolled_back
