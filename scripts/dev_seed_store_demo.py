"""
LOCAL DEVELOPMENT ONLY: create a general store demo manager + business with a few
products in stock, for manual and browser testing. Refuses to run on Render or
against a non-SQLite DB.

    python manage.py shell -c "exec(open('scripts/dev_seed_store_demo.py').read())"

The generated password goes to .env.demo-store-credentials (git-ignored by
the .env.* rule) and is never printed.
"""
import os
import secrets
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model

assert not os.environ.get("RENDER"), "Refusing to seed demo data on Render."
assert settings.DATABASES["default"]["ENGINE"].endswith("sqlite3"), "Demo seed is for local SQLite only."

from inventory.models import Location  # noqa: E402
from inventory.models_mixed_retail import RetailProduct, RetailSale, RetailSerialUnit  # noqa: E402
from inventory.services import mixed_retail as svc  # noqa: E402
from tenants.models import Business, Membership  # noqa: E402

User = get_user_model()
EMAIL = "store-demo@emajinet.test"
cred_file = Path(settings.BASE_DIR) / ".env.demo-store-credentials"
password = secrets.token_urlsafe(12)

user, _ = User.objects.get_or_create(username=EMAIL, defaults={"email": EMAIL, "first_name": "Demo", "last_name": "Butcher"})
user.set_password(password)
user.save()
biz, _ = Business.objects.get_or_create(
    slug="demo-store", defaults={"name": "Demo General Store", "business_kind": "mixed_retail", "created_by": user,
                                    "status": "ACTIVE", "currency": "MWK"}
)
loc, _ = Location.objects.get_or_create(business=biz, name="Main store", defaults={"is_default": True, "city": "Lilongwe"})
Membership.objects.get_or_create(user=user, business=biz, defaults={"role": "MANAGER", "status": "ACTIVE", "location": loc})
RetailSerialUnit.objects.filter(business=biz).delete()
RetailSale.objects.filter(business=biz).delete()
for name, unit, cost, price, stock, serial in [
    ("Tecno Spark 20", "pcs", 150000, 200000, None, True),
    ("Phone charger", "pcs", 2500, 5000, "20", False),
    ("Water 500ml pack", "pack", 4000, 6000, "10", False),
    ("Sugar", "kg", 2000, 3000, "25", False),
    ("Cotton shirt", "pcs", 6000, 12000, "8", False),
]:
    p, _ = RetailProduct.objects.update_or_create(business=biz, name=name, defaults={
        "unit": unit, "cost_price": Decimal(cost), "selling_price": Decimal(price), "track_serials": serial,
        "stock_quantity": Decimal(stock or "0")})
    if serial:
        svc.receive_stock(business=biz, product_id=p.pk, serials=["IMEI-DEMO-1", "IMEI-DEMO-2"], unit_cost=cost)
cred_file.write_text(f"DEMO_EMAIL={EMAIL}\nDEMO_PASSWORD={password}\n", encoding="utf-8")
print(f"Seeded demo business '{biz.name}' for {EMAIL}; password saved to {cred_file.name}")
