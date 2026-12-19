from django.core.management.base import BaseCommand

from billing.invoice_mail import send_pending


class Command(BaseCommand):
    help = "Send 'invoice paid' emails that have not gone out yet (safe to run repeatedly)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=200)

    def handle(self, *args, **opts):
        sent = send_pending(limit=opts["limit"])
        self.stdout.write(f"sent {sent}")
