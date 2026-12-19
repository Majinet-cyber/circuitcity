"""
Invoice emails that are actually delivered.

Production runs one web service and no Celery worker, so tasks queued with
.delay() were never executed (or the call failed and was swallowed), and one
path imported a module that does not exist. Here the existing task body
(billing.tasks.send_invoice_paid_email) runs in-process once the payment
transaction has committed, and anything that still did not go out is retried
the next time the business opens its billing pages
(or by `manage.py send_pending_invoice_emails`).
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 10


def send_now(invoice_id, *, force: bool = False) -> dict:
    """Send the "invoice paid" email for this invoice now. Never raises."""
    from billing import tasks

    try:
        result = tasks.send_invoice_paid_email.run(invoice_id, force=force)
        return result if isinstance(result, dict) else {"status": "sent"}
    except Exception as exc:  # includes celery Retry raised by the task on SMTP errors
        logger.warning("Invoice %s email not sent yet: %s", invoice_id, exc)
        return {"status": "error", "message": str(exc)[:200]}


def dispatch(invoice) -> None:
    """Send after the surrounding transaction commits (or immediately outside one)."""
    invoice_id = invoice.pk
    transaction.on_commit(lambda: send_now(invoice_id))


def send_pending(*, business=None, max_age_days: int = 90, limit: int = 20) -> int:
    """Retry paid invoices whose email has not gone out. Returns how many were sent."""
    from billing.models import Invoice

    qs = Invoice.objects.filter(status=Invoice.Status.PAID, email_sent_at__isnull=True,
                                paid_at__gte=timezone.now() - timedelta(days=max_age_days))
    qs = qs.filter(email_send_attempts__lt=MAX_ATTEMPTS)
    if business is not None:
        qs = qs.filter(business=business)
    sent = 0
    for inv_id in qs.order_by("paid_at").values_list("pk", flat=True)[:limit]:
        if send_now(inv_id).get("status") == "sent":
            sent += 1
    return sent
