"""Month-end attendance job: one saved summary per business per month, however often it runs."""
from __future__ import annotations

import logging

from celery import shared_task

log = logging.getLogger(__name__)


@shared_task
def close_last_month(email: bool = False) -> dict:
    from inventory.models_attendance import TimeLog
    from inventory.services import attendance_policy as P
    from inventory.services import attendance_report as R
    from tenants.models import Business

    out = {"saved": 0, "already": 0, "failed": 0}
    if not R.enabled():
        return out
    y, m = R.previous_month()
    start, end = R.month_window(y, m)
    ids = (TimeLog.objects.filter(ts__gte=start, ts__lt=end, business__isnull=False).order_by()
           .values_list("business_id", flat=True).distinct())
    for bid in list(ids):
        try:
            P.sync(bid, start, end)
            row, made = R.close_month(bid, y, m)
            out["saved" if made else "already"] += 1
            if email:
                _tell_managers(Business.objects.get(pk=bid), row, start)
        except Exception:  # one business never stops the others
            out["failed"] += 1
            log.exception("attendance month end failed for business %s", bid)
    return out


def _tell_managers(business, row, start):
    from notifications.services import send_important_alert

    send_important_alert(
        business, f"Attendance for {start:%B %Y} is ready",
        f"The attendance summary for {start:%B %Y} is saved. Sign in to Emajinet and open Time Logs, then Reports, "
        "to check it before payroll.", dedupe_key=f"ATT_MONTH:{business.id}:{row.year}-{row.month}")
