"""
Pharmacy: base-unit stock and money, packaging conversion, expiry, FIFO,
prescription safeguard, split payments, reversals, Fast Sell on PostgreSQL.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_pharmacy import PharmacyBatch, PharmacyProductInfo, PharmacySale
from inventory.services import pharmacy_sale as svc
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction

pytestmark = pytest.mark.critical
D = Decimal
TODAY = timezone.localdate()


def _cash(business, direction="cash_in"):
    return CashBankTransaction.objects.filter(business=business, direction=direction).aggregate(
        t=Sum("amount"))["t"] or D("0")


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.PHARMACY, role="MANAGER")
    amox = MerchProduct.objects.create(business=business, kind=BusinessKind.PHARMACY, name="Amoxicillin 500mg",
                                       category="tablets_capsules", strip_size=10, box_size=10, is_active=True,
                                       barcode="6001234567890")
    # older batch expires first; a third batch is already expired
    b1 = PharmacyBatch.objects.create(business=business, merch_product=amox, batch_number="A1", quantity=15,
                                      expiry_date=TODAY + timedelta(days=30), cost_price=D("50"),
                                      selling_price=D("100"))
    b2 = PharmacyBatch.objects.create(business=business, merch_product=amox, batch_number="A2", quantity=100,
                                      expiry_date=TODAY + timedelta(days=300), cost_price=D("60"),
                                      selling_price=D("100"))
    old = PharmacyBatch.objects.create(business=business, merch_product=amox, batch_number="X0", quantity=50,
                                       expiry_date=TODAY - timedelta(days=1), cost_price=D("40"),
                                       selling_price=D("100"))
    return user, business, location, dict(amox=amox, b1=b1, b2=b2, old=old)


def test_two_strips_charge_twenty_tablets_and_spill_into_next_batch(shop):
    user, business, _, x = shop
    r = svc.checkout(business=business, user=user, receipt_ref="P1",
                     lines=[{"product_id": x["amox"].pk, "quantity": 2, "unit": "strip"}])
    # 20 tablets at MWK 100 (previously charged as 2 x 100 = 200)
    assert r["total"] == D("2000.00")
    # 15 from A1 at 50 + 5 from A2 at 60; the expired X0 is never touched
    assert r["cogs"] == D("1050.00")
    for b, left in ((x["b1"], 0), (x["b2"], 95), (x["old"], 50)):
        b.refresh_from_db()
        assert b.quantity == left
    assert PharmacySale.objects.filter(receipt_ref="P1").aggregate(t=Sum("quantity"))["t"] == 20
    x["amox"].refresh_from_db()
    # physical stock incl. the expired batch (written off separately, never sold)
    assert x["amox"].quantity_in_stock == 145


def test_entered_price_is_per_entered_unit(shop):
    user, business, _, x = shop
    r = svc.checkout(business=business, user=user,
                     lines=[{"product_id": x["amox"].pk, "quantity": 1, "unit": "strip", "unit_price": "900"}])
    assert r["total"] == D("900.00")  # one strip at 900, not 10 x 900


def test_expired_batch_is_refused_and_not_counted(shop):
    user, business, _, x = shop
    with pytest.raises(ValidationError):
        svc.checkout(business=business, user=user, lines=[{"batch_id": x["old"].pk, "quantity": 1, "unit": "tablet"}])
    with pytest.raises(svc.OutOfStockError):  # 115 unexpired tablets only
        svc.checkout(business=business, user=user, lines=[{"product_id": x["amox"].pk, "quantity": 116}])
    assert not PharmacySale.objects.exists()


def test_prescription_required_when_product_says_so(shop):
    user, business, _, x = shop
    PharmacyProductInfo.objects.create(merch_product=x["amox"], requires_prescription=True)
    with pytest.raises(ValidationError):
        svc.checkout(business=business, user=user, lines=[{"product_id": x["amox"].pk, "quantity": 1}])
    svc.checkout(business=business, user=user, prescription_number="RX-77",
                 lines=[{"product_id": x["amox"].pk, "quantity": 1}])
    assert PharmacySale.objects.get().prescription_number == "RX-77"


def test_split_credit_and_whole_reversal(shop, django_capture_on_commit_callbacks):
    user, business, _, x = shop
    with django_capture_on_commit_callbacks(execute=True):
        svc.checkout(business=business, user=user, receipt_ref="P2", customer_name="Thoko",
                     lines=[{"product_id": x["amox"].pk, "quantity": 2, "unit": "strip"}],
                     payments={"cash": "1000", "airtel_money": "500", "credit": "500"})
    assert _cash(business) == D("1500.00")
    with django_capture_on_commit_callbacks(execute=True):
        svc.reverse_receipt(business=business, receipt_ref="P2", user=user, reason="test")
    x["b1"].refresh_from_db(); x["b2"].refresh_from_db()
    assert (x["b1"].quantity, x["b2"].quantity) == (15, 100)
    assert _cash(business, "cash_out") == D("1500.00")
    with pytest.raises(ValidationError):
        svc.reverse_receipt(business=business, receipt_ref="P2", user=user)


def test_restock_same_batch_reaverages_cost_and_refuses_expired_stock(shop):
    user, business, _, x = shop
    svc.stock_in_pharmacy(business=business, product_id=x["amox"].pk, category="tablets_capsules", user=user,
                          quantity=1, unit="box", cost_price=D("8000"), selling_price=D("10000"),
                          batch_number="A2", expiry_date=x["b2"].expiry_date)
    x["b2"].refresh_from_db()
    # 100 tablets at 60 + 100 tablets at 80 -> 70
    assert x["b2"].quantity == 200 and x["b2"].cost_price == D("70.0000")
    with pytest.raises(ValidationError):
        svc.stock_in_pharmacy(business=business, product_id=x["amox"].pk, category="tablets_capsules", user=user,
                              quantity=1, unit="tablet", cost_price=D("50"), selling_price=D("100"),
                              batch_number="Z9", expiry_date=TODAY - timedelta(days=3))


def test_fast_sell_by_barcode_works_and_skips_expired(shop):
    from inventory.services.fast_sell import create_fast_sell

    user, business, _, x = shop
    r = create_fast_sell(business=business, vertical="pharmacy", user=user, barcode="6001234567890", quantity=3)
    assert r["ok"], r
    x["b1"].refresh_from_db(); x["old"].refresh_from_db()
    assert (x["b1"].quantity, x["old"].quantity) == (12, 50)


def test_undo_view_restores_base_units_once(shop):
    user, business, location, x = shop
    r = svc.checkout(business=business, user=user, lines=[{"product_id": x["amox"].pk, "quantity": 1, "unit": "strip"}])
    sale = PharmacySale.objects.get(pk=r["sale_ids"][0])
    client = setup_authenticated_client(user, business, location)
    from django.urls import reverse

    client.post(reverse("pharmacy:sale_undo", args=[sale.pk]))
    client.post(reverse("pharmacy:sale_undo", args=[sale.pk]))
    x["b1"].refresh_from_db()
    assert x["b1"].quantity == 15
    sale.refresh_from_db()
    assert sale.is_reversed


def test_edit_correction_moves_money(shop, django_capture_on_commit_callbacks):
    """Correcting a sale's quantity / payment method adjusts Cash & Bank too
    (it used to change only the sale total)."""
    from django.urls import reverse

    user, business, location, x = shop
    with django_capture_on_commit_callbacks(execute=True):
        r = svc.checkout(business=business, user=user, lines=[{"product_id": x["amox"].pk, "quantity": 5}])
    sale = PharmacySale.objects.get(pk=r["sale_ids"][0])
    assert _cash(business) == D("500.00")
    client = setup_authenticated_client(user, business, location)
    client.post(reverse("pharmacy:sale_edit", args=[sale.pk]), {"quantity": 3, "payment_method": "CASH"})
    sale.refresh_from_db()
    assert (sale.quantity, sale.total_amount) == (3, D("300.00"))
    assert _cash(business) - _cash(business, "cash_out") == D("300.00")
    client.post(reverse("pharmacy:sale_edit", args=[sale.pk]), {"quantity": 3, "payment_method": "BANK"})
    bank = CashBankTransaction.objects.filter(business=business, payment_method="bank")
    assert bank.filter(direction="cash_in").aggregate(t=Sum("amount"))["t"] == D("300.00")
    assert _cash(business) - _cash(business, "cash_out") == D("300.00")
