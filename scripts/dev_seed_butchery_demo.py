"""
LOCAL DEVELOPMENT ONLY: create a butchery demo manager + business with a few
cuts in stock, for manual and browser testing. Refuses to run on Render or
against a non-SQLite DB.

    python manage.py shell -c "exec(open('scripts/dev_seed_butchery_demo.py').read())"

The generated password goes to .env.demo-butchery-credentials (git-ignored by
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
from inventory.models_butchery import ButcheryProduct  # noqa: E402
from tenants.models import Business, Membership  # noqa: E402

User = get_user_model()
EMAIL = "butchery-demo@emajinet.test"
cred_file = Path(settings.BASE_DIR) / ".env.demo-butchery-credentials"
password = secrets.token_urlsafe(12)

user, _ = User.objects.get_or_create(username=EMAIL, defaults={"email": EMAIL, "first_name": "Demo", "last_name": "Butcher"})
user.set_password(password)
user.save()
biz, _ = Business.objects.get_or_create(
    slug="demo-butchery", defaults={"name": "Demo Butchery", "business_kind": "butchery", "created_by": user,
                                    "status": "ACTIVE", "currency": "MWK"}
)
loc, _ = Location.objects.get_or_create(business=biz, name="Main shop", defaults={"is_default": True, "city": "Lilongwe"})
Membership.objects.get_or_create(user=user, business=biz, defaults={"role": "MANAGER", "status": "ACTIVE", "location": loc})
for name, unit, cost, price, stock in [
    ("Beef steak", "kg", 8000, 12000, "20"),
    ("Goat meat", "kg", 9000, 14000, "10"),
    ("Boerewors", "pcs", 900, 1500, "40"),
]:
    p, created = ButcheryProduct.objects.get_or_create(business=biz, name=name, defaults={
        "unit": unit, "cost_price": Decimal(cost), "selling_price": Decimal(price), "stock_quantity": Decimal(stock)})
    if not created:
        p.stock_quantity = Decimal(stock)
        p.save(update_fields=["stock_quantity"])
cred_file.write_text(f"DEMO_EMAIL={EMAIL}\nDEMO_PASSWORD={password}\n", encoding="utf-8")
print(f"Seeded demo business '{biz.name}' for {EMAIL}; password saved to {cred_file.name}")
