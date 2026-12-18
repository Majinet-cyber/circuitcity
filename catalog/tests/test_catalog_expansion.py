"""Catalogue expansion (2026-12-18): generic items, safe repeatable seeding."""
from io import StringIO

import pytest
from django.core.management import call_command

from catalog.models import Template
from catalog.seed import seed_catalog, validate

pytestmark = pytest.mark.django_db


def test_seed_data_is_valid_and_has_no_prices_or_barcodes():
    from catalog.seed import _packs

    assert validate() == []
    for p in _packs():
        for t in p["TEMPLATES"]:
            for banned in ("price", "cost", "barcode", "stock"):
                assert banned not in t["attributes"], (t["slug"], banned)


def test_dry_run_saves_nothing_and_reports():
    before = Template.objects.count()
    out = StringIO()
    call_command("seed_catalog", "--dry-run", stdout=out)
    assert Template.objects.count() == before
    assert "DRY RUN" in out.getvalue() and "created" in out.getvalue()


def test_seed_is_idempotent_and_protects_reviewed_entries():
    seed_catalog()
    n = Template.objects.count()
    t = Template.objects.get(name="Urea fertiliser")
    t.review = "reviewed"; t.name = "Urea (HQ edited)"; t.seed_version = 0; t.save()
    stats = seed_catalog(version=2)
    assert Template.objects.count() == n and stats["templates_created"] == 0
    assert Template.objects.get(pk=t.pk).name == "Urea (HQ edited)"
    assert stats["templates_protected"] >= 1


@pytest.mark.parametrize("name", ["Canned fish", "Malt drink", "HDMI cable", "Barbed wire", "Drip tape",
                                  "NPK basal fertiliser (23:21:0+4S)", "Mouthwash", "Jumper cables", "Whiteboard"])
def test_expansion_items_exist(name):
    seed_catalog()
    assert Template.objects.filter(name=name, status="active").exists()
