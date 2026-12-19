"""Save last month's attendance figures once per business. Safe to run every day.

    python manage.py close_attendance_month            # every business with attendance last month
    python manage.py close_attendance_month --email    # and tell the managers, with a link (no figures)
"""
from django.core.management.base import BaseCommand

from inventory.tasks_attendance import close_last_month


class Command(BaseCommand):
    help = "Save last month's attendance summary once per business (local time)."

    def add_arguments(self, parser):
        parser.add_argument("--email", action="store_true", help="Email managers a link to the saved month.")

    def handle(self, *args, **opts):
        done = close_last_month(email=opts["email"])
        self.stdout.write(f"saved={done['saved']} already={done['already']} failed={done['failed']}")
