from django.core.management.base import BaseCommand

from catalog.seed import seed_catalog, seed_vehicles


class Command(BaseCommand):
    help = "Re-run the idempotent catalog + vehicle library seed (global reference data only)."

    def handle(self, *a, **o):
        self.stdout.write(f"catalog: {seed_catalog()}  vehicles: {seed_vehicles()}")
