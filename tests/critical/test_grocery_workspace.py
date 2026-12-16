"""Exercise the routes exposed by the General Store grocery workspace."""

from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_verticals import GrocerySale
from notifications.models import NotificationEvent
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


@pytest.fixture
def grocery():
    user, shop, location = bootstrap_business_with_user(BusinessKind.GROCERY)
    return setup_authenticated_client(user, shop, location), shop


def add(client, **extra):
    return client.post(
        reverse("groceries:stock_in"),
        {
            "product_name": "Cooking Oil 1L",
            "category": "cooking_oil",
            "unit": "pcs",
            "quantity": "5",
            "cost_price": "500",
            "selling_price": "800",
            **extra,
        },
    )


def test_real_stock_and_payment_method_across_till_dashboard_and_mail(
    grocery, settings, mailoutbox, django_capture_on_commit_callbacks
):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.CELERY_BROKER_URL = ""
    client, shop = grocery
    page = client.get(reverse("groceries:dashboard"))
    assert b"groceries-empty-state" in page.content
    assert b'data-testid="dashboard-heading">General Store' in page.content
    assert b"/groceries/stock-in/" in page.content and b"/groceries/stock/" in page.content
    assert add(client, new_product="1").status_code == 302
    product = MerchProduct.objects.get(business=shop, name="Cooking Oil 1L")
    page = client.get(reverse("groceries:stock_in"), {"product": product.pk})
    assert page.context["selected_id"] == product.pk
    assert b"Cooking Oil" in page.content and b"data-balance" in page.content
    assert add(client, product_id=product.pk, product_name="", quantity="2").status_code == 302
    assert not NotificationEvent.objects.filter(business=shop, event_type="SALE_INSTANT").exists()
    for method in ("tnm_mpamba", "airtel_money", "cash", "bank", "mobile_money"):
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                reverse("groceries:sell"),
                {
                    "product_id": product.pk,
                    "quantity": 1,
                    "sale_mode": "wholesale",
                    "payment_method": method,
                },
            )
            assert response.status_code == 302
    product.refresh_from_db()
    assert product.quantity_in_stock == 2
    assert GrocerySale.objects.filter(business=shop).count() == 5
    page = client.get(reverse("groceries:dashboard"), {"mode": "wholesale"})
    assert page.context["total_revenue"] == Decimal("4000") and page.context["total_profit"] == Decimal("1500")
    assert b"tnm-logo.svg" in page.content and b"airtel-logo.svg" in page.content
    assert client.get(reverse("groceries:dashboard"), {"mode": "retail"}).context["total_revenue"] == 0
    out = [message for message in mailoutbox if product.name in message.subject]
    assert len(out) == 5
    for message, label, units in zip(
        out, ("TNM Mpamba", "Airtel Money", "Cash", "Bank", "Mobile Money"), range(6, 1, -1)
    ):
        assert label in message.body and f"Stock left · {units} pcs" in message.body
        assert "Profit MWK 300" in message.subject
    assert b"Cooking Oil 1L" in client.get(reverse("groceries:stock_list"), {"status": "low"}).content
    assert b"Cooking Oil 1L" not in client.get(reverse("groceries:stock_list"), {"status": "out"}).content


def test_no_foreign_or_invalid_stock_selection(grocery):
    client, shop = grocery
    _, other, _ = bootstrap_business_with_user(BusinessKind.GROCERY)
    foreign = MerchProduct.objects.create(
        business=other,
        kind=BusinessKind.GROCERY,
        name="Outside product",
        quantity_in_stock=8,
    )
    for name in ("stock_in", "stock_list", "dashboard"):
        assert (
            b"Outside product" not in client.get(reverse("groceries:" + name), {"product": foreign.pk}).content
        )
    for values in (
        {"product_id": foreign.pk},
        {"quantity": "-1"},
        {"cost_price": "NaN"},
        {"selling_price": "-1.00"},
        {"quantity": "0.75"},
    ):
        response = add(client, **values)
        assert response.status_code == 200 and response.context["form"].errors
    assert not MerchProduct.objects.filter(business=shop, name="Cooking Oil 1L").exists()
    foreign.refresh_from_db()
    assert foreign.quantity_in_stock == 8
