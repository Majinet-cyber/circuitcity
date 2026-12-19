"""Append global choices only. Existing stock, store selections and prices are untouched."""
from django.db import migrations


def seed(apps, schema_editor):
    from inventory.retail_suggestions import extend_templates

    extend_templates(apps.get_model("inventory", "RetailDepartment"),
                     apps.get_model("inventory", "RetailProductTemplate"))


class Migration(migrations.Migration):
    dependencies = [("inventory", "1107_repair_grocery_receipt_columns")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
