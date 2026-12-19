"""Billing reconciliation opens for staff and lists only payments no paid invoice accounts for."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from billing.models import Invoice, PaymentTransaction
from inventory.models import Location
from tenants.models import Business

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _payment(biz, loc, ref, status=PaymentTransaction.Status.SUCCESS):
    return PaymentTransaction.objects.create(business=biz, location=loc, provider="paychangu", tx_ref=ref,
                                             amount=Decimal("20000.00"), currency="MWK", status=status)


def test_dashboard_opens_and_matches_by_reference(client):
    staff = get_user_model().objects.create_user(username="rec-st", email="rec-st@example.com",
                                                 password="Rec-pass-2026!", is_staff=True)
    biz = Business.objects.create(name="Rec Shop", business_kind="phones")
    loc = Location.objects.filter(business=biz).first() or Location.objects.create(business=biz, name="Main")
    _payment(biz, loc, "ref-matched")
    _payment(biz, loc, "ref-orphan")
    _payment(biz, loc, "ref-pending", status=PaymentTransaction.Status.PENDING)
    inv = Invoice.objects.create(business=biz, status="paid", paid_at=timezone.now(),
                                 provider_reference="ref-matched")
    Invoice.objects.filter(pk=inv.pk).update(total=Decimal("20000"))

    client.force_login(staff)
    r = client.get(reverse("billing:reconciliation_dashboard"), {"days": "abc"})
    assert r.status_code == 200
    assert [t.tx_ref for t in r.context["unmatched_transactions"]] == ["ref-orphan"]
    assert r.context["invoice_stats"]["total_amount"] == Decimal("20000")
    assert r.context["days"] == 7
