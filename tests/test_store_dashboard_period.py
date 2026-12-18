"""General Store dashboard: period figures from real records only (CLAUDE.md 14, 35, 36)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models_mixed_retail import RetailExpense, RetailProduct, RetailSale
from inventory.services import mixed_retail as svc
from inventory.services import store_dashboard

pytestmark = pytest.mark.django_db


def _shop():
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def _product(b, name, cost, price, qty="50"):
    p = RetailProduct.objects.create(business=b, name=name, cost_price=Decimal(cost), selling_price=Decimal(price),
                                     stock_quantity=Decimal("0"), unit="pcs")
    svc.receive_stock(business=b, product_id=p.pk, quantity=qty, unit_cost=cost)
    p.refresh_from_db()
    return p


def _sell(b, lines, method="cash", ref=None, **kw):
    return svc.sell(business=b, user=None, lines=lines, payment_method=method, receipt_ref=ref or "", **kw)


def test_empty_store_shows_real_zeros():
    _, b = _shop()
    s = store_dashboard.summary(b, "today")
    assert s["revenue"] == 0 and s["transactions"] == 0 and s["average"] is None and s["margin"] is None
    assert s["receivables"] == 0 and s["recent"] == []


def test_period_figures_from_real_sales_and_expenses():
    _, b = _shop()
    sugar = _product(b, "Sugar", "2000", "2600")
    soap = _product(b, "Soap", "500", "800")
    _sell(b, [{"product_id": sugar.pk, "quantity": "2"}, {"product_id": soap.pk, "quantity": "1"}], ref="R1")
    _sell(b, [{"product_id": soap.pk, "quantity": "3"}], method="airtel_money", ref="R2")
    RetailExpense.objects.create(business=b, amount=Decimal("1000"), category="transport", description="Bus")
    RetailExpense.objects.create(business=b, amount=Decimal("90000"), category="purchase", description="Stock")
    s = store_dashboard.summary(b, "today")
    assert s["revenue"] == Decimal("8400.00")            # 5200 + 800 + 2400
    assert s["transactions"] == 2 and s["average"] == Decimal("4200")
    assert s["gross_profit"] == Decimal("2400.00")        # 1200 + 300 + 900
    assert s["expenses"] == Decimal("1000.00") and s["stock_bought"] == Decimal("90000.00")
    assert s["net_profit"] == Decimal("1400.00")          # stock purchase is not an expense
    assert [r["receipt_ref"] for r in s["recent"]] == ["R2", "R1"]


def test_unknown_cost_never_inflates_profit():
    _, b = _shop()
    gift = RetailProduct.objects.create(business=b, name="Gift", cost_price=Decimal("0"), selling_price=Decimal("5000"),
                                        stock_quantity=Decimal("0"), unit="pcs")
    svc.receive_stock(business=b, product_id=gift.pk, quantity="5", unit_cost="0")
    _sell(b, [{"product_id": gift.pk, "quantity": "1"}], ref="R3")
    s = store_dashboard.summary(b, "today")
    assert s["revenue"] == Decimal("5000.00") and s["gross_profit"] == 0
    assert s["uncosted_revenue"] == Decimal("5000.00") and s["margin"] is None


def test_receivables_and_periods():
    _, b = _shop()
    p = _product(b, "Rice", "1000", "1500")
    _sell(b, [{"product_id": p.pk, "quantity": "2"}], method="credit", ref="R4",
          customer_name="Chikondi", payments={"cash": "1000", "credit": "rest"})
    old = RetailSale.objects.get(receipt_ref="R4")
    RetailSale.objects.filter(pk=old.pk).update(sold_at=timezone.now() - timedelta(days=10))
    assert store_dashboard.summary(b, "today")["revenue"] == 0
    assert store_dashboard.summary(b, "30d")["revenue"] == Decimal("3000.00")
    assert store_dashboard.summary(b, "7d")["revenue"] == 0
    s = store_dashboard.summary(b, "today")
    assert s["receivables"] == Decimal("2000.00") and s["debtors"] == 1
    assert store_dashboard.summary(b, "nonsense")["period"] == "today"


def test_rolled_back_sales_excluded():
    _, b = _shop()
    p = _product(b, "Oil", "3000", "4000")
    _sell(b, [{"product_id": p.pk, "quantity": "1"}], ref="R5")
    RetailSale.objects.filter(receipt_ref="R5").update(is_rolled_back=True)
    assert store_dashboard.summary(b, "today")["revenue"] == 0


def test_dashboard_renders_period_panel_and_recent_sales():
    c, b = _shop()
    p = _product(b, "Bread", "800", "1200")
    _sell(b, [{"product_id": p.pk, "quantity": "1"}], ref="R6")
    html = c.get(reverse("mixed_retail:dashboard") + "?period=7d").content.decode()
    for marker in ('data-testid="store-period"', 'data-testid="store-recent"', "Net profit", "Customers owe you",
                   'aria-current="page">Last 7 days', 'data-testid="store-week"', 'data-testid="store-payments"'):
        assert marker in html, marker


def test_reports_do_not_subtract_stock_purchases_twice():
    c, b = _shop()
    p = _product(b, "Flour", "1000", "1500")
    _sell(b, [{"product_id": p.pk, "quantity": "2"}], ref="R7")
    RetailExpense.objects.create(business=b, amount=Decimal("50000"), category="purchase", description="Flour bags")
    RetailExpense.objects.create(business=b, amount=Decimal("300"), category="transport", description="Taxi")
    r = c.get(reverse("mixed_retail:reports"))
    assert r.context["net_profit"] == Decimal("700.00")
    assert r.context["total_expenses"] == Decimal("300.00") and r.context["stock_bought"] == Decimal("50000.00")
