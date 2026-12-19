"""
Cash & Bank receives each sale's money exactly once — with the after-commit
callbacks actually executed (they post the generic "sale payment" entries,
and are skipped by tests that don't run them).
"""
from decimal import Decimal

import pytest
from django.db.models import Sum

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.services import liquor_stock as S
from inventory.services.liquor_sale import create_liquor_sale_cart, void_liquor_cart
from tests.critical.conftest import bootstrap_business_with_user
from wallet.models import CashBankTransaction

pytestmark = pytest.mark.critical
D = Decimal


def _net(business):
    qs = CashBankTransaction.objects.filter(business=business)
    i = qs.filter(direction="cash_in").aggregate(t=Sum("amount"))["t"] or D("0")
    o = qs.filter(direction="cash_out").aggregate(t=Sum("amount"))["t"] or D("0")
    return i, o


@pytest.fixture
def bar(db):
    user, business, _ = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    beer = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name="Castle Lite", category="beer",
                        bottles_per_crate=20, price_per_bottle=D("3000"), is_active=True, track_inventory=True)
    S.configure_product(beer)
    S.receive_stock(business=business, product_id=beer.pk, unit="crate", quantity=10, cost_per_unit=D("40000"),
                    user=user)
    return user, business, beer


def test_liquor_cart_split_posts_once(bar, django_capture_on_commit_callbacks):
    user, business, beer = bar
    with django_capture_on_commit_callbacks(execute=True):
        create_liquor_sale_cart(business=business, user=user, customer_name="Chisomo",
                                payments={"cash": "20000", "bank": "10000", "credit": "30000"},
                                lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 20}])
    assert _net(business) == (D("30000.00"), D("0"))


def test_liquor_full_credit_posts_nothing(bar, django_capture_on_commit_callbacks):
    user, business, beer = bar
    with django_capture_on_commit_callbacks(execute=True):
        create_liquor_sale_cart(business=business, user=user, customer_name="Chisomo", payments={"credit": "30000"},
                                lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 10}])
    assert _net(business) == (D("0"), D("0"))


def test_liquor_single_method_posts_once_and_void_reverses(bar, django_capture_on_commit_callbacks):
    user, business, beer = bar
    with django_capture_on_commit_callbacks(execute=True):
        r = create_liquor_sale_cart(business=business, user=user, payment_method="cash",
                                    lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 10}])
    assert _net(business) == (D("30000.00"), D("0"))
    with django_capture_on_commit_callbacks(execute=True):
        void_liquor_cart(business=business, cart_ref=r["cart_ref"], user=user, reason="test")
    assert _net(business) == (D("30000.00"), D("30000.00"))


def test_butchery_split_posts_once(db, django_capture_on_commit_callbacks):
    from inventory.models_butchery import ButcheryProduct
    from inventory.services import butchery

    user, business, _ = bootstrap_business_with_user(BusinessKind.BUTCHERY, role="MANAGER")
    p = ButcheryProduct.objects.create(business=business, name="Beef", unit="kg", cost_price=D("8000"),
                                       selling_price=D("12000"), stock_quantity=D("10"))
    with django_capture_on_commit_callbacks(execute=True):
        butchery.sell(business=business, user=user, lines=[{"product_id": p.pk, "quantity": "2"}],
                      payments={"cash": "10000", "airtel_money": "4000", "credit": "10000"}, customer_name="A",
                      receipt_ref="B1")
    assert _net(business) == (D("14000.00"), D("0"))
    with django_capture_on_commit_callbacks(execute=True):
        butchery.reverse_sale(business=business, receipt_ref="B1", user=user)
    assert _net(business) == (D("14000.00"), D("14000.00"))


def test_general_store_split_posts_once(db, django_capture_on_commit_callbacks):
    from inventory.models_mixed_retail import RetailProduct
    from inventory.services import mixed_retail

    user, business, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    p = RetailProduct.objects.create(business=business, name="Shirt", unit="pcs", cost_price=D("6000"),
                                     selling_price=D("12000"), stock_quantity=D("5"))
    with django_capture_on_commit_callbacks(execute=True):
        mixed_retail.sell(business=business, user=user, lines=[{"product_id": p.pk, "quantity": "2"}],
                          payments={"cash": "10000", "bank": "4000", "credit": "10000"}, customer_name="A",
                          receipt_ref="S1")
    assert _net(business) == (D("14000.00"), D("0"))
