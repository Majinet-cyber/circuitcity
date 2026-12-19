from django.core.management.base import BaseCommand
from django.db import transaction

from catalog.seed import seed_catalog, seed_vehicles


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = ("Re-run the idempotent catalog + vehicle library seed (global reference data only). "
            "Never touches merchant products, prices, stock or sales.")

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report what would change, then roll back.")

    def handle(self, *a, **o):
        report = {}
        try:
            with transaction.atomic():
                report["catalog"] = seed_catalog()
                report["vehicles"] = seed_vehicles()
                if o["dry_run"]:
                    raise _DryRun
        except _DryRun:
            self.stdout.write("DRY RUN (nothing saved)")
        c = report["catalog"]
        self.stdout.write(
            f"templates: created {c['templates_created']}, updated {c['templates_updated']}, "
            f"skipped {c['templates_skipped']}, protected/conflicting {c['templates_protected']}; "
            f"categories created {c['categories']}; brands created {c['brands']}")
        self.stdout.write(f"vehicles: {report['vehicles']}")
