"""HQ communications centre: compose, preview, test, approve and send emails
through Sender.net. HQ admins only (hq_admin_required)."""
from __future__ import annotations

import re

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from cc.services.sender_client import SenderError, is_configured
from hq.permissions import hq_admin_required
from notifications import comms
from notifications.models import CommsCampaign, CommsTemplate


def _audience_from_post(post) -> dict:
    return {
        "verticals": [v for v in post.getlist("verticals") if v],
        "subscription_statuses": [s for s in post.getlist("subscription_statuses") if s],
        "activity": post.get("activity", ""),
        "business_state": post.get("business_state", "active"),
        "emails": [e.strip() for e in re.split(r"[\s,;]+", post.get("emails", "")) if "@" in e][:200],
    }


@hq_admin_required
def comms_home(request):
    ready = comms.readiness()
    return render(request, "hq/comms/home.html", {
        "campaigns": CommsCampaign.objects.all()[:50],
        "templates": CommsTemplate.objects.all(),
        "sender_on": is_configured(),
        "bulk_on": bool(getattr(settings, "SENDER_BULK_ENABLED", False)) and not ready["paused"],
        "eligible_total": ready["audience"]["opted_in"],
        "ready": ready,
    })


@hq_admin_required
@require_POST
def comms_check_provider(request):
    result = comms.check_provider(force=True)
    (messages.success if result["state"] == "ok" else messages.warning)(request, result["detail"])
    return redirect("hq:comms_home")


@hq_admin_required
@require_POST
def comms_pause(request):
    """Emergency pause / resume. Pausing needs no reason; resuming must say why."""
    from hq.models import AdminAuditLog, PlatformSwitch

    turn_on = request.POST.get("action") == "pause"
    reason = (request.POST.get("reason") or "").strip()[:255]
    if not turn_on and not reason:
        messages.error(request, "Say why sending is safe to resume.")
        return redirect("hq:comms_home")
    switch, _ = PlatformSwitch.objects.get_or_create(key=PlatformSwitch.COMMS_BULK_PAUSED)
    before = {"is_on": switch.is_on, "reason": switch.reason}
    switch.is_on, switch.reason, switch.changed_by = turn_on, reason or "Emergency pause", request.user
    switch.save()
    AdminAuditLog.record(request.user, "COMMS_PAUSE" if turn_on else "COMMS_RESUME", target=switch,
                         before=before, after={"is_on": switch.is_on, "reason": switch.reason}, request=request)
    messages.success(request, "HQ email sending paused." if turn_on else "HQ email sending resumed.")
    return redirect("hq:comms_home")


@hq_admin_required
@require_http_methods(["GET", "POST"])
def comms_compose(request, pk: int | None = None):
    campaign = get_object_or_404(CommsCampaign, pk=pk) if pk else None
    if campaign and campaign.status != CommsCampaign.Status.DRAFT:
        return redirect("hq:comms_detail", pk=campaign.pk)

    if request.method == "POST":
        title = (request.POST.get("title") or "").strip()
        subject = (request.POST.get("subject") or "").strip()
        body = (request.POST.get("body") or "").strip()
        if not (title and subject and body):
            messages.error(request, "Add a name, a subject and the message.")
        else:
            campaign = campaign or CommsCampaign(created_by=request.user)
            campaign.title, campaign.subject, campaign.body = title, subject, body
            campaign.preheader = (request.POST.get("preheader") or "").strip()
            campaign.audience = _audience_from_post(request.POST)
            tpl_id = request.POST.get("template_id")
            campaign.template = CommsTemplate.objects.filter(pk=tpl_id).first() if tpl_id else None
            # Any edit after a test means the test no longer shows what will go out.
            campaign.test_sent_at = None
            campaign.save()
            if request.POST.get("save_template"):
                CommsTemplate.objects.update_or_create(
                    name=title[:120],
                    defaults={"subject": subject, "preheader": campaign.preheader, "body": body,
                              "created_by": request.user})
            messages.success(request, "Saved.")
            return redirect("hq:comms_detail", pk=campaign.pk)

    initial = {}
    tpl = CommsTemplate.objects.filter(pk=request.GET.get("template")).first() if request.GET.get("template") else None
    if tpl:
        initial = {"title": tpl.name, "subject": tpl.subject, "preheader": tpl.preheader, "body": tpl.body, "template_id": tpl.pk}
    src = campaign or initial
    form = {f: (getattr(src, f, "") if campaign else initial.get(f, "")) or "" for f in ("title", "subject", "preheader", "body")}
    opts = comms.audience_options()
    return render(request, "hq/comms/compose.html", {
        "campaign": campaign, "form": form, "templates": CommsTemplate.objects.all(),
        "template_id": initial.get("template_id") or (campaign.template_id if campaign else ""),
        "verticals": opts["verticals"], "subscription_statuses": opts["subscription_statuses"],
        "activity_options": opts["activity"], "business_state_options": opts["business_state"],
        "audience": (campaign.audience if campaign else {}) or {},
    })


@hq_admin_required
def comms_detail(request, pk: int):
    campaign = get_object_or_404(CommsCampaign, pk=pk)
    recipients = comms.eligible_recipients(campaign.audience) if campaign.status == CommsCampaign.Status.DRAFT else []
    return render(request, "hq/comms/detail.html", {
        "campaign": campaign,
        "recipient_count": len(recipients),
        "sample": recipients[:10],
        "test_addresses": comms.allowed_test_addresses(request.user),
        "sender_on": is_configured(),
        "bulk_on": bool(getattr(settings, "SENDER_BULK_ENABLED", False)),
        "limit": getattr(settings, "SENDER_MAX_CAMPAIGN_RECIPIENTS", 2000),
    })


@hq_admin_required
def comms_preview(request, pk: int):
    """The branded email as one sample recipient sees it (in an iframe)."""
    campaign = get_object_or_404(CommsCampaign, pk=pk)
    _s, html, _t = comms.render_email(subject=campaign.subject, preheader=campaign.preheader,
                                      body=campaign.body, values=comms.sample_values(),
                                      unsubscribe=comms.SITE + "/")
    resp = HttpResponse(html)
    resp["X-Frame-Options"] = "SAMEORIGIN"
    resp["Content-Security-Policy"] = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'self'"
    return resp


@hq_admin_required
@require_POST
def comms_test(request, pk: int):
    campaign = get_object_or_404(CommsCampaign, pk=pk)
    try:
        comms.send_test(campaign, to=request.POST.get("to", ""), by_user=request.user)
        messages.success(request, f"Test sent to {campaign.test_sent_to}. Check it on a phone and a computer.")
    except ValueError as exc:
        messages.error(request, str(exc))
    except Exception:
        messages.error(request, "The test email could not be sent. Check the email settings and try again.")
    return redirect("hq:comms_detail", pk=pk)


@hq_admin_required
@require_POST
def comms_send(request, pk: int):
    campaign = get_object_or_404(CommsCampaign, pk=pk)
    try:
        n = comms.send_campaign(campaign, approved_by=request.user, typed_count=request.POST.get("confirm_count", ""))
        messages.success(request, f"Sent to {n} people through Sender.net.")
    except comms.CampaignBlocked as exc:
        messages.error(request, str(exc))
    return redirect("hq:comms_detail", pk=pk)


@hq_admin_required
@require_POST
def comms_refresh(request, pk: int):
    campaign = get_object_or_404(CommsCampaign, pk=pk)
    try:
        comms.refresh_stats(campaign)
        messages.success(request, "Delivery figures updated.")
    except SenderError:
        messages.error(request, "Sender.net did not answer. Try again in a minute.")
    return redirect("hq:comms_detail", pk=pk)


@hq_admin_required
@require_POST
def comms_cancel(request, pk: int):
    campaign = get_object_or_404(CommsCampaign, pk=pk, status=CommsCampaign.Status.DRAFT)
    campaign.status = CommsCampaign.Status.CANCELLED
    campaign.save(update_fields=["status", "updated_at"])
    messages.success(request, "Draft discarded.")
    return redirect("hq:comms_home")
