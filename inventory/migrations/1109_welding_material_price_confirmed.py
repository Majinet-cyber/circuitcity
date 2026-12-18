"""Additive: WeldingMaterial.price_confirmed.

Existing rows default to confirmed. Seeded rows whose price still equals the system's suggested
starting price are marked unconfirmed so the workshop is asked to check them. No price changes.
"""
from django.db import migrations, models


def mark_untouched_seed_prices(apps, schema_editor):
    from inventory.services.welding_estimator import DEFAULT_MATERIALS

    WeldingMaterial = apps.get_model("inventory", "WeldingMaterial")
    defaults = {m["code"]: m["default_price"] for m in DEFAULT_MATERIALS}
    for code, price in defaults.items():
        WeldingMaterial.objects.filter(is_seeded=True, code=code, price_mwk=price).update(price_confirmed=False)


class Migration(migrations.Migration):
    dependencies = [("inventory", "1108_general_store_suggestions")]

    operations = [
        migrations.AddField(
            model_name="weldingmaterial",
            name="price_confirmed",
            field=models.BooleanField(default=True, help_text="False while the price is still the system's suggested starting price"),
        ),
        migrations.RunPython(mark_untouched_seed_prices, migrations.RunPython.noop),
    ]
