"""Live check of the Africa's Talking setup (use the sandbox first).

    python manage.py at_check                      # config only, sends nothing
    python manage.py at_check --sms 0991234567     # one test SMS
    python manage.py at_check --airtime 0991234567 --amount 10
    python manage.py at_check --data 0991234567 --quantity 10 --unit MB --validity Day
"""
from django.core.management.base import BaseCommand, CommandError

from integrations import africastalking as at


class Command(BaseCommand):
    help = "Check Africa's Talking configuration and optionally send one test of each kind."

    def add_arguments(self, p):
        p.add_argument("--sms")
        p.add_argument("--airtime")
        p.add_argument("--amount", default="10")
        p.add_argument("--data")
        p.add_argument("--quantity", default="10")
        p.add_argument("--unit", default="MB")
        p.add_argument("--validity", default="Day")

    def handle(self, *a, **o):
        self.stdout.write(f"enabled={at.enabled()} configured={at.configured()} sandbox={at.is_sandbox()} "
                          f"api={at.api_base()} bundles={at.bundles_base()}")
        try:
            if o["sms"]:
                r = at.send_sms([o["sms"]], "Emajinet test message.")
                self.stdout.write(f"SMS ok={r.ok} sent={r.sent} failed={r.failed} {r.error} {r.detail}")
            if o["airtime"]:
                r = at.send_airtime([(o["airtime"], o["amount"])], idempotency_key=at.new_key())
                self.stdout.write(f"Airtime ok={r.ok} sent={r.sent} {r.error} {r.detail}")
            if o["data"]:
                r = at.send_data([(o["data"], o["quantity"], o["unit"], o["validity"])], idempotency_key=at.new_key())
                self.stdout.write(f"Data ok={r.ok} sent={r.sent} {r.error} {r.detail}")
        except at.ATError as exc:
            raise CommandError(str(exc))
