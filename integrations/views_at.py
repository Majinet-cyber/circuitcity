"""Africa's Talking callbacks: USSD menu and SMS delivery reports.

Africa's Talking does not sign callbacks, so the URL carries a secret token
(AFRICASTALKING_CALLBACK_TOKEN). No token configured -> 404. The USSD menu is public by
nature (anyone can dial), so it never reveals business data: info, call-back request,
and an app link by SMS (rate limited per phone).
"""
from __future__ import annotations

import hmac
import logging

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from integrations import africastalking as at
from integrations.models import WebhookEvent

log = logging.getLogger(__name__)
APP_URL = "https://www.emajinet.africa"


def _check_token(token: str):
    expected = getattr(settings, "AFRICASTALKING_CALLBACK_TOKEN", "") or ""
    if not expected or not hmac.compare_digest(str(token), expected):
        raise Http404


def _ussd(text: str) -> HttpResponse:
    return HttpResponse(text, content_type="text/plain; charset=utf-8")


def ussd_reply(text: str, phone: str) -> str:
    """Pure menu logic: returns the 'CON ...' / 'END ...' reply for the digits typed so far."""
    steps = [s for s in (text or "").split("*") if s != ""]
    if not steps:
        return ("CON Welcome to Emajinet\n1. What is Emajinet?\n2. Request a call back\n"
                "3. Get the app link by SMS")
    first = steps[0]
    if first == "1":
        return ("END Emajinet runs your shop: sales, stock, money and staff on your phone. "
                "Start free at emajinet.africa")
    if first == "2":
        return "END Thank you. Our team will call you back soon."
    if first == "3":
        return "END We are sending you the link by SMS."
    return "END Sorry, that is not on the menu."


@csrf_exempt
@require_POST
def ussd_callback(request, token: str):
    _check_token(token)
    p = request.POST
    phone, text = p.get("phoneNumber", "")[:20], p.get("text", "")[:160]
    reply = ussd_reply(text, phone)
    steps = [s for s in text.split("*") if s]
    if reply.startswith("END") and steps and steps[0] in ("2", "3"):
        WebhookEvent.objects.create(source="africastalking", event_type=f"ussd_option_{steps[0]}",
                                    payload={"sessionId": p.get("sessionId", "")[:80], "phoneNumber": phone,
                                             "serviceCode": p.get("serviceCode", "")[:20],
                                             "networkCode": p.get("networkCode", "")[:10]},
                                    status="processed")
        if steps[0] == "3" and cache.add(f"at:ussd:link:{phone}", 1, 60 * 60 * 24):
            try:
                at.send_sms([phone], f"Emajinet: start free at {APP_URL}")
            except at.ATError as exc:
                log.warning("USSD link SMS not sent: %s", exc)
    return _ussd(reply)


@csrf_exempt
@require_POST
def sms_delivery_report(request, token: str):
    _check_token(token)
    p = request.POST
    WebhookEvent.objects.create(source="africastalking", event_type="sms_delivery",
                                payload={k: p.get(k, "")[:120] for k in
                                         ("id", "status", "phoneNumber", "networkCode", "failureReason",
                                          "retryCount")},
                                status="processed")
    return JsonResponse({"ok": True})
