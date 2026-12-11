"""Africa's Talking client: bulk SMS, airtime, mobile data bundles; plus bulk email through
Emajinet's own email backend (Africa's Talking has no email service).

Configuration (environment, never in code):
    EMAJINET_AFRICASTALKING=1          master switch (default off)
    AFRICASTALKING_USERNAME            app username ("sandbox" selects the sandbox hosts)
    AFRICASTALKING_API_KEY             API key for that app
    AFRICASTALKING_SENDER_ID           optional approved sender ID / short code
    AFRICASTALKING_DATA_PRODUCT        product name for mobile data
    AFRICASTALKING_CURRENCY            default MWK
    AFRICASTALKING_AIRTIME_MAX         max airtime per recipient (default 5000)
    AFRICASTALKING_AIRTIME_DAILY_MAX   max airtime total per day, all senders (default 50000)
    AFRICASTALKING_CALLBACK_TOKEN      secret path token for USSD / delivery callbacks

Request shapes follow the official africastalking-python SDK (Service.py, SMS.py,
Airtime.py, MobileData.py). Every send is logged in OutboundMessage; airtime and data use a
unique idempotency key so a retried or double-clicked request never pays twice.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

log = logging.getLogger(__name__)

LIVE_API = "https://api.africastalking.com"
SANDBOX_API = "https://api.sandbox.africastalking.com"
LIVE_BUNDLES = "https://bundles.africastalking.com"
SANDBOX_BUNDLES = "https://bundles.sandbox.africastalking.com"
PHONE_RE = re.compile(r"^\+\d{1,3}\d{3,}$")  # same check as the official SDK
DATA_UNITS = ("MB", "GB")
DATA_VALIDITY = ("Day", "Week", "Month")
SMS_BATCH = 100
TIMEOUT = 20


class ATError(Exception):
    """Configuration, validation or provider error. Message is safe to show staff."""


@dataclass
class Result:
    ok: bool
    sent: int = 0
    failed: int = 0
    cost: str = ""
    log_ids: list = field(default_factory=list)
    detail: list = field(default_factory=list)
    error: str = ""


# ------------------------------------------------------------------ configuration
def _cfg(name, default=""):
    return (getattr(settings, name, None) or default)


def enabled() -> bool:
    return bool(getattr(settings, "EMAJINET_AFRICASTALKING", False))


def configured() -> bool:
    return bool(_cfg("AFRICASTALKING_USERNAME") and _cfg("AFRICASTALKING_API_KEY"))


def is_sandbox() -> bool:
    return _cfg("AFRICASTALKING_USERNAME") == "sandbox"


def api_base() -> str:
    return SANDBOX_API if is_sandbox() else LIVE_API


def bundles_base() -> str:
    return SANDBOX_BUNDLES if is_sandbox() else LIVE_BUNDLES


def _require():
    if not enabled():
        raise ATError("Africa's Talking is switched off (EMAJINET_AFRICASTALKING).")
    if not configured():
        raise ATError("Africa's Talking username / API key are not set.")


def _headers(json_body=False, idempotency_key=""):
    h = {"Accept": "application/json", "apiKey": _cfg("AFRICASTALKING_API_KEY"),
         "User-Agent": "emajinet/2.0"}
    if json_body:
        h["Content-Type"] = "application/json"
    if idempotency_key:
        h["Idempotency-Key"] = idempotency_key
    return h


def _post(url, *, data=None, body=None, idempotency_key=""):
    try:
        res = requests.post(url, data=body if body is not None else data,
                            headers=_headers(body is not None, idempotency_key), timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise ATError(f"Could not reach Africa's Talking: {exc.__class__.__name__}") from exc
    text = res.text or ""
    if not 200 <= res.status_code < 300:
        raise ATError(f"Africa's Talking returned {res.status_code}: {text[:200]}")
    try:
        return res.json()
    except ValueError:
        return {"raw": text[:500]}


# ------------------------------------------------------------------ phone numbers
def normalize_msisdn(raw: str, default_country: str = "265") -> str:
    """'0991 234 567' -> '+265991234567'. Raises ATError when it can't be a phone number."""
    s = re.sub(r"[\s\-().]", "", str(raw or ""))
    if s.startswith("00"):
        s = "+" + s[2:]
    elif s.startswith("0"):
        s = f"+{default_country}{s[1:]}"
    elif not s.startswith("+") and s.startswith(default_country) and len(s) >= 11:
        s = "+" + s
    elif not s.startswith("+") and len(s) == 9:
        s = f"+{default_country}{s}"
    if not PHONE_RE.match(s):
        raise ATError(f"Not a phone number: {raw!r}")
    return s


def parse_numbers(text: str) -> tuple[list[str], list[str]]:
    """Split pasted numbers (commas, spaces, new lines); return (valid unique, rejected)."""
    good, bad = [], []
    for part in re.split(r"[,;\n\r\t]+", text or ""):
        part = part.strip()
        if not part:
            continue
        try:
            n = normalize_msisdn(part)
            if n not in good:
                good.append(n)
        except ATError:
            bad.append(part)
    return good, bad


# ------------------------------------------------------------------ logging
def _log(kind, *, business=None, user=None, recipients=0, summary="", amount=None, idempotency_key=None,
         status="pending"):
    from integrations.models import OutboundMessage

    return OutboundMessage.objects.create(
        kind=kind, business=business, created_by=user if getattr(user, "pk", None) else None,
        recipients=recipients, summary=summary[:300], amount=amount, status=status,
        idempotency_key=idempotency_key or None)


def _finish(entry, *, status, response=None, cost="", provider_ref="", error=""):
    entry.status = status
    entry.response = response if isinstance(response, (dict, list)) else {"raw": str(response)[:500]}
    entry.cost = (cost or "")[:60]
    entry.provider_ref = (provider_ref or "")[:120]
    entry.error = (error or "")[:500]
    entry.completed_at = timezone.now()
    entry.save(update_fields=["status", "response", "cost", "provider_ref", "error", "completed_at"])


# ------------------------------------------------------------------ SMS
def send_sms(recipients, message: str, *, sender_id: str = "", business=None, user=None) -> Result:
    """Bulk SMS. recipients: iterable of phone numbers (any common Malawi format)."""
    _require()
    message = (message or "").strip()
    if not message:
        raise ATError("Message is empty.")
    numbers = []
    for r in recipients:
        n = normalize_msisdn(r)
        if n not in numbers:
            numbers.append(n)
    if not numbers:
        raise ATError("No recipients.")
    sender = sender_id or _cfg("AFRICASTALKING_SENDER_ID")
    out = Result(ok=True)
    for i in range(0, len(numbers), SMS_BATCH):
        batch = numbers[i:i + SMS_BATCH]
        entry = _log("sms", business=business, user=user, recipients=len(batch), summary=message)
        out.log_ids.append(entry.pk)
        data = {"username": _cfg("AFRICASTALKING_USERNAME"), "to": ",".join(batch), "message": message,
                "bulkSMSMode": 1}
        if sender:
            data["from"] = sender
        try:
            resp = _post(f"{api_base()}/version1/messaging", data=data)
        except ATError as exc:
            _finish(entry, status="failed", error=str(exc))
            out.ok, out.error, out.failed = False, str(exc), out.failed + len(batch)
            continue
        rows = ((resp or {}).get("SMSMessageData") or {}).get("Recipients") or []
        sent = [r for r in rows if str(r.get("status", "")).lower() in ("success", "sent", "submitted", "queued")
                or r.get("statusCode") in (100, 101, 102)]
        out.sent += len(sent)
        out.failed += len(batch) - len(sent)
        out.detail += [{"number": r.get("number"), "status": r.get("status"), "cost": r.get("cost"),
                        "messageId": r.get("messageId")} for r in rows]
        _finish(entry, status="sent" if sent and len(sent) == len(batch) else ("partial" if sent else "failed"),
                response=resp, cost=((resp or {}).get("SMSMessageData") or {}).get("Message", ""),
                provider_ref=",".join(str(r.get("messageId", "")) for r in sent[:5]))
    out.ok = out.ok and out.sent > 0
    return out


# ------------------------------------------------------------------ airtime
def _money(v) -> Decimal:
    try:
        d = Decimal(str(v).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ATError(f"Not an amount: {v!r}")
    if d <= 0 or d != d.quantize(Decimal("0.01")):
        raise ATError(f"Amount must be positive with at most 2 decimals: {v!r}")
    return d


def airtime_sent_today() -> Decimal:
    from integrations.models import OutboundMessage

    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return OutboundMessage.objects.filter(kind="airtime", created_at__gte=start).exclude(status="failed").aggregate(
        t=Sum("amount"))["t"] or Decimal("0")


def send_airtime(recipients, *, idempotency_key: str, currency: str = "", business=None, user=None) -> Result:
    """recipients: [(phone, amount)]. Same idempotency_key twice -> second call does nothing."""
    _require()
    if not idempotency_key:
        raise ATError("An idempotency key is required for airtime.")
    currency = (currency or _cfg("AFRICASTALKING_CURRENCY", "MWK")).upper()
    if len(currency) != 3:
        raise ATError("Currency must be a 3-letter code.")
    cap = _money(_cfg("AFRICASTALKING_AIRTIME_MAX", "5000"))
    daily = _money(_cfg("AFRICASTALKING_AIRTIME_DAILY_MAX", "50000"))
    items, total = [], Decimal("0")
    for phone, amount in recipients:
        amt = _money(amount)
        if amt > cap:
            raise ATError(f"{amt} {currency} is above the per-person limit of {cap}.")
        items.append({"phoneNumber": normalize_msisdn(phone), "amount": f"{currency} {amt}"})
        total += amt
    if not items:
        raise ATError("No recipients.")
    with transaction.atomic():
        if airtime_sent_today() + total > daily:
            raise ATError(f"Daily airtime limit of {daily} {currency} would be exceeded.")
        try:
            with transaction.atomic():
                entry = _log("airtime", business=business, user=user, recipients=len(items),
                             summary=", ".join(f"{i['phoneNumber']} {i['amount']}" for i in items[:10]),
                             amount=total, idempotency_key=idempotency_key)
        except IntegrityError:
            from integrations.models import OutboundMessage

            prior = OutboundMessage.objects.get(idempotency_key=idempotency_key)
            return Result(ok=prior.status in ("sent", "partial"), log_ids=[prior.pk],
                          error="Already processed (same request sent twice).")
    try:
        resp = _post(f"{api_base()}/version1/airtime/send",
                     data={"username": _cfg("AFRICASTALKING_USERNAME"), "recipients": json.dumps(items)},
                     idempotency_key=idempotency_key)
    except ATError as exc:
        _finish(entry, status="failed", error=str(exc))
        return Result(ok=False, failed=len(items), log_ids=[entry.pk], error=str(exc))
    rows = (resp or {}).get("responses") or []
    sent = [r for r in rows if str(r.get("status", "")).lower() in ("sent", "success")]
    err = (resp or {}).get("errorMessage") or ""
    status = "sent" if len(sent) == len(items) else ("partial" if sent else "failed")
    _finish(entry, status=status, response=resp, cost=str((resp or {}).get("totalDiscount", "")),
            provider_ref=",".join(str(r.get("requestId", "")) for r in sent[:5]),
            error="" if err in ("", "None") else err)
    return Result(ok=bool(sent), sent=len(sent), failed=len(items) - len(sent), log_ids=[entry.pk],
                  cost=str((resp or {}).get("totalAmount", "")), detail=rows,
                  error="" if sent else (err or "Not sent"))


# ------------------------------------------------------------------ mobile data bundles
def send_data(recipients, *, idempotency_key: str, product_name: str = "", business=None, user=None) -> Result:
    """recipients: [(phone, quantity, unit 'MB'|'GB', validity 'Day'|'Week'|'Month')]."""
    _require()
    if not idempotency_key:
        raise ATError("An idempotency key is required for data bundles.")
    product = product_name or _cfg("AFRICASTALKING_DATA_PRODUCT")
    if not product:
        raise ATError("Set AFRICASTALKING_DATA_PRODUCT (the product name from your Africa's Talking account).")
    items = []
    for phone, qty, unit, validity in recipients:
        try:
            q = float(qty)
        except (TypeError, ValueError):
            raise ATError(f"Not a quantity: {qty!r}")
        if q <= 0:
            raise ATError("Quantity must be above zero.")
        if unit not in DATA_UNITS:
            raise ATError(f"Unit must be one of {DATA_UNITS}.")
        if validity not in DATA_VALIDITY:
            raise ATError(f"Validity must be one of {DATA_VALIDITY}.")
        items.append({"phoneNumber": normalize_msisdn(phone), "quantity": q, "unit": unit, "validity": validity,
                      "metadata": {"source": "emajinet"}})
    if not items:
        raise ATError("No recipients.")
    try:
        with transaction.atomic():
            entry = _log("data", business=business, user=user, recipients=len(items),
                         summary=", ".join(f"{i['phoneNumber']} {i['quantity']:g}{i['unit']}/{i['validity']}"
                                           for i in items[:10]),
                         idempotency_key=idempotency_key)
    except IntegrityError:
        from integrations.models import OutboundMessage

        prior = OutboundMessage.objects.get(idempotency_key=idempotency_key)
        return Result(ok=prior.status in ("sent", "partial"), log_ids=[prior.pk],
                      error="Already processed (same request sent twice).")
    body = json.dumps({"username": _cfg("AFRICASTALKING_USERNAME"), "productName": product, "recipients": items})
    try:
        resp = _post(f"{bundles_base()}/mobile/data/request", body=body, idempotency_key=idempotency_key)
    except ATError as exc:
        _finish(entry, status="failed", error=str(exc))
        return Result(ok=False, failed=len(items), log_ids=[entry.pk], error=str(exc))
    rows = (resp or {}).get("entries") or []
    sent = [r for r in rows if str(r.get("status", "")).lower() in ("queued", "success", "sent")]
    _finish(entry, status="sent" if len(sent) == len(items) else ("partial" if sent else "failed"), response=resp,
            provider_ref=",".join(str(r.get("transactionId", "")) for r in sent[:5]))
    return Result(ok=bool(sent), sent=len(sent), failed=len(items) - len(sent), log_ids=[entry.pk], detail=rows,
                  error="" if sent else "Not sent")


# ------------------------------------------------------------------ bulk email (own backend)
def send_bulk_email(recipients, subject: str, body: str, *, business=None, user=None) -> Result:
    """One message per recipient (nobody sees other addresses) over one SMTP/API connection."""
    from django.core.mail import EmailMultiAlternatives, get_connection
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError

    subject, body = (subject or "").strip(), (body or "").strip()
    if not subject or not body:
        raise ATError("Subject and message are required.")
    addrs = []
    for r in recipients:
        r = (r or "").strip().lower()
        try:
            validate_email(r)
        except ValidationError:
            raise ATError(f"Not an email address: {r!r}")
        if r not in addrs:
            addrs.append(r)
    if not addrs:
        raise ATError("No recipients.")
    entry = _log("email", business=business, user=user, recipients=len(addrs), summary=subject)
    msgs = [EmailMultiAlternatives(subject, body, to=[a]) for a in addrs]
    try:
        sent = get_connection(fail_silently=False).send_messages(msgs) or 0
    except Exception as exc:  # provider down: record it, never crash the page
        _finish(entry, status="failed", error=f"{exc.__class__.__name__}: {str(exc)[:200]}")
        return Result(ok=False, failed=len(addrs), log_ids=[entry.pk], error="Email provider error.")
    _finish(entry, status="sent" if sent == len(addrs) else ("partial" if sent else "failed"),
            response={"sent": sent})
    return Result(ok=sent > 0, sent=sent, failed=len(addrs) - sent, log_ids=[entry.pk])


def new_key() -> str:
    return uuid.uuid4().hex
