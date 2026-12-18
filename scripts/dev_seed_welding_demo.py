"""
LOCAL DEVELOPMENT ONLY: a welding demo manager + business, for browser testing. Refuses Render and
non-SQLite databases. Password goes to .env.demo-welding-credentials (git-ignored), never printed.

    python manage.py shell -c "exec(open('scripts/dev_seed_welding_demo.py').read())"
"""
import os
import secrets
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model

assert not os.environ.get("RENDER"), "Refusing to seed demo data on Render."
assert settings.DATABASES["default"]["ENGINE"].endswith("sqlite3"), "Demo seed is for local SQLite only."

from inventory.models import Location  # noqa: E402
from tenants.models import Business, Membership  # noqa: E402

User = get_user_model()
EMAIL = "welding-demo@emajinet.test"
cred_file = Path(settings.BASE_DIR) / ".env.demo-welding-credentials"
password = secrets.token_urlsafe(12)
user, _ = User.objects.get_or_create(username=EMAIL, defaults={"email": EMAIL, "first_name": "Demo", "last_name": "Welder"})
user.set_password(password)
user.save()
biz, _ = Business.objects.get_or_create(slug="demo-welding", defaults={
    "name": "Demo Welding Works", "business_kind": "welding", "created_by": user, "status": "ACTIVE", "currency": "MWK"})
loc, _ = Location.objects.get_or_create(business=biz, name="Workshop", defaults={"is_default": True, "city": "Blantyre"})
Membership.objects.get_or_create(user=user, business=biz, defaults={"role": "MANAGER", "status": "ACTIVE", "location": loc})
cred_file.write_text(f"DEMO_EMAIL={EMAIL}\nDEMO_PASSWORD={password}\n", encoding="utf-8")
print(f"Seeded demo business '{biz.name}' for {EMAIL}; password saved to {cred_file.name}")
