"""HQ Messaging: bulk SMS, airtime, data bundles (Africa's Talking) and bulk email.
HQ admins only. Airtime and data spend real money from the Emajinet Africa's Talking
wallet, so each needs an explicit confirmation and a one-time form key."""
from __future__ import annotations

from django.contrib import messages
from django.shortcuts import redirect, render

from hq.permissions import hq_admin_required
from integrations import africastalking as at
from integrations.models import OutboundMessage


def _lines(text):
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


@hq_admin_required
def messaging(request):
    tab = request.GET.get("tab") or request.POST.get("tab") or "sms"
    if request.method == "POST":
        p, user = request.POST, request.user
        try:
            if tab == "sms":
                numbers, bad = at.parse_numbers(p.get("numbers", ""))
                if bad:
                    raise at.ATError(f"Fix these numbers first: {', '.join(bad[:5])}")
                r = at.send_sms(numbers, p.get("message", ""), user=user)
                msg = f"SMS: {r.sent} sent, {r.failed} failed."
            elif tab == "airtime":
                if p.get("confirm") != "yes":
                    raise at.ATError("Tick the box to confirm you are sending airtime (real money).")
                rows = []
                for ln in _lines(p.get("rows")):
                    parts = [x.strip() for x in ln.replace(";", ",").split(",")]
                    if len(parts) != 2:
                        raise at.ATError(f"Use 'phone, amount' on each line: {ln!r}")
                    rows.append((parts[0], parts[1]))
                r = at.send_airtime(rows, idempotency_key=p.get("key", ""), user=user)
                msg = f"Airtime: {r.sent} sent, {r.failed} failed." + (f" {r.error}" if r.error else "")
            elif tab == "data":
                if p.get("confirm") != "yes":
                    raise at.ATError("Tick the box to confirm you are sending data bundles (real money).")
                numbers, bad = at.parse_numbers(p.get("numbers", ""))
                if bad:
                    raise at.ATError(f"Fix these numbers first: {', '.join(bad[:5])}")
                rows = [(n, p.get("quantity"), p.get("unit"), p.get("validity")) for n in numbers]
                r = at.send_data(rows, idempotency_key=p.get("key", ""), user=user)
                msg = f"Data: {r.sent} queued, {r.failed} failed." + (f" {r.error}" if r.error else "")
            elif tab == "email":
                addrs = [a for a in (p.get("emails", "").replace(",", "\n").split()) if a]
                r = at.send_bulk_email(addrs, p.get("subject", ""), p.get("message", ""), user=user)
                msg = f"Email: {r.sent} sent, {r.failed} failed."
            else:
                raise at.ATError("Unknown tab.")
            (messages.success if r.ok else messages.warning)(request, msg)
        except at.ATError as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?tab={tab}")
    return render(request, "hq/messaging.html", {
        "tab": tab, "key": at.new_key(), "enabled": at.enabled(), "configured": at.configured(),
        "sandbox": at.is_sandbox(), "log": OutboundMessage.objects.select_related("created_by")[:40],
        "units": at.DATA_UNITS, "validities": at.DATA_VALIDITY,
        "airtime_today": at.airtime_sent_today(),
    })
