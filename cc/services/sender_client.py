"""
Sender.net API client (server side only).

- The API token is read from settings at call time and never logged.
- Every request has a connect/read timeout.
- Retries: 429 (honours Retry-After, capped) and 5xx / connection errors,
  but a POST is only retried when it carries an Idempotency-Key, so a
  retry can never deliver the same email twice.
- Logs carry the endpoint, status and a short reason, never the email
  body, the subject or the token.
"""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

import requests
from django.conf import settings

logger = logging.getLogger("emajinet.sender")

DEFAULT_API_URL = "https://api.sender.net/v2"
MAX_RETRY_AFTER = 10  # seconds; never park a request thread longer than this


class SenderError(Exception):
    """A Sender.net call failed. `status` is the HTTP status (0 = network)."""

    def __init__(self, message: str, status: int = 0, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class SenderNotConfigured(SenderError):
    pass


@dataclass
class SenderResult:
    ok: bool
    status: int
    data: dict = field(default_factory=dict)
    replayed: bool = False


def sender_config() -> dict:
    return {
        "enabled": bool(getattr(settings, "SENDER_ENABLED", False)),
        "token": (getattr(settings, "SENDER_API_TOKEN", "") or "").strip(),
        "api_url": (getattr(settings, "SENDER_API_URL", "") or DEFAULT_API_URL).rstrip("/"),
        "from_email": getattr(settings, "SENDER_FROM_EMAIL", "") or "no-reply@emajinet.africa",
        "from_name": getattr(settings, "SENDER_FROM_NAME", "") or "Emajinet",
        "timeout": float(getattr(settings, "SENDER_TIMEOUT_SECONDS", 10) or 10),
        "retries": int(getattr(settings, "SENDER_MAX_RETRIES", 2) or 0),
    }


def is_configured() -> bool:
    c = sender_config()
    return c["enabled"] and bool(c["token"])


def idempotency_key(*parts: Any) -> str:
    """Stable key (<=255 chars) for one logical send."""
    raw = "|".join(str(p) for p in parts)
    return "em-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _mask(email: str) -> str:
    """j***@example.com: enough to trace a delivery, not to read a list."""
    try:
        local, domain = email.split("@", 1)
    except ValueError:
        return "***"
    return f"{local[:1]}***@{domain}"


class SenderClient:
    def __init__(self, token: str | None = None, api_url: str | None = None,
                 timeout: float | None = None, retries: int | None = None,
                 session: requests.Session | None = None, sleep=time.sleep):
        c = sender_config()
        self.token = (token if token is not None else c["token"]).strip()
        self.api_url = (api_url or c["api_url"]).rstrip("/")
        self.timeout = timeout or c["timeout"]
        self.retries = c["retries"] if retries is None else retries
        self.session = session or requests.Session()
        self._sleep = sleep
        if not self.token:
            raise SenderNotConfigured("Sender.net API token is not set.")

    # ------------------------------------------------------------------ core
    def _request(self, method: str, path: str, *, json: dict | None = None,
                 params: dict | None = None, idem_key: str | None = None) -> SenderResult:
        url = f"{self.api_url}/{path.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if idem_key:
            headers["Idempotency-Key"] = idem_key[:255]
        safe_to_retry = method.upper() in {"GET", "DELETE"} or bool(idem_key)
        attempts = 1 + (self.retries if safe_to_retry else 0)

        last: SenderError | None = None
        for attempt in range(1, attempts + 1):
            try:
                resp = self.session.request(method, url, json=json, params=params,
                                            headers=headers, timeout=(5, self.timeout))
            except requests.RequestException as exc:
                last = SenderError(f"network error: {exc.__class__.__name__}", 0, True)
                logger.warning("sender %s %s network error (attempt %s/%s)", method, path, attempt, attempts)
                if attempt < attempts:
                    self._sleep(min(2 ** attempt, MAX_RETRY_AFTER))
                continue

            status = resp.status_code
            try:
                data = resp.json() if resp.content else {}
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {"data": data}

            if 200 <= status < 300:
                replayed = str(resp.headers.get("Idempotent-Replayed", "")).lower() == "true"
                logger.info("sender %s %s -> %s%s", method, path, status, " (replayed)" if replayed else "")
                return SenderResult(True, status, data, replayed)

            reason = str(data.get("message") or resp.reason or "error")[:200]
            retryable = status == 429 or status >= 500 or status == 409
            last = SenderError(f"Sender.net {status}: {reason}", status, retryable)
            logger.warning("sender %s %s -> %s %s (attempt %s/%s)", method, path, status, reason, attempt, attempts)
            if not retryable or attempt >= attempts:
                break
            wait = 2 ** attempt
            if status == 429:
                try:
                    wait = int(resp.headers.get("Retry-After") or wait)
                except ValueError:
                    pass
            self._sleep(min(max(wait, 1), MAX_RETRY_AFTER))

        assert last is not None
        raise last

    # ------------------------------------------------------- transactional
    def send_transactional(self, *, to_email: str, to_name: str = "", subject: str,
                           html: str = "", text: str = "", from_email: str | None = None,
                           from_name: str | None = None, variables: dict | None = None,
                           headers: dict | None = None, idem_key: str | None = None) -> SenderResult:
        c = sender_config()
        payload: dict[str, Any] = {
            "from": {"email": from_email or c["from_email"], "name": from_name or c["from_name"]},
            "to": {"email": to_email, "name": to_name or to_email},
            "subject": subject,
        }
        if html:
            payload["html"] = html
        if text:
            payload["text"] = text
        if variables:
            payload["variables"] = variables
        if headers:
            payload["headers"] = headers
        key = idem_key or idempotency_key("tx", to_email, subject, hashlib.sha256((html or text).encode()).hexdigest())
        res = self._request("POST", "message/send", json=payload, idem_key=key)
        logger.info("sender transactional to %s ok=%s", _mask(to_email), res.ok)
        return res

    # ------------------------------------------------------ subscribers
    def get_subscriber(self, email: str) -> dict | None:
        try:
            return self._request("GET", f"subscribers/{email}").data.get("data") or None
        except SenderError as exc:
            if exc.status == 404:
                return None
            raise

    def upsert_subscriber(self, *, email: str, firstname: str = "", lastname: str = "",
                          groups: Iterable[str] = (), fields: dict | None = None) -> SenderResult:
        payload: dict[str, Any] = {"email": email, "groups": list(groups), "trigger_automation": False}
        if firstname:
            payload["firstname"] = firstname
        if lastname:
            payload["lastname"] = lastname
        if fields:
            payload["fields"] = fields
        return self._request("POST", "subscribers", json=payload,
                             idem_key=idempotency_key("sub", email, ",".join(payload["groups"])))

    def add_to_group(self, group_id: str, emails: list[str]) -> SenderResult:
        return self._request("POST", f"subscribers/groups/{group_id}",
                             json={"subscribers": emails, "trigger_automation": False},
                             idem_key=idempotency_key("grp", group_id, *sorted(emails)))

    # ------------------------------------------------------------ groups
    def create_group(self, title: str) -> str:
        res = self._request("POST", "groups", json={"title": title[:120]},
                            idem_key=idempotency_key("group", title))
        data = res.data.get("data") or {}
        gid = data.get("id") if isinstance(data, dict) else None
        if not gid:
            raise SenderError("Sender.net did not return a group id.", res.status)
        return str(gid)

    # --------------------------------------------------------- campaigns
    def create_campaign(self, *, title: str, subject: str, html: str, groups: list[str],
                        preheader: str = "", from_name: str | None = None,
                        reply_to: str | None = None, idem_key: str | None = None) -> str:
        c = sender_config()
        payload = {
            "title": title[:200],
            "subject": subject,
            "from": from_name or c["from_name"],
            "reply_to": reply_to or getattr(settings, "SENDER_REPLY_TO", "") or c["from_email"],
            "preheader": preheader,
            "content_type": "html",
            "content": html,
            "groups": groups,
        }
        res = self._request("POST", "campaigns", json=payload,
                            idem_key=idem_key or idempotency_key("camp", title, subject))
        data = res.data.get("data") or {}
        cid = data.get("id") if isinstance(data, dict) else None
        if not cid:
            raise SenderError("Sender.net did not return a campaign id.", res.status)
        return str(cid)

    def send_campaign(self, campaign_id: str, idem_key: str | None = None) -> SenderResult:
        return self._request("POST", f"campaigns/{campaign_id}/send",
                             idem_key=idem_key or idempotency_key("send", campaign_id))

    def ping(self) -> SenderResult:
        """Cheapest authenticated read: proves the token works and the account is usable."""
        return self._request("GET", "groups", params={"limit": 1})

    def get_campaign(self, campaign_id: str) -> dict:
        return self._request("GET", f"campaigns/{campaign_id}").data.get("data") or {}
