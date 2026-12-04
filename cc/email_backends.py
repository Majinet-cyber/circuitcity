"""
Django email backend that delivers through Sender.net, with the previous
provider (SendGrid via anymail, or console locally) kept as fallback.

Every existing flow (verification, password reset, welcome, receipts,
reports, owner alerts...) already goes through django.core.mail, so
switching EMAIL_BACKEND is the whole integration: auth and password-reset
logic are untouched.

Sender's transactional endpoint takes one recipient per call, so each
To/Cc/Bcc address gets its own send with its own idempotency key (derived
from the message, so a retry of the same message is not delivered twice).
"""
from __future__ import annotations

import hashlib
import logging
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.base import BaseEmailBackend

from cc.services.sender_client import SenderClient, SenderError, idempotency_key, is_configured, _mask

logger = logging.getLogger("emajinet.sender")


def _html_of(message) -> str:
    for content, mimetype in getattr(message, "alternatives", None) or []:
        if mimetype == "text/html":
            return content
    if getattr(message, "content_subtype", "") == "html":
        return message.body
    return ""


def _message_key(message, to_email: str) -> str:
    msg_id = (message.extra_headers or {}).get("Message-ID") or (message.extra_headers or {}).get("X-Idempotency-Key")
    if msg_id:
        return idempotency_key("msg", msg_id, to_email)
    digest = hashlib.sha256(((message.body or "") + _html_of(message)).encode("utf-8")).hexdigest()
    return idempotency_key("msg", message.from_email, to_email, message.subject, digest)


class SenderEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self._client = None
        self._fallback_path = getattr(settings, "EMAIL_FALLBACK_BACKEND", "") or ""

    def _sender(self):
        if self._client is None:
            self._client = SenderClient()
        return self._client

    def _fallback(self, message) -> bool:
        if not self._fallback_path or self._fallback_path.endswith("SenderEmailBackend"):
            return False
        try:
            conn = get_connection(self._fallback_path, fail_silently=False)
            return bool(conn.send_messages([message]))
        except Exception as exc:
            # Say why (e.g. "SendGrid API response 401"): a silent fallback hid
            # that both providers were refusing mail.
            logger.error("fallback email backend %s failed: %s", self._fallback_path.rsplit(".", 2)[-2],
                         str(exc)[:200])
            return False

    def _send_one(self, message) -> bool:
        if getattr(message, "attachments", None):
            # Sender only accepts attachments by URL; file attachments stay on the old provider.
            return self._fallback(message)
        html = _html_of(message)
        text = message.body if getattr(message, "content_subtype", "plain") != "html" else ""
        from_name, from_email = parseaddr(message.from_email or settings.DEFAULT_FROM_EMAIL)
        recipients = list(dict.fromkeys(message.recipients()))
        if not recipients:
            return False
        headers = {k: v for k, v in (message.extra_headers or {}).items()
                   if k.lower() in {"list-unsubscribe", "list-unsubscribe-post", "x-entity-ref-id"}}
        delivered = 0
        for raw in recipients:
            name, addr = parseaddr(raw)
            try:
                self._sender().send_transactional(
                    to_email=addr, to_name=name, subject=message.subject, html=html, text=text,
                    from_email=from_email or None, from_name=from_name or None,
                    headers=headers or None, idem_key=_message_key(message, addr),
                )
                delivered += 1
            except SenderError as exc:
                logger.warning("sender delivery to %s failed (%s); trying fallback", _mask(addr), exc.status)
                single = message.__class__.__new__(message.__class__)
                single.__dict__.update(message.__dict__)
                single.to, single.cc, single.bcc = [raw], [], []
                if self._fallback(single):
                    delivered += 1
                elif not self.fail_silently:
                    raise
        return delivered > 0

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        if not is_configured():
            # Sender switched off or token missing: behave exactly like the old provider.
            sent = 0
            for m in email_messages:
                sent += 1 if self._fallback(m) else 0
            return sent
        sent = 0
        for message in email_messages:
            try:
                if self._send_one(message):
                    sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
                logger.exception("email send failed")
        return sent
