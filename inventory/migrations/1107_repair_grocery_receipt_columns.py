"""1059 registered six existing columns in state, but fresh 0062 tables omit them."""

from django.db import migrations, models


def repair_grocery_columns(apps, schema_editor):
    sale = apps.get_model("inventory", "GrocerySale")
    db = schema_editor.connection
    table = sale._meta.db_table
    with db.cursor() as cursor:
        columns = {column.name for column in db.introspection.get_table_description(cursor, table)}

    # Add only missing columns. Never rewrite fields installed on older stores.
    defaults = {
        "sale_type": "'regular'",
        "customer_name": "''",
        "customer_phone": "''",
        "is_deleted": "FALSE",
        "total_amount": "0",
        "created_at": "'1970-01-01 00:00:00'",
    }
    if db.vendor == "postgresql":
        defaults["created_at"] = "CURRENT_TIMESTAMP"
    mirror = {}
    for name, default in defaults.items():
        if name in columns:
            continue
        field = sale._meta.get_field(name)
        # SQLite would rebuild the table with every missing field for add_field.
        # The constant defaults allow an additive ALTER on both SQLite and Postgres.
        quote = schema_editor.quote_name
        schema_editor.execute(
            f"ALTER TABLE {quote(table)} ADD COLUMN {quote(name)} {field.db_type(db)} NOT NULL DEFAULT {default}"
        )
        if name == "total_amount":
            mirror[name] = models.F("total_price")
        elif name == "created_at":
            mirror[name] = models.F("sold_at")
    if mirror:
        sale.objects.using(db.alias).update(**mirror)


class Migration(migrations.Migration):
    dependencies = [("inventory", "1106_retailproduct_catalog_variant")]
    operations = [migrations.RunPython(repair_grocery_columns, migrations.RunPython.noop)]
