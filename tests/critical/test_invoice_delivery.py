"""Invoices are emailed without fail, listed in billing history and downloadable."""
from decimal import Decimal

import pytest
from django.core import mail

from billing import invoice_mail
from billing.models import BusinessSubscription, Invoice, InvoiceItem, SubscriptionPlan
from tests.helpers.tenant_setup import make_business, make_membership, make_user

pytestmark = pytest.mark.critical


@pytest.fixture
def paid_invoice(db):
    user = make_user(email="billing.manager@example.com", password="Bill-2026-check!")
    business = make_business(created_by=user, name="Billing Check Store", slug="billing-check")
    make_membership(business=business, user=user, role="MANAGER")
    plan = SubscriptionPlan.objects.create(code="bill-check", name="Growth", amount=Decimal("25000.00"),
                                           currency="MWK")
    sub = BusinessSubscription.start_trial(business=business, plan=plan, days=30)
    inv = Invoice.objects.create(business=business, subscription=sub, created_by=user, currency="MWK",
                                 status=Invoice.Status.PAID, provider_reference="pc-check-1")
    InvoiceItem.objects.create(invoice=inv, description="Growth — Monthly", qty=Decimal("1"),
                               unit_price=Decimal("25000.00"))
    inv.recalc_totals(save=True)
    Invoice.objects.filter(pk=inv.pk).update(paid_at=inv.created_at)
    inv.refresh_from_db()
    return user, business, inv


def test_unsent_invoice_is_retried_and_sent_once(paid_invoice):
    user, business, inv = paid_invoice
    mail.outbox.clear()
    assert invoice_mail.send_pending(business=business) == 1
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [user.email]
    assert "25,000" in mail.outbox[0].body                    # money with separators
    assert invoice_mail.send_pending(business=business) == 0  # not sent twice
    assert len(mail.outbox) == 1


def test_billing_history_lists_and_downloads_invoices(client, paid_invoice):
    user, business, inv = paid_invoice
    client.force_login(user)
    session = client.session
    session["active_business_id"] = business.id
    session.save()
    mail.outbox.clear()

    page = client.get("/billing/invoices/")
    assert page.status_code == 200
    html = page.content.decode()
    assert inv.number in html
    assert f"/billing/invoice/{inv.pk}/download/" in html
    assert len(mail.outbox) == 1          # opening billing history sends anything still unsent

    pdf = client.get(f"/billing/invoice/{inv.pk}/download/")
    assert pdf.status_code == 200
    assert pdf["Content-Type"].startswith("application/pdf")
    body = b"".join(pdf.streaming_content)
    pdf.close()  # FileResponse keeps the file open until closed
    assert body[:4] == b"%PDF"


def test_manager_can_email_invoice_again(client, paid_invoice):
    user, business, inv = paid_invoice
    invoice_mail.send_now(inv.pk)
    client.force_login(user)
    session = client.session
    session["active_business_id"] = business.id
    session.save()
    mail.outbox.clear()
    r = client.post(f"/billing/invoice/{inv.pk}/send/")
    assert r.status_code in (200, 302)
    assert len(mail.outbox) == 1           # a deliberate re-send goes out even if sent before
