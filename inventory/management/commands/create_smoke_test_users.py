"""Create the fixed users the Playwright smoke tests log in with
(admin_<vertical>, agent_<vertical>, superuser), each with a business.

Test environments only: refuses to run unless DEBUG is on or CI=true, so it can
never add known-password accounts to production."""
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

VERTICALS = ("phones", "pharmacy", "clothing", "liquor", "gym")


class Command(BaseCommand):
    help = "Create smoke-test users for the Playwright E2E suite (CI/DEBUG only)."

    def handle(self, *args, **options):
        if not (settings.DEBUG or os.environ.get("CI", "").lower() == "true"):
            raise CommandError("Refusing to create smoke-test users outside DEBUG/CI.")
        from tenants.models import Business, Membership

        password = os.environ.get("SMOKE_TEST_PASSWORD", "testpass123")
        User = get_user_model()

        def user(username, **extra):
            u, _ = User.objects.get_or_create(username=username, defaults={"email": f"{username}@smoke.test", **extra})
            for k, v in extra.items():
                setattr(u, k, v)
            u.set_password(password)
            u.save()
            return u

        for kind in VERTICALS:
            manager = user(f"admin_{kind}", first_name="Smoke")
            agent = user(f"agent_{kind}", first_name="Smoke")
            biz, _ = Business.objects.get_or_create(name=f"Smoke {kind.title()}",
                                                    defaults={"business_kind": kind, "created_by": manager})
            for u, role in ((manager, "MANAGER"), (agent, "AGENT")):
                Membership.objects.update_or_create(user=u, business=biz, defaults={"role": role, "status": "ACTIVE"})
        user("superuser", is_staff=True, is_superuser=True)
        self.stdout.write(self.style.SUCCESS(f"Smoke users ready for: {', '.join(VERTICALS)} + superuser"))
