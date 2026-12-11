"""Load catalog seed v1 and the shared vehicle library. Global reference data only:
no merchant products, stock, prices or sales are read or written. Re-running is safe
(idempotent); reversing leaves the rows in place (nothing is deleted)."""
from django.db import migrations


def forwards(apps, schema_editor):
    from catalog.seed import seed_catalog, seed_vehicles

    seed_catalog(apps.get_model, version=1)
    seed_vehicles(apps.get_model)


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0001_initial"),
        ("inventory", "1103_carmodel_aliases"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
