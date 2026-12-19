"""Stock integrity fixes (Dec 2026): repeated rollbacks and invalid stock-ins."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from tenants.models import Business, Membership


def _manager_client(biz, username):
    user = get_user_model().objects.create_user(username, f"{username}@example.com", "pw-12345!")
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    c = Client()
    c.force_login(user)
    return c


@pytest.mark.django_db
def test_grocery_sale_rolls_back_only_once():
    from inventory.models_verticals import GrocerySale

    biz = Business.objects.create(name="Once Grocery", business_kind="grocery", status="ACTIVE")
    c = _manager_client(biz, "once_groc")
    product = MerchProduct.objects.create(
        business=biz, name="Sugar 1kg", kind=BusinessKind.GROCERY, spec_label="",
        cost_price=Decimal("1000"), selling_price=Decimal("1300"), quantity_in_stock=10,
    )
    sale = GrocerySale.objects.create(
        business=biz, product=product, quantity=4, unit_price=Decimal("1300"),
        total_price=Decimal("5200"),
    )
    from django.urls import reverse
    url = reverse("groceries:rollback_sale", args=[sale.pk])
    c.post(url)
    c.post(url)
    product.refresh_from_db()
    assert product.quantity_in_stock == 14  # restored once, not twice


@pytest.mark.django_db
def test_welding_stock_in_refuses_zero_and_negative_quantities():
    from inventory.models_welding import WeldingMaterial

    biz = Business.objects.create(name="Spark Welders", business_kind="welding", status="ACTIVE")
    c = _manager_client(biz, "spark_mgr")
    mat = WeldingMaterial.objects.create(business=biz, name="Angle iron 40mm", quantity_in_stock=Decimal("5"),
                                         price_mwk=Decimal("8000"))
    for bad in ("0", "-3"):
        c.post("/verticals/welding/stock-in/", {"material_id": mat.pk, "quantity": bad})
    mat.refresh_from_db()
    assert mat.quantity_in_stock == Decimal("5")
    c.post("/verticals/welding/stock-in/", {"material_id": mat.pk, "quantity": "2.5", "unit_cost": "9000"})
    mat.refresh_from_db()
    assert mat.quantity_in_stock == Decimal("7.5")
