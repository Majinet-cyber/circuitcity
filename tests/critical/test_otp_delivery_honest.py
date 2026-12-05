"""Signup codes: never tell someone a code was sent when the mail provider refused it."""
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse

from circuitcity.accounts.services.email_otp import otp_not_sent_message, request_email_otp
from notifications.models import NotificationEvent

pytestmark = pytest.mark.critical


@pytest.mark.django_db(transaction=True)
@override_settings(CELERY_BROKER_URL="")
def test_refused_email_reports_failed_and_hides_the_code(caplog):
    user = get_user_model().objects.create_user(username="otp1", email="otp1@example.com", password="x-Strong-12345")
    with patch("notifications.services.send_email", return_value=False):
        status = request_email_otp("otp1@example.com", "signup", user=user)
    assert status == "failed"
    ev = NotificationEvent.objects.get(recipient_email="otp1@example.com")
    assert ev.status == "FAILED"
    code = ev.payload["code"]
    assert code not in caplog.text                          # the code never reaches the logs
    msg = otp_not_sent_message("otp1@example.com")
    assert code not in msg and "couldn't send" in msg


@pytest.mark.django_db(transaction=True)
@override_settings(CELERY_BROKER_URL="")
def test_accepted_email_reports_sent():
    user = get_user_model().objects.create_user(username="otp2", email="otp2@example.com", password="x-Strong-12345")
    with patch("notifications.services.send_email", return_value=True):
        assert request_email_otp("otp2@example.com", "signup", user=user) == "sent"


@pytest.mark.django_db(transaction=True)
@override_settings(CELERY_BROKER_URL="", ENABLE_EMAIL_OTP=True)
def test_otp_api_says_so_when_email_is_refused(client):
    with patch("notifications.services.send_email", return_value=False):
        r = client.post(reverse("accounts:otp_request_api"), data='{"email": "new@example.com", "purpose": "signup"}',
                        content_type="application/json")
    assert r.status_code == 503
    body = r.json()
    assert body["ok"] is False and "couldn't send" in body["error"]
