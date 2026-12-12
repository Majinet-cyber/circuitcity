"""Import catalog templates from JSON (same shape as catalog_export). Creates new templates and
updates existing ones only when they are unreviewed seed entries, unless --force. Never deletes."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import Brand, Category, Template


class Command(BaseCommand):
    help = "Import catalog templates from a JSON file."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--force", action="store_true", help="Also update reviewed entries")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *a, **o):
        try:
            rows = json.load(open(o["path"], encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc))
        cats = {c.slug: c for c in Category.objects.all()}
        brands = {b.slug: b for b in Brand.objects.all()}
        created = updated = skipped = 0
        with transaction.atomic():
            for r in rows:
                cat = cats.get(r.get("category"))
                if cat is None or not r.get("name") or not r.get("slug"):
                    skipped += 1
                    continue
                fields = {k: r[k] for k in ("name", "kind", "tracking", "aliases", "attributes", "units",
                                            "default_unit", "source") if k in r}
                fields.update(category=cat, department=cat.department, brand=brands.get(r.get("brand")),
                              asset_id=r.get("asset", ""))
                t = Template.objects.filter(slug=r["slug"]).first()
                if t is None:
                    Template(slug=r["slug"], review="reviewed", **fields).save()
                    created += 1
                elif o["force"] or t.review == "seed":
                    for k, v in fields.items():
                        setattr(t, k, v)
                    t.save()
                    updated += 1
                else:
                    skipped += 1
            if o["dry_run"]:
                transaction.set_rollback(True)
        self.stdout.write(f"created {created}, updated {updated}, skipped {skipped}{' (dry run)' if o['dry_run'] else ''}")
