"""
General Store (Mixed Retail): one store, any product. Mixed carts with
serial-tracked and quantity items, decimal and whole units, split payments,
credit, weighted cost, reversals and tenant isolation.
"""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from inventory.business_kinds import BusinessKind
from inventory.models_mixed_retail import RetailCategory, RetailProduct, RetailSale, RetailSerialUnit
from inventory.services import mixed_retail as svc
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction, SalePayment

pytestmark = pytest.mark.critical
D = Decimal


def _cash_in(business):
    return CashBankTransaction.objects.filter(business=business, direction="cash_in").aggregate(
        t=Sum("amount"))["t"] or D("0")


@pytest.fixture
def store(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    mk = lambda **kw: RetailProduct.objects.create(business=business, **kw)  # noqa: E731
    phone = mk(name="Tecno Spark 20", unit="pcs", cost_price=D("150000"), selling_price=D("200000"), track_serials=True)
    svc.receive_stock(business=business, product_id=phone.pk, serials="IMEI-A\nIMEI-B", unit_cost="150000")
    p = dict(
        phone=phone,
        charger=mk(name="Charger", unit="pcs", cost_price=D("2500"), selling_price=D("5000"), stock_quantity=D("10")),
        water=mk(name="Water 500ml (pack of 12)", unit="pack", cost_price=D("4000"), selling_price=D("6000"),
                 stock_quantity=D("5")),
        sugar=mk(name="Sugar", unit="kg", cost_price=D("2000"), selling_price=D("3000"), stock_quantity=D("25")),
        shirt=mk(name="Shirt", unit="pcs", cost_price=D("6000"), selling_price=D("12000"), stock_quantity=D("4"),
                 size="L", color="Blue"),
    )
    return user, business, location, p


def _cart(p):
    return [
        {"product_id": p["phone"].pk, "serials": ["IMEI-A"]},
        {"product_id": p["charger"].pk, "quantity": "1"},
        {"product_id": p["water"].pk, "quantity": "2"},
        {"product_id": p["sugar"].pk, "quantity": "2.5"},
        {"product_id": p["shirt"].pk, "quantity": "1"},
    ]  # 200,000 + 5,000 + 12,000 + 7,500 + 12,000 = 236,500


def test_mixed_cart_one_receipt_one_stock_movement(store):
    user, business, _, p = store
    r = svc.sell(business=business, user=user, lines=_cart(p), receipt_ref="MIX-1")
    assert r["total"] == D("236500.00")
    # cost: 150,000 + 2,500 + 8,000 + 5,000 + 6,000
    assert r["cogs"] == D("171500.00") and r["profit"] == D("65000.00")
    for key, left in [("charger", "9"), ("water", "3"), ("sugar", "22.5"), ("shirt", "3")]:
        p[key].refresh_from_db()
        assert p[key].stock_quantity == D(left), key
    p["phone"].refresh_from_db()
    assert p["phone"].stock_quantity == 1
    assert RetailSerialUnit.objects.get(serial="IMEI-A").status == "sold"
    assert RetailSale.objects.filter(receipt_ref="MIX-1").count() == 5
    assert _cash_in(business) == D("236500.00")


def test_split_with_credit_600k_phone_example(store):
    user, business, _, p = store
    p["phone"].selling_price = D("600000")
    p["phone"].save()
    r = svc.sell(business=business, user=user, lines=[{"product_id": p["phone"].pk, "serials": "IMEI-B"}],
                 payments={"cash": "200000", "bank": "150000", "airtel_money": "100000", "credit": "150000"},
                 customer_name="Mphatso Banda", receipt_ref="SPLIT-1")
    assert (r["received"], r["credit"]) == (D("450000.00"), D("150000.00"))
    assert _cash_in(business) == D("450000.00")
    sale = RetailSale.objects.get(receipt_ref="SPLIT-1")
    assert (sale.amount_paid, sale.balance_due, sale.payment_method) == (D("450000.00"), D("150000.00"), "credit")
    assert SalePayment.objects.filter(business=business, method="credit").get().amount == D("150000.00")


def test_credit_balances_add_up_across_lines(store):
    user, business, _, p = store
    svc.sell(business=business, user=user, lines=_cart(p)[1:], payments={"cash": "10000", "credit": "rest"},
             customer_name="Thoko", receipt_ref="CR-1")
    rows = RetailSale.objects.filter(receipt_ref="CR-1")
    assert rows.aggregate(t=Sum("amount_paid"))["t"] == D("10000.00")
    assert rows.aggregate(t=Sum("balance_due"))["t"] == D("26500.00")


def test_invalid_split_and_oversell_write_nothing(store):
    user, business, _, p = store
    with pytest.raises(ValidationError):
        svc.sell(business=business, user=user, lines=_cart(p), payments={"cash": "1000"})
    with pytest.raises(ValidationError):
        svc.sell(business=business, user=user, lines=[{"product_id": p["shirt"].pk, "quantity": "5"}])
    with pytest.raises(ValidationError):  # serial not in stock
        svc.sell(business=business, user=user, lines=[{"product_id": p["phone"].pk, "serials": "NOPE"}])
    with pytest.raises(ValidationError):  # half a shirt
        svc.sell(business=business, user=user, lines=[{"product_id": p["shirt"].pk, "quantity": "0.5"}])
    assert not RetailSale.objects.exists() and _cash_in(business) == 0
    p["shirt"].refresh_from_db()
    assert p["shirt"].stock_quantity == 4


def test_duplicate_submit_is_ignored(store):
    user, business, _, p = store
    svc.sell(business=business, user=user, lines=_cart(p)[1:2], receipt_ref="DUP")
    again = svc.sell(business=business, user=user, lines=_cart(p)[1:2], receipt_ref="DUP")
    assert again["duplicate"] and RetailSale.objects.count() == 1 and _cash_in(business) == D("5000.00")


def test_reverse_returns_stock_serials_and_money(store):
    user, business, _, p = store
    svc.sell(business=business, user=user, lines=_cart(p), receipt_ref="REV")
    svc.reverse_sale(business=business, receipt_ref="REV", user=user, reason="Customer returned")
    p["sugar"].refresh_from_db()
    p["phone"].refresh_from_db()
    assert p["sugar"].stock_quantity == D("25") and p["phone"].stock_quantity == 2
    assert RetailSerialUnit.objects.get(serial="IMEI-A").status == "in_stock"
    out = CashBankTransaction.objects.filter(business=business, direction="cash_out").aggregate(t=Sum("amount"))["t"]
    assert out == D("236500.00")
    # the returned phone can be sold again
    svc.sell(business=business, user=user, lines=[{"product_id": p["phone"].pk, "serials": "IMEI-A"}])
    with pytest.raises(ValidationError):
        svc.reverse_sale(business=business, receipt_ref="REV", user=user)


def test_weighted_cost_keeps_history(store):
    user, business, _, p = store
    svc.sell(business=business, user=user, lines=[{"product_id": p["charger"].pk, "quantity": "2"}], receipt_ref="H1")
    svc.receive_stock(business=business, product_id=p["charger"].pk, quantity="8", unit_cost="4000")
    p["charger"].refresh_from_db()
    assert p["charger"].stock_quantity == 16 and p["charger"].cost_price == D("3250.00")  # (8x2500 + 8x4000)/16
    assert RetailSale.objects.get(receipt_ref="H1").cost_price_snapshot == D("2500.00")


def test_serial_stock_in_rejects_duplicates(store):
    user, business, _, p = store
    with pytest.raises(ValidationError):
        svc.receive_stock(business=business, product_id=p["phone"].pk, serials="IMEI-A")
    with pytest.raises(ValidationError):
        svc.receive_stock(business=business, product_id=p["phone"].pk, serials="X1\nx1")
    with pytest.raises(ValidationError):  # serial product needs serials, not a number
        svc.receive_stock(business=business, product_id=p["phone"].pk, quantity="3")


def test_device_cost_is_its_own_purchase_price(store):
    user, business, _, p = store
    svc.receive_stock(business=business, product_id=p["phone"].pk, serials="IMEI-C", unit_cost="170000")
    r = svc.sell(business=business, user=user, lines=[{"product_id": p["phone"].pk, "serials": ["IMEI-C"]}])
    assert r["cogs"] == D("170000.00")


def test_other_business_cannot_sell_my_products(store, db):
    user, business, _, p = store
    other_user, other_biz, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    with pytest.raises(ValidationError):
        svc.sell(business=other_biz, user=other_user, lines=[{"product_id": p["charger"].pk, "quantity": "1"}])


def test_custom_category_of_another_business_is_refused(store, db):
    user, business, location, p = store
    _, other_biz, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    from inventory.models_mixed_retail import RetailDepartment

    dept = RetailDepartment.objects.create(business=other_biz, name="Secret dept")
    cat = RetailCategory.objects.create(business=other_biz, department=dept, name="Secret cat")
    client = setup_authenticated_client(user, business, location)
    client.post("/mixed-retail/products/add/", {"name": "Sneaky", "department_id": dept.pk, "category_id": cat.pk,
                                                "selling_price": "100"})
    assert not RetailProduct.objects.filter(name="Sneaky").exists()


def test_till_over_http_mixed_cart_with_deposit(store):
    import json

    user, business, location, p = store
    client = setup_authenticated_client(user, business, location)
    page = client.get("/mixed-retail/sell/").content.decode()
    assert "IMEI-A" in page  # serial picker data
    client.post("/mixed-retail/sell/", {
        "lines": json.dumps(_cart(p)), "payment_method": "credit", "amount_paid": "36500",
        "customer_name": "Grace", "receipt_ref": "WEB-MIX",
    })
    rows = RetailSale.objects.filter(receipt_ref="WEB-MIX")
    assert rows.count() == 5
    assert rows.aggregate(t=Sum("balance_due"))["t"] == D("200000.00")
    assert _cash_in(business) == D("36500.00")


def test_store_illustrations_and_tender_choices(store):
    user, business, location, products = store
    client = setup_authenticated_client(user, business, location)
    till = client.get("/mixed-retail/sell/")
    assert till.status_code == 200
    html = till.content.decode()
    for image in ("partners/airtel-logo.svg", "partners/tnm-logo.svg", "payments/cash.svg",
                  "payments/bank.svg", "payments/credit.svg"):
        assert image in html
    assert 'value="tnm_mpamba"' in html and 'name="split"' in html
    assert all(row["picture"] for row in till.context["product_data"])
    assert b"charger.svg" in client.get("/mixed-retail/products/").content
    RetailProduct.objects.create(business=business, name="Bed (frame) · Double · Leather")
    RetailProduct.objects.create(business=business, name="Mwayi bespoke order")
    shelf = client.get("/mixed-retail/products/").content
    assert b"bed-frame.svg" in shelf and b'src=""' not in shelf
    for path in ("dashboard", "products", "stock-in", "sell", "sales"):
        page = client.get(f"/mixed-retail/{path}/")
        assert page.status_code == 200
        assert b"store-awning.svg" not in page.content


def test_store_mix_uses_live_receipts_once_and_keeps_legacy_sales(store):
    user, business, location, products = store
    client = setup_authenticated_client(user, business, location)
    # Two lines, four methods, one receipt. The sale lines say "credit".
    svc.sell(business=business, user=user, lines=_cart(products)[1:3], receipt_ref="SPLIT",
             payments={"airtel_money": "7000", "mpamba": "5000", "cash": "2000", "credit": "3000"},
             customer_name="Test buyer")
    # A sale from before allocations had only a payment_method.
    RetailSale.objects.create(business=business, product=products["charger"], quantity=1, unit_price=5000,
                              total_amount=5000, payment_method="cash", receipt_ref="", created_by=user,
                              cost_price_snapshot=2500)
    _, other, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL)
    SalePayment.objects.create(business=other, reference="retail:receipt:SPLIT", method="bank", amount=900)
    SalePayment.objects.create(business=business, reference="retail:receipt:UNRELATED", method="bank", amount=900)
    SalePayment.objects.create(business=business, reference="retail:receipt:SPLIT", method="bank", amount=200,
                               is_reversed=True)
    page = client.get("/mixed-retail/dashboard/")
    assert page.context["today_count"] == 2
    mix = page.context["payment_mix_labeled"]
    assert {row["method"]: row["total"] for row in mix} == {
        "airtel_money": 7000, "tnm_mpamba": 5000, "cash": 7000, "credit": 3000
    }
    assert sum(row["total"] for row in mix) == page.context["month_sales"] == 22000
    history = client.get("/mixed-retail/sales/")
    assert history.status_code == 200
    for sale in history.context["sales"]:
        keys = {method for method, label in sale.receipt_methods}
        assert keys == ({"airtel_money", "mpamba", "cash", "credit"} if sale.receipt_ref else {"cash"})
    svc.reverse_sale(business=business, receipt_ref="SPLIT", user=user)
    after = client.get("/mixed-retail/dashboard/").context["payment_mix_labeled"]
    assert [(row["method"], row["total"], row["share"]) for row in after] == [("cash", 5000, 100)]


def test_department_dashboard_uses_live_sales_and_excludes_services_from_restock(store):
    from inventory.models_mixed_retail import RetailDepartment

    user, business, location, products = store
    clothing = RetailDepartment.objects.create(name="Tailoring", slug="tailoring", business=business)
    products["shirt"].department = clothing
    products["shirt"].save(update_fields=["department"])
    RetailProduct.objects.create(name="Alterations", unit="service", business=business, department=clothing)
    client = setup_authenticated_client(user, business, location)
    svc.sell(business=business, user=user, lines=[{"product_id": products["shirt"].pk, "quantity": "1"}],
             receipt_ref="CLOTH")
    page = client.get("/mixed-retail/dashboard/")
    assert page.context["store_week"][-1]["total"] == 12000 and len(page.context["store_week"]) == 7
    assert page.context["featured_departments"][0] == clothing
    assert page.context["shop_mix"][0]["variants"] == 1
    assert not any(p.unit == "service" for p in page.context["restock"])
    assert page.context["out_of_stock_count"] == 0
    svc.reverse_sale(business=business, receipt_ref="CLOTH", user=user)
    assert not client.get("/mixed-retail/dashboard/").context["week_total"]
