"""
Deterministic end-to-end test data: one manager and one agent per business
vertical, each with an active business and location, plus a little stock for
the selling workflows.

    python manage.py seed_e2e            # idempotent; prints the account list

Safety: refuses to run on Render, or against any database that is not on
this machine (the accounts use a known test password). Writes
cypress/fixtures/e2e-users.json (git-ignored) for Cypress.
"""
from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

D = Decimal
DOMAIN = "e2e.emajinet.test"
VERTICALS = [
    "phones", "liquor", "grocery", "pharmacy", "clothing", "gym", "hardware", "cement", "farm", "welding",
    "car_hire", "car_dealer", "energy", "mobile_money", "mixed_retail", "consultancy", "butchery",
]


def _assert_safe():
    if os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"):
        raise CommandError("seed_e2e never runs on Render.")
    db = connection.settings_dict
    host = (db.get("HOST") or "").strip()
    if db["ENGINE"].endswith("sqlite3"):
        return
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise CommandError(f"seed_e2e only runs against a local database (host is {host or 'unset'}).")


class Command(BaseCommand):
    help = "Create deterministic E2E accounts and stock (local / CI test databases only)."

    def handle(self, *args, **opts):
        _assert_safe()
        password = os.environ.get("E2E_PASSWORD", "E2e-Local-Only-2026!")
        out = {"password": password, "verticals": {}}
        with transaction.atomic():
            for kind in VERTICALS:
                out["verticals"][kind] = self._vertical(kind, password)
        path = Path(settings.BASE_DIR) / "cypress" / "fixtures" / "e2e-users.json"
        path.write_text(json.dumps(out, indent=2), encoding="utf-8")
        for kind, row in out["verticals"].items():
            self.stdout.write(f"{kind:13} manager={row['manager']}  agent={row['agent']}")
        self.stdout.write(self.style.SUCCESS(f"Seeded {len(VERTICALS)} verticals -> {path.name}"))

    # ------------------------------------------------------------------
    def _user(self, email, password, first):
        User = get_user_model()
        user, _ = User.objects.get_or_create(username=email, defaults={"email": email, "first_name": first})
        user.email = email
        user.is_active = True
        user.set_password(password)
        user.save()
        return user

    def _vertical(self, kind, password):
        from inventory.models import Location
        from tenants.models import Business, Membership

        slug = f"e2e-{kind.replace('_', '-')}"
        manager = self._user(f"{kind}.manager@{DOMAIN}", password, "Manager")
        agent = self._user(f"{kind}.agent@{DOMAIN}", password, "Agent")
        business, _ = Business.objects.get_or_create(slug=slug, defaults={
            "name": f"E2E {kind.replace('_', ' ').title()}", "business_kind": kind, "created_by": manager,
            "status": "ACTIVE", "currency": "MWK"})
        location, _ = Location.objects.get_or_create(business=business, name="Main", defaults={
            "is_default": True, "city": "Lilongwe"})
        for user, role in ((manager, "MANAGER"), (agent, "AGENT")):
            m, _ = Membership.objects.get_or_create(user=user, business=business, defaults={
                "role": role, "status": "ACTIVE", "location": location})
            m.role, m.status, m.location = role, "ACTIVE", location
            m.save()
            group, _ = Group.objects.get_or_create(name=f"biz:{business.pk}:{role}")
            user.groups.add(group)
        stock = getattr(self, f"_stock_{kind}", None)
        if stock:
            stock(business, location, manager)
        return {"manager": manager.email, "agent": agent.email, "business_id": business.pk, "slug": slug}

    # ---------------------------------------------------------------- stock
    def _stock_phones(self, business, location, user):
        from inventory.models import InventoryItem, Product

        product, _ = Product.objects.get_or_create(brand="Tecno", model="Spark 20 E2E", variant="8+256",
                                                   defaults={"name": "Tecno Spark 20", "sale_price": D("200000")})
        for n in range(1, 4):
            InventoryItem.objects.get_or_create(imei=f"35000000000000{n}", defaults={
                "business": business, "product": product, "current_location": location, "status": "IN_STOCK",
                "order_price": D("150000")})

    def _stock_liquor(self, business, location, user):
        from inventory.business_kinds import BusinessKind
        from inventory.models import MerchProduct
        from inventory.services import liquor_stock as S

        if MerchProduct.objects.filter(business=business, name="Castle Lite").exists():
            return
        beer = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name="Castle Lite", category="beer",
                            bottles_per_crate=20, price_per_bottle=D("3000"), is_active=True, track_inventory=True)
        S.configure_product(beer)
        S.receive_stock(business=business, product_id=beer.pk, unit="crate", quantity=5, cost_per_unit=D("40000"),
                        user=user, location=location)

    def _stock_mixed_retail(self, business, location, user):
        from inventory.models_mixed_retail import RetailProduct
        from inventory.services import mixed_retail as svc

        if RetailProduct.objects.filter(business=business).exists():
            return
        phone = RetailProduct.objects.create(business=business, name="Itel A70", unit="pcs", track_serials=True,
                                             cost_price=D("90000"), selling_price=D("120000"))
        svc.receive_stock(business=business, product_id=phone.pk, serials=["E2E-IMEI-1", "E2E-IMEI-2"],
                          unit_cost="90000")
        for name, unit, cost, price, qty in (("Phone charger", "pcs", 2500, 5000, 20), ("Sugar", "kg", 2000, 3000, 25),
                                             ("Cotton shirt", "pcs", 6000, 12000, 8)):
            RetailProduct.objects.create(business=business, name=name, unit=unit, cost_price=D(cost),
                                         selling_price=D(price), stock_quantity=D(qty))

    def _stock_welding(self, business, location, user):
        from inventory.models_welding import WeldingMaterial

        for code, name, category, unit, price, qty in (
            ("ROD_6013", "Welding Rod 6013", "electrode", "kg", "5000", "50"),
            ("STEEL_10MM", "Steel Bar 10mm", "flat_bar", "metre", "3000", "100"),
        ):
            WeldingMaterial.objects.get_or_create(business=business, code=code, defaults={
                "name": name, "category": category, "unit": unit, "price_mwk": D(price),
                "quantity_in_stock": D(qty), "is_active": True})

    def _stock_butchery(self, business, location, user):
        from inventory.models_butchery import ButcheryProduct

        ButcheryProduct.objects.get_or_create(business=business, name="Beef steak", defaults={
            "unit": "kg", "cost_price": D("8000"), "selling_price": D("12000"), "stock_quantity": D("20")})

    def _stock_clothing(self, business, location, user):
        from inventory.business_kinds import BusinessKind
        from inventory.models import MerchProduct
        from inventory.models_verticals import ClothingVariant

        tee, created = MerchProduct.objects.get_or_create(business=business, name="Plain T-shirt", defaults={
            "kind": BusinessKind.CLOTHING, "cost_price": D("3000"), "selling_price": D("7000"), "is_active": True,
            "quantity_in_stock": 0})
        if created:
            ClothingVariant.objects.create(product=tee, size="M", color="Black", quantity_in_stock=5)
            ClothingVariant.objects.create(product=tee, size="L", color="Black", quantity_in_stock=2)
        MerchProduct.objects.get_or_create(business=business, name="Leather belt", defaults={
            "kind": BusinessKind.CLOTHING, "cost_price": D("4000"), "selling_price": D("9000"), "is_active": True,
            "quantity_in_stock": 10, "barcode": "E2EBELT001"})
