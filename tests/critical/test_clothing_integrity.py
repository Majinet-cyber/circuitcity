"""
Clothing & footwear: normal (search) selling and barcode scanning share one
path; sizes/colours, common stock and barcoded units; discounts, split and
credit payments, returns, weighted cost, custom sizes.
"""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_clothing_barcode import ClothingBarcodeUnit
from inventory.models_verticals import ClothingSale, ClothingVariant
from inventory.services import clothing_sales as svc
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction

pytestmark = pytest.mark.critical
D = Decimal


def _cash(business, direction="cash_in"):
    return CashBankTransaction.objects.filter(business=business, direction=direction).aggregate(
        t=Sum("amount"))["t"] or D("0")


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    mk = lambda **kw: MerchProduct.objects.create(business=business, kind=BusinessKind.CLOTHING,  # noqa: E731
                                                  is_active=True, **kw)
    tee = mk(name="Plain T-shirt", cost_price=D("3000"), selling_price=D("7000"), quantity_in_stock=0,
             category="custom-tees")
    tee_m = ClothingVariant.objects.create(product=tee, size="M", color="Black", quantity_in_stock=5)
    tee_l = ClothingVariant.objects.create(product=tee, size="L", color="Black", quantity_in_stock=1)
    belt = mk(name="Leather belt", cost_price=D("4000"), selling_price=D("9000"), quantity_in_stock=10,
              barcode="BELT001")  # no sizes / colours
    sneaker = mk(name="Runner sneaker", cost_price=D("20000"), selling_price=D("45000"), quantity_in_stock=0)
    unit = ClothingBarcodeUnit.objects.create(business=business, location=location, product=sneaker,
                                              barcode="SNK-42-0001", size="42.5", category="shoes",
                                              cost_price=D("21000"), selling_price=D("45000"))
    return user, business, location, dict(tee=tee, tee_m=tee_m, tee_l=tee_l, belt=belt, sneaker=sneaker, unit=unit)


def test_mixed_cart_all_three_stock_kinds(shop):
    user, business, _, x = shop
    r = svc.sell(business=business, user=user, receipt_ref="C1", lines=[
        {"variant_id": x["tee_m"].pk, "quantity": 2},
        {"product_id": x["belt"].pk, "quantity": 1, "unit_price": "8000"},   # discounted
        {"barcode": "snk-42-0001"},                                           # scanned (case-insensitive)
    ])
    assert r["total"] == D("67000.00")                 # 14,000 + 8,000 + 45,000
    assert r["cogs"] == D("31000.00")                  # 6,000 + 4,000 + 21,000 (unit's own cost)
    assert r["discount"] == D("1000.00")
    x["tee_m"].refresh_from_db(); x["belt"].refresh_from_db(); x["unit"].refresh_from_db()
    assert (x["tee_m"].quantity_in_stock, x["belt"].quantity_in_stock, x["unit"].status) == (3, 9, "SOLD")
    assert _cash(business) == D("67000.00")


def test_no_oversell_wrong_size_or_double_unit_sale(shop):
    user, business, _, x = shop
    with pytest.raises(ValidationError):
        svc.sell(business=business, user=user, lines=[{"variant_id": x["tee_l"].pk, "quantity": 2}])
    with pytest.raises(ValidationError):  # product with sizes needs a size
        svc.sell(business=business, user=user, lines=[{"product_id": x["tee"].pk, "quantity": 1}])
    svc.sell(business=business, user=user, lines=[{"barcode": "SNK-42-0001"}])
    with pytest.raises(ValidationError):
        svc.sell(business=business, user=user, lines=[{"barcode": "SNK-42-0001"}])
    with pytest.raises(ValidationError):  # half a belt
        svc.sell(business=business, user=user, lines=[{"product_id": x["belt"].pk, "quantity": "1.5"}])
    assert ClothingSale.objects.count() == 1


def test_resolve_code_for_scanning(shop):
    user, business, _, x = shop
    assert svc.resolve_code(business, "SNK-42-0001")["kind"] == "unit"
    assert svc.resolve_code(business, "BELT001")["kind"] == "product"
    tee_code = x["tee_m"].variant_sku or "VAR-TEE-M"
    if not x["tee_m"].variant_sku:
        ClothingVariant.objects.filter(pk=x["tee_m"].pk).update(variant_sku=tee_code)
    assert svc.resolve_code(business, tee_code)["variant_id"] == x["tee_m"].pk
    with pytest.raises(ValidationError):
        svc.resolve_code(business, "NOPE")


def test_split_credit_and_whole_receipt_return(shop):
    user, business, _, x = shop
    svc.sell(business=business, user=user, receipt_ref="C2", customer_name="Chikondi",
             lines=[{"variant_id": x["tee_m"].pk, "quantity": 2}, {"product_id": x["belt"].pk, "quantity": 1}],
             payments={"cash": "10000", "tnm_mpamba": "3000", "credit": "10000"}
             if False else {"cash": "10000", "mpamba": "3000", "credit": "10000"})
    assert _cash(business) == D("13000.00")
    with pytest.raises(ValidationError):  # partial return of a credit receipt
        svc.return_items(business=business, receipt_ref="C2", user=user,
                         sale_ids=[ClothingSale.objects.filter(receipt_ref="C2").first().pk])
    svc.return_items(business=business, receipt_ref="C2", user=user, reason="Wrong colour")
    x["tee_m"].refresh_from_db(); x["belt"].refresh_from_db()
    assert (x["tee_m"].quantity_in_stock, x["belt"].quantity_in_stock) == (5, 10)
    assert _cash(business, "cash_out") == D("13000.00")
    assert not ClothingSale.objects.filter(receipt_ref="C2").exists()           # excluded from totals
    assert ClothingSale.all_objects.filter(receipt_ref="C2", is_voided=True).count() == 2  # kept for audit
    with pytest.raises(ValidationError):  # cannot return twice
        svc.return_items(business=business, receipt_ref="C2", user=user)


def test_partial_return_refunds_only_that_line_and_unit_back_in_stock(shop):
    user, business, _, x = shop
    svc.sell(business=business, user=user, receipt_ref="C3",
             lines=[{"barcode": "SNK-42-0001"}, {"product_id": x["belt"].pk, "quantity": 2}])
    shoe = ClothingSale.objects.get(receipt_ref="C3", barcode_unit=x["unit"])
    svc.return_items(business=business, receipt_ref="C3", user=user, sale_ids=[shoe.pk], reason="Too small")
    x["unit"].refresh_from_db()
    assert x["unit"].status == "IN_STOCK"
    assert _cash(business, "cash_out") == D("45000.00")
    # exchange = return + new sale; the returned shoe can be sold again
    svc.sell(business=business, user=user, lines=[{"barcode": "SNK-42-0001"}])
    assert ClothingSale.objects.aggregate(t=Sum("total_price"))["t"] == D("63000.00")  # 18,000 belts + 45,000


def test_duplicate_submit_and_weighted_cost(shop):
    user, business, _, x = shop
    svc.sell(business=business, user=user, receipt_ref="DUP", lines=[{"product_id": x["belt"].pk, "quantity": 1}])
    again = svc.sell(business=business, user=user, receipt_ref="DUP",
                     lines=[{"product_id": x["belt"].pk, "quantity": 1}])
    assert again["duplicate"] and ClothingSale.objects.count() == 1
    svc.receive(business=business, product_id=x["belt"].pk, quantity=9, unit_cost="5000")
    x["belt"].refresh_from_db()
    assert x["belt"].quantity_in_stock == 18 and x["belt"].cost_price == D("4500.00")
    assert ClothingSale.objects.get(receipt_ref="DUP").unit_cost == D("4000.00")


def test_stock_value_counts_variants_and_units(shop):
    user, business, _, x = shop
    # belts 10 x 4,000 + tees 6 x 3,000 + sneaker unit 21,000
    assert svc.stock_value(business) == D("79000.00")


def test_old_rollback_endpoint_now_really_cancels(shop):
    user, business, location, x = shop
    svc.sell(business=business, user=user, receipt_ref="RB", lines=[{"product_id": x["belt"].pk, "quantity": 1}])
    sale = ClothingSale.objects.get(receipt_ref="RB")
    client = setup_authenticated_client(user, business, location)
    client.post(f"/verticals/clothing/sales/{sale.pk}/rollback/")
    client.post(f"/verticals/clothing/sales/{sale.pk}/rollback/")  # second click does nothing
    x["belt"].refresh_from_db()
    assert x["belt"].quantity_in_stock == 10
    assert not ClothingSale.objects.filter(receipt_ref="RB").exists()
    assert _cash(business, "cash_out") == D("9000.00")


def test_legacy_sale_return_refunds_what_was_posted(shop, django_capture_on_commit_callbacks):
    """A sale recorded before receipts (no allocation) was posted to Cash &
    Bank by the generic signal; returning it refunds exactly that."""
    user, business, location, x = shop
    with django_capture_on_commit_callbacks(execute=True):
        old = ClothingSale.objects.create(business=business, product=x["belt"], quantity=1, unit_price=D("9000"),
                                          total_price=D("9000"), unit_cost=D("4000"), total_cost=D("4000"),
                                          payment_method="cash", sold_by=user)
    assert _cash(business) == D("9000.00")
    client = setup_authenticated_client(user, business, location)
    client.post(f"/verticals/clothing/sales/{old.pk}/rollback/")
    assert _cash(business, "cash_out") == D("9000.00")
    x["belt"].refresh_from_db()
    assert x["belt"].quantity_in_stock == 11


def test_scan_api_uses_same_rules(shop, django_capture_on_commit_callbacks):
    import json

    user, business, location, x = shop
    client = setup_authenticated_client(user, business, location)
    with django_capture_on_commit_callbacks(execute=True):
        r1 = client.post("/verticals/clothing/api/fast-sell/sell-unified/", json.dumps(
            {"kind": "tracked_unit", "tracked_unit_id": x["unit"].pk, "payment_method": "cash"}),
            content_type="application/json").json()
        r2 = client.post("/verticals/clothing/api/fast-sell/sell-unified/", json.dumps(
            {"kind": "tracked_unit", "tracked_unit_id": x["unit"].pk}), content_type="application/json").json()
    assert r1["ok"] and not r2["ok"]
    assert _cash(business) == D("45000.00")  # posted once, not again by the signal


def test_till_page_search_and_sell_without_barcode(shop):
    import json

    user, business, location, x = shop
    client = setup_authenticated_client(user, business, location)
    page = client.get("/verticals/clothing/sell/")
    assert page.status_code == 200
    html = page.content.decode()
    assert "Plain T-shirt (M / Black)" in html and "SNK-42-0001" in html and "Leather belt" in html
    client.post("/verticals/clothing/sell/", {
        "lines": json.dumps([{"variant_id": x["tee_m"].pk, "quantity": 1}, {"product_id": x["belt"].pk, "quantity": 1}]),
        "split": "1", "pay_cash": "6000", "pay_airtel": "5000", "pay_credit": "5000", "customer_name": "Tadala",
        "receipt_ref": "WEB-CL",
    })
    assert ClothingSale.objects.filter(receipt_ref="WEB-CL").count() == 2
    assert client.get("/verticals/clothing/api/resolve/?code=BELT001").json()["item"]["product_id"] == x["belt"].pk


def test_payment_method_case_does_not_turn_bank_into_cash(shop):
    """Older screens post "BANK"; it used to miss the method table and be booked as cash."""
    from wallet.models import SalePayment

    user, business, _, x = shop
    svc.sell(business=business, user=user, receipt_ref="CASE1", payment_method="BANK",
             lines=[{"product_id": x["belt"].pk, "quantity": 1}])
    assert ClothingSale.objects.get(receipt_ref="CASE1").payment_method == "bank"
    methods = set(SalePayment.objects.filter(business=business, reference="clothing:receipt:CASE1")
                  .values_list("method", flat=True))
    assert methods == {"bank"}


def test_fast_stock_in_page_really_saves(shop):
    """The page used to say "Added" and save nothing."""
    from django.contrib.messages import get_messages
    from django.urls import reverse

    user, business, location, x = shop
    client = setup_authenticated_client(user, business, location)
    url = reverse("verticals:clothing_fast_stock_in")
    assert b'name="product_id"' in client.get(url).content
    client.post(url, {"product_id": x["belt"].pk, "quantity": "5", "cost_price": "5000", "selling_price": "9500"})
    x["belt"].refresh_from_db()
    assert x["belt"].quantity_in_stock == 15
    assert x["belt"].cost_price == D("4333.33")            # (10 x 4,000 + 5 x 5,000) / 15
    assert x["belt"].selling_price == D("9500.00")

    for bad in ("NaN", "Infinity", "-2", "1.5", "lots"):
        resp = client.post(url, {"product_id": x["belt"].pk, "quantity": bad})
        assert resp.status_code == 302
        assert any("Nothing was added" in str(m) for m in get_messages(resp.wsgi_request))
    resp = client.post(url, {"product_id": x["tee"].pk, "quantity": "2"})     # has sizes: choose one
    assert any("size / colour" in str(m) for m in get_messages(resp.wsgi_request))
    x["belt"].refresh_from_db()
    assert x["belt"].quantity_in_stock == 15
