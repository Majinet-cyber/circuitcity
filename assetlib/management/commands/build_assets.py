"""Write the generated SVGs (illustrations, business tiles, jerseys, brand monograms) to static/img/assets.

Idempotent; the output is committed so production needs no build step. Run after
editing assetlib/svg_sources.py or assetlib/jerseys.py. Touches static files only, never the database.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from assetlib import jerseys, registry
from assetlib.svg_sources import BUSINESS_TILES, ILLUSTRATIONS, business_tile, wrap


class Command(BaseCommand):
    help = "Generate Emajinet's original SVG assets into static/img/assets."

    def add_arguments(self, parser):
        parser.add_argument("--out", default=str(Path(settings.BASE_DIR) / "static" / "img" / "assets"))

    def handle(self, *args, **opts):
        root = Path(opts["out"])
        n = 0

        def put(rel, text):
            nonlocal n
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
            n += 1

        for slug, (name, cat, _aliases, inner) in ILLUSTRATIONS.items():
            put(f"{cat}/{slug}.svg", wrap(inner, name))
        for kind in BUSINESS_TILES:
            put(f"business/{kind}.svg", business_tile(kind))
        for team in jerseys.TEAMS:
            put(f"jerseys/{team.slug}.svg", jerseys.team_jersey_svg(team))
        put("jerseys/_blank.svg", jerseys.jersey_svg("#e2e8f0", "#e2e8f0", "plain", "#94a3b8", title="Football jersey"))
        for cat, names in registry.MONOGRAM_BRANDS.items():
            for name in names:
                from django.utils.text import slugify
                put(f"brands/{slugify(name)}.svg", registry.monogram_svg(name))
        self.stdout.write(self.style.SUCCESS(f"Wrote {n} SVG files to {root}"))
