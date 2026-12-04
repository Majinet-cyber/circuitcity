# core/views_csrf.py
"""
Branded CSRF failure view.

Most production failures are harmless stale pages: a sign-in page opened before
signing in or out in another tab, or an invitation page left open. Those are
recovered safely by sending the user back to a fresh copy of the page (a GET),
never by replaying the POST. Anything else (sales, payments, settings) shows
the recovery page so nothing financial is ever resubmitted automatically.
"""
import logging

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render

log = logging.getLogger(__name__)

# POSTs with no business side effects: safe to bounce to a fresh GET.
_AUTH_PATHS = ("/accounts/login/", "/accounts/signup/", "/accounts/register/", "/login/")


def _home():
    return getattr(settings, "LOGIN_REDIRECT_URL", "/") or "/"


def csrf_failure(request, reason=""):
    path = request.path or ""
    user = getattr(request, "user", None)
    authed = bool(user and user.is_authenticated)
    log.info("csrf_failure path=%s authed=%s reason=%s", path, authed, reason)

    if request.method == "POST":
        if path.startswith(_AUTH_PATHS):
            if authed:
                # Already signed in (e.g. in another tab): just continue.
                return redirect(_home())
            messages.info(request, "That sign-in page had expired. Please sign in again.")
            return redirect(path)
        if path.startswith("/accounts/logout"):
            if not authed:
                return redirect(settings.LOGIN_URL)
        if "/invites/accept/" in path:
            messages.info(request, "That page had expired. Please confirm again.")
            return redirect(path)

    ctx = {
        "page_title": "Security Check Failed",
        "show_reason": settings.DEBUG,
        "reason": reason if settings.DEBUG else "",
        "login_url": settings.LOGIN_URL,
        "is_authenticated": authed,
    }
    response = render(request, "core/csrf_failure.html", ctx)
    response.status_code = 403
    return response
