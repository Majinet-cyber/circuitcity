"""Correcting a phone sale keeps the sale, the Cash & Bank book and rollbacks in step.

Every kwacha stays explained: corrections post correcting entries (never edits or
deletions), undoing a correction posts the opposite, and a later rollback refunds
exactly what the book shows as received.
"""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from corrections.models import CorrectionStatus
from corrections.service import CorrectionService
from inventory.models import InventoryItem, Location, Product
from sales.models import Sale
from sales.services.phone_sale_money import net_received_by_method
from tenants.models import Business, Membership
from wallet import payment_allocation as PA
from wallet.models import CashBankTransaction, SalePayment

pytestmark = [pytest.mark.critical, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def shop():
    User = get_user_model()
    manager = User.objects.create_user(username="fix-m", email="fix-m@example.com", password="Fix-pass-2026!",
                                       is_staff=True)
    biz = Business.objects.create(name="Fix Phones", business_kind="phones", created_by=manager)
    Membership.objects.create(user=manager, business=biz, role="MANAGER", status="ACTIVE")
    loc = Location.objects.filter(business=biz).first() or Location.objects.create(business=biz, name="Main")
    return biz, manager, loc


def _sold_phone(biz, loc, agent, imei, price="500000", method="CASH"):
    product, _ = Product.objects.get_or_create(brand="TECNO", model="Camon 30", variant="8+256")
    item = InventoryItem.objects.create(business=biz, product=product, imei=imei, current_location=loc,
                                        order_price=Decimal("400000"), selling_price=Decimal(price),
                                        status="SOLD", sold_at=timezone.now())
    sale = Sale.objects.create(item=item, agent=agent, location=loc, sold_at=timezone.localdate(),
                               price=Decimal(price), payment_method=method)
    return item, sale


def _correct(biz, manager, item, field, value):
    svc = CorrectionService(business=biz, user=manager)
    batch = svc.create_batch(vertical="phones", reason="Typed the wrong amount").batch
    assert svc.add_items(batch=batch, items=[{"entity_label": "phone_sale", "object_id": item.pk,
                                               "field_name": field, "new_value": value}]).success
    result = svc.apply_batch(batch)
    assert result.success, result.message
    return svc, batch


def _book_total(biz):
    total = Decimal("0")
    for tx in CashBankTransaction.objects.filter(business=biz):
        total += tx.amount if tx.direction == "cash_in" else -tx.amount
    return total


def test_price_correction_moves_the_cash_book_and_undo_restores_it(shop):
    biz, manager, loc = shop
    item, sale = _sold_phone(biz, loc, manager, "356938035643801")
    assert _book_total(biz) == Decimal("500000")

    svc, batch = _correct(biz, manager, item, "selling_price", "450000")
    sale.refresh_from_db()
    assert sale.price == Decimal("450000")
    assert _book_total(biz) == Decimal("450000")                     # cash follows the sale
    first = CashBankTransaction.objects.get(business=biz, related_sale_reference=f"sale:Sale:{sale.pk}")
    assert first.amount == Decimal("500000")                          # original entry untouched
    adj = CashBankTransaction.objects.get(business=biz, related_sale_reference=f"sale:Sale:{sale.pk}:adj1")
    assert (adj.direction, adj.amount) == ("cash_out", Decimal("50000"))

    assert svc.rollback_batch(batch).success                          # undo the correction
    sale.refresh_from_db()
    item.refresh_from_db()
    assert sale.price == item.selling_price == Decimal("500000")
    assert _book_total(biz) == Decimal("500000")
    assert batch.audit_logs.count() >= 2


def test_rollback_after_correction_refunds_what_was_received(shop):
    from sales.services.rollback import RollbackService

    biz, manager, loc = shop
    item, sale = _sold_phone(biz, loc, manager, "356938035643802")
    _correct(biz, manager, item, "selling_price", "520000")
    assert _book_total(biz) == Decimal("520000")
    RollbackService._reverse_payments(Sale.objects.get(pk=sale.pk), biz, manager, "returned")
    assert _book_total(biz) == Decimal("0")                          # not 500k, not 520k: exactly zero


def test_payment_method_correction_moves_money_between_methods(shop):
    biz, manager, loc = shop
    item, sale = _sold_phone(biz, loc, manager, "356938035643803")
    _correct(biz, manager, item, "payment_method", "BANK")
    assert net_received_by_method(biz, sale) == {"bank": Decimal("500000")}
    sale.refresh_from_db()
    assert sale.payment_method == "BANK"


def test_allocated_sale_keeps_original_row_and_rebooks(shop):
    biz, manager, loc = shop
    item, sale = _sold_phone(biz, loc, manager, "356938035643804")
    CashBankTransaction.objects.filter(business=biz).delete()       # this sale goes through an allocation
    PA.record(biz, f"sale:Sale:{sale.pk}", PA.single(Decimal("500000"), "cash"), created_by=manager)
    _correct(biz, manager, item, "selling_price", "480000")
    rows = SalePayment.objects.filter(business=biz, reference=f"sale:Sale:{sale.pk}").order_by("pk")
    assert [(r.amount, r.is_reversed) for r in rows] == [(Decimal("500000"), True), (Decimal("480000"), False)]
    assert _book_total(biz) == Decimal("480000")
    PA.reverse(biz, f"sale:Sale:{sale.pk}", created_by=manager, reason="returned")
    assert _book_total(biz) == Decimal("0")


def test_split_payment_is_refused_and_nothing_changes(shop):
    biz, manager, loc = shop
    item, sale = _sold_phone(biz, loc, manager, "356938035643805")
    CashBankTransaction.objects.filter(business=biz).delete()
    PA.record(biz, f"sale:Sale:{sale.pk}",
              PA.validate(Decimal("500000"), {"cash": Decimal("300000"), "airtel_money": Decimal("200000")}),
              created_by=manager)
    svc = CorrectionService(business=biz, user=manager)
    batch = svc.create_batch(vertical="phones", reason="Wrong price").batch
    svc.add_items(batch=batch, items=[{"entity_label": "phone_sale", "object_id": item.pk,
                                       "field_name": "selling_price", "new_value": "450000"}])
    svc.apply_batch(batch)
    item.refresh_from_db()
    sale.refresh_from_db()
    assert item.selling_price == sale.price == Decimal("500000")    # the item's correction was undone
    assert _book_total(biz) == Decimal("500000")
    failed = batch.items.get()
    assert "Rollback Sale" in failed.error and failed.applied_at is None
    batch.refresh_from_db()
    assert batch.status == CorrectionStatus.APPLIED                 # batch recorded, failure reported
