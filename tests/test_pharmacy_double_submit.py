"""Pharmacy sell pages send a receipt_ref so a double submit records one sale."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from inventory.models import MerchProduct
from inventory.models_pharmacy import PharmacyBatch, PharmacySale
from tenants.models import Business, Membership


@pytest.fixture
def pharmacy(db):
    biz = Business.objects.create(name="Double Tap Pharmacy", business_kind="pharmacy", status="ACTIVE")
    user = get_user_model().objects.create_user("dt_pharm", "dt_pharm@example.com", "pw-12345!")
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    prod = MerchProduct.objects.create(
        business=biz, name="Paracetamol", kind="pharmacy", category="tablets_capsules",
        cost_price=Decimal("150.00"), selling_price=Decimal("200.00"), quantity_in_stock=0,
    )
    batch = PharmacyBatch.objects.create(
        business=biz, merch_product=prod, batch_number="B-1", quantity=10,
        cost_price=Decimal("150.00"), selling_price=Decimal("200.00"),
        received_date=timezone.localdate(),
    )
    c = Client()
    c.force_login(user)
    return biz, batch, c


def test_sell_form_renders_a_receipt_ref(pharmacy):
    _, _, c = pharmacy
    r = c.get(reverse("pharmacy:sell"))
    assert r.status_code == 200
    assert b'name="receipt_ref" value="' in r.content
    assert b'name="receipt_ref" value=""' not in r.content


def test_double_submit_records_one_sale(pharmacy):
    biz, batch, c = pharmacy
    form = {"batch_id": batch.pk, "quantity": "2", "payment_method": "CASH", "receipt_ref": "DBLTAP0001"}
    c.post(reverse("pharmacy:sell"), form)
    c.post(reverse("pharmacy:sell"), form)
    assert PharmacySale.objects.filter(business=biz, receipt_ref="DBLTAP0001").count() == 1
    batch.refresh_from_db()
    assert batch.quantity == 8


def test_simple_cart_sends_receipt_ref(pharmacy):
    _, _, c = pharmacy
    r = c.get(reverse("pharmacy:sell_simple"))
    assert r.status_code == 200
    body = r.content.decode()
    assert "receipt_ref: pharmacyReceiptRef" in body
    assert "let pharmacyReceiptRef = '" in body and "let pharmacyReceiptRef = ''" not in body
