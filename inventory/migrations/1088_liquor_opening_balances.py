"""
Create LiquorStockBalance rows for existing liquor products from their
legacy quantity_in_stock, without changing the number of sellable units.

Legacy contract (helpers_liquor_units.py): beer/cider/other stock was held in
BOTTLES, spirits/whisky in SHOTS, glass-selling wine in GLASSES.

Mapping (one OPENING_BALANCE movement is written per product so the
conversion is visible in the stock ledger):

* beer / cider / other / bottle-only wine: units = quantity_in_stock
  (bottles; for bottle-only wine, unopened bottles).
* spirits / whisky: servings_per_bottle = shots_per_bottle (default 24);
  sealed = qty // servings, opened liquid = (qty % servings) shots.
* glass wine: servings_per_bottle = glasses_per_bottle (default 5); same split.

Volumes were not recorded before, so poured products that have no volume
configured get serving_size_ml = 30 (shot) / 150 (glass) and
container_volume_ml = servings x serving size. This preserves the exact
number of sellable shots/glasses; managers should review the volumes on the
product page. Production had no liquor products when this was written.
"""
from decimal import Decimal

from django.db import migrations


def forwards(apps, schema_editor):
    MerchProduct = apps.get_model("inventory", "MerchProduct")
    Location = apps.get_model("inventory", "Location")
    Balance = apps.get_model("inventory", "LiquorStockBalance")
    Movement = apps.get_model("inventory", "LiquorStockMovement")

    for p in MerchProduct.objects.filter(kind="liquor").iterator():
        cat = (p.category or "").strip().lower()
        cat = {"whiskey": "whisky"}.get(cat, cat)
        qty = int(p.quantity_in_stock or 0)
        updates = {"category": cat}
        units, open_ml = qty, 0

        if cat in ("spirits", "whisky"):
            per = int(p.shots_per_bottle or 24)
            serving = int(p.serving_size_ml or 30)
            updates.update(
                serving_size_ml=serving,
                container_volume_ml=int(p.container_volume_ml or per * serving),
                has_shots=True,
                shots_per_bottle=per,
            )
            units, rem = divmod(qty, per)
            open_ml = rem * serving
        elif cat == "wine":
            updates["liquor_packaging"] = p.liquor_packaging or "bottle"
            if p.has_glasses and p.glasses_per_bottle:
                per = int(p.glasses_per_bottle)
                serving = int(p.serving_size_ml or 150)
                updates.update(serving_size_ml=serving, container_volume_ml=int(p.container_volume_ml or per * serving))
                units, rem = divmod(qty, per)
                open_ml = rem * serving
            else:
                # bottle-only wine: stock already in bottles
                updates.update(
                    serving_size_ml=int(p.serving_size_ml or 150),
                    container_volume_ml=int(p.container_volume_ml or 750),
                    has_glasses=True,
                    glasses_per_bottle=int(p.container_volume_ml or 750) // int(p.serving_size_ml or 150),
                )
        elif cat == "cider":
            updates["bottles_per_crate"] = 6

        MerchProduct.objects.filter(pk=p.pk).update(**updates)

        if Balance.objects.filter(product_id=p.pk).exists():
            continue
        loc = (
            Location.objects.filter(business_id=p.business_id, is_default=True).order_by("id").first()
            or Location.objects.filter(business_id=p.business_id).order_by("id").first()
        )
        Balance.objects.create(business_id=p.business_id, product_id=p.pk, location=loc, units=units, open_ml=open_ml)
        if units or open_ml:
            cost = Decimal(p.cost_per_bottle or 0)
            value = cost * units
            if open_ml and updates.get("container_volume_ml"):
                value += cost * Decimal(open_ml) / Decimal(updates["container_volume_ml"])
            Movement.objects.create(
                business_id=p.business_id, product_id=p.pk, location=loc, movement_type="opening_balance",
                units_delta=units, ml_delta=open_ml, value=value.quantize(Decimal("0.01")),
                notes=f"Converted from legacy quantity_in_stock={qty}",
            )


def backwards(apps, schema_editor):
    # Balances are derived data; quantity_in_stock was never modified.
    apps.get_model("inventory", "LiquorStockMovement").objects.filter(movement_type="opening_balance").delete()
    apps.get_model("inventory", "LiquorStockBalance").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("inventory", "1087_liquor_volume_stock_model")]
    operations = [migrations.RunPython(forwards, backwards)]
