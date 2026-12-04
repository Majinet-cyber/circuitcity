"""
Send ONE branded test email straight through Sender.net, to a designated
test address, so delivery can be checked before SENDER_ENABLED is switched on.

    python manage.py sender_test_email --to you@example.com

The address must be listed in SENDER_TEST_EMAILS (comma-separated env var).
Needs SENDER_API_TOKEN; works while SENDER_ENABLED is still off. Never
touches customer lists, never sends campaigns.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from cc.services.sender_client import SenderClient, SenderError, SenderNotConfigured, idempotency_key
from notifications.comms import SITE, render_email


class Command(BaseCommand):
    help = "Send one test email through Sender.net to a designated test address."

    def add_arguments(self, parser):
        parser.add_argument("--to", required=True, help="Test address (must be in SENDER_TEST_EMAILS)")

    def handle(self, *args, **opts):
        to = opts["to"].strip().lower()
        allowed = [e.lower() for e in getattr(settings, "SENDER_TEST_EMAILS", [])]
        if to not in allowed:
            raise CommandError("Refused: add this address to SENDER_TEST_EMAILS first. "
                               "Test emails only go to designated test addresses.")
        subject, html, text = render_email(
            subject="Emajinet test email",
            preheader="Sender.net delivery check",
            body=("Hello {{ first_name }},\n\nThis is a delivery test from Emajinet through Sender.net.\n\n"
                  f"Sent {timezone.now():%d %b %Y %H:%M} UTC. If it arrived in your inbox (not spam), "
                  "transactional email is ready to switch on.\n\nhttps://emajinet.africa"),
            values={"first_name": "there", "business_name": "", "vertical": ""},
            unsubscribe=SITE + "/",
        )
        try:
            res = SenderClient().send_transactional(
                to_email=to, subject=subject, html=html, text=text,
                idem_key=idempotency_key("cli-test", to, timezone.now().isoformat()))
        except SenderNotConfigured:
            raise CommandError("SENDER_API_TOKEN is not set.")
        except SenderError as exc:
            raise CommandError(f"Sender.net refused the test ({exc.status}): {exc}")
        email_id = res.data.get("emailId") or ""
        self.stdout.write(self.style.SUCCESS(
            f"Sender.net accepted the test for {to} ({res.data.get('message', 'ok')}{', id ' + str(email_id) if email_id else ''})."))
