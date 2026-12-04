"""
Mixed payments and customer credit (liquor), using the shared allocation
service (wallet.payment_allocation).

Accounting rules verified:
- the sale (revenue, COGS, stock) is recorded once;
- only money actually received is posted to Cash & Bank, per method;
- the credit portion is a receivable owed by a named customer;
- a repayment moves money from receivable to cash and never adds revenue;
- reversals undo stock, credit and payments exactly; failures leave nothing.
"""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from inventory.business_kinds import BusinessKind
from inventory.models import LiquorStockBalance, MerchProduct
from inventory.models_verticals import (
    LiquorCredit,
    LiquorCreditPayment,
    LiquorCreditPaymentStatus,
    LiquorCreditStatus,
    LiquorSale,
)
from inventory.services import liquor_stock as S
from inventory.services.liquor_sale import create_liquor_sale_cart, void_liquor_cart, void_liquor_sale
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client
from wallet.models import CashBankTransaction, SalePayment

pytestmark = pytest.mark.critical
D = Decimal


@pytest.fixture
def bar(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    beer = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name="Castle Lite", category="beer",
                        bottles_per_crate=20, price_per_bottle=D("3000"), is_active=True, track_inventory=True)
    S.configure_product(beer)
    S.receive_stock(business=business, product_id=beer.pk, unit="crate", quantity=10, cost_per_unit=D("40000"),
                    user=user)
    return user, business, location, beer


def cash_in(business, method=None):
    qs = CashBankTransaction.objects.filter(business=business, direction="cash_in")
    if method:
        qs = qs.filter(payment_method=method)
    return qs.aggregate(t=Sum("amount"))["t"] or D("0")


def cash_out(business):
    return CashBankTransaction.objects.filter(business=business, direction="cash_out").aggregate(t=Sum("amount"))["t"] or D("0")


def bottles(beer):
    return LiquorStockBalance.objects.filter(product=beer).aggregate(u=Sum("units"))["u"] or 0


SPLIT = {"cash": "200000", "bank": "150000", "airtel_money": "100000", "mpamba": "", "credit": "150000"}


def sell_split(business, user, beer, payments=SPLIT, customer="Kondwani Phiri", key="mix-1"):
    return create_liquor_sale_cart(
        business=business, user=user, client_txn_id=key, payments=payments, customer_name=customer,
        lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 150},
               {"product_id": beer.pk, "unit": "bottle", "quantity": 50}],
    )


def test_spec_example_600k_split(bar):
    user, business, _, beer = bar
    r = sell_split(business, user, beer)
    assert r["total"] == D("600000.00") and r["received"] == D("450000.00") and r["credit"] == D("150000.00")

    # recorded once: two lines, 200 bottles out, revenue 600k, COGS 400k
    sales = LiquorSale.objects.filter(business=business)
    assert sales.count() == 2
    assert bottles(beer) == 0
    assert sales.aggregate(t=Sum("total_price"))["t"] == D("600000.00")
    assert sales.aggregate(t=Sum("total_cost"))["t"] == D("400000.00")

    # cash & bank: only what was received, per method
    assert cash_in(business) == D("450000.00")
    assert cash_in(business, "cash") == D("200000.00")
    assert cash_in(business, "bank") == D("150000.00")
    assert cash_in(business, "airtel_money") == D("100000.00")

    # one receivable for the customer
    credit = LiquorCredit.objects.get(pk=r["credit_id"])
    assert credit.amount == D("150000.00") and credit.customer_name == "Kondwani Phiri"
    assert set(sales.values_list("linked_credit_id", flat=True)) == {credit.pk}

    # line payment fields add up to the money received
    paid = sales.aggregate(c=Sum("cash_amount"), b=Sum("bank_amount"), m=Sum("mobile_money_amount"))
    assert (paid["c"], paid["b"], paid["m"]) == (D("200000.00"), D("150000.00"), D("100000.00"))

    # breakdown stored for receipts/history
    rows = dict(SalePayment.objects.filter(business=business).values_list("method", "amount"))
    assert rows == {"cash": D("200000.00"), "bank": D("150000.00"), "airtel_money": D("100000.00"),
                    "credit": D("150000.00")}


@pytest.mark.parametrize("payments,error", [
    ({"cash": "100000"}, "short"),
    ({"cash": "700000"}, "exceed"),
    ({"cash": "-1", "bank": "600001"}, "negative"),
    ({"cash": "abc", "bank": "600000"}, "valid amount"),
    ({"cash": "450000", "credit": "150000"}, "customer"),
])
def test_invalid_splits_leave_no_records(bar, payments, error):
    user, business, _, beer = bar
    with pytest.raises(ValidationError) as e:
        sell_split(business, user, beer, payments=payments, customer="" if error == "customer" else "X")
    assert error in " ".join(e.value.messages).lower()
    assert LiquorSale.all_objects.filter(business=business).count() == 0
    assert SalePayment.objects.filter(business=business).count() == 0
    assert cash_in(business) == 0
    assert bottles(beer) == 200


def test_duplicate_submission_records_once(bar):
    user, business, _, beer = bar
    sell_split(business, user, beer)
    again = sell_split(business, user, beer)
    assert again["duplicate"] is True
    assert LiquorSale.objects.filter(business=business).count() == 2
    assert cash_in(business) == D("450000.00")


def test_fully_paid_and_fully_credit(bar):
    user, business, _, beer = bar
    paid = create_liquor_sale_cart(business=business, user=user, payments={"mpamba": "30000"},
                                   lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 10}])
    assert paid["credit"] == 0 and cash_in(business, "mpamba") == D("30000.00")
    on_credit = create_liquor_sale_cart(business=business, user=user, payments={"credit": "30000"},
                                        customer_name="Tiwonge",
                                        lines=[{"product_id": beer.pk, "unit": "bottle", "quantity": 10}])
    assert on_credit["received"] == 0
    assert cash_in(business) == D("30000.00")  # credit added no cash
    assert all(s.is_credit for s in LiquorSale.objects.filter(cart_ref=on_credit["cart_ref"]))


def test_repayment_moves_money_without_new_revenue(bar):
    user, business, location, beer = bar
    r = sell_split(business, user, beer)
    revenue_before = LiquorSale.objects.filter(business=business).aggregate(t=Sum("total_price"))["t"]
    credit = LiquorCredit.objects.get(pk=r["credit_id"])

    p1 = LiquorCreditPayment.objects.create(credit=credit, amount=D("100000"), paid_by=user, method="bank")
    p1.approve(user)
    credit.refresh_from_db()
    assert credit.balance == D("50000.00") and credit.status == LiquorCreditStatus.PARTIAL
    assert cash_in(business, "bank") == D("250000.00")
    assert LiquorSale.objects.filter(business=business).aggregate(t=Sum("total_price"))["t"] == revenue_before

    # cannot overpay
    over = LiquorCreditPayment.objects.create(credit=credit, amount=D("60000"), paid_by=user)
    with pytest.raises(ValidationError):
        over.approve(user)

    p2 = LiquorCreditPayment.objects.create(credit=credit, amount=D("50000"), paid_by=user, method="cash")
    p2.approve(user)
    credit.refresh_from_db()
    assert credit.status == LiquorCreditStatus.SETTLED and credit.settled_by == user
    assert cash_in(business) == D("600000.00")  # everything collected

    # dashboard: revenue counted once at sale time, receivables zero
    client = setup_authenticated_client(user, business, location)
    ctx = client.get("/verticals/liquor/dashboard/").context
    assert ctx["revenue"] == D("600000.00")
    assert ctx["receivables"] == D("0.00")


def test_repayment_reversal_reinstates_debt(bar):
    user, business, _, beer = bar
    r = sell_split(business, user, beer)
    credit = LiquorCredit.objects.get(pk=r["credit_id"])
    pay = LiquorCreditPayment.objects.create(credit=credit, amount=D("150000"), paid_by=user, method="airtel_money")
    pay.approve(user)
    credit.refresh_from_db()
    assert credit.status == LiquorCreditStatus.SETTLED

    pay.reverse(user, reason="Transfer bounced")
    credit.refresh_from_db()
    pay.refresh_from_db()
    assert pay.status == LiquorCreditPaymentStatus.REVERSED
    assert credit.balance == D("150000.00") and credit.status == LiquorCreditStatus.OPEN
    assert credit.settled_by is None
    assert cash_out(business) == D("150000.00")


def test_void_whole_mixed_sale(bar):
    user, business, _, beer = bar
    r = sell_split(business, user, beer)
    credit = LiquorCredit.objects.get(pk=r["credit_id"])

    # refused while the customer has repaid part of the credit
    pay = LiquorCreditPayment.objects.create(credit=credit, amount=D("10000"), paid_by=user)
    pay.approve(user)
    with pytest.raises(ValidationError):
        void_liquor_cart(business=business, cart_ref=r["cart_ref"], user=user, reason="Customer returned all")
    pay.reverse(user, reason="Refunded")

    # a single line of a multi-line split sale cannot be voided on its own
    with pytest.raises(ValidationError):
        void_liquor_sale(business=business, sale_id=r["sale_ids"][0], user=user, reason="x")

    res = void_liquor_cart(business=business, cart_ref=r["cart_ref"], user=user, reason="Customer returned all")
    assert res["refunded"] == D("450000.00")
    assert bottles(beer) == 200
    credit.refresh_from_db()
    assert credit.status == LiquorCreditStatus.CANCELLED
    assert LiquorSale.objects.filter(business=business).count() == 0  # out of revenue
    assert cash_in(business) - cash_out(business) == D("0.00")  # 450k in + 10k in - 10k out - 450k out
    assert not SalePayment.objects.filter(business=business, is_reversed=False).exists()


def test_pos_split_over_http(bar):
    import json

    user, business, location, beer = bar
    client = setup_authenticated_client(user, business, location)
    r = client.post("/liquor/pos/", {
        "lines": json.dumps([{"product_id": beer.pk, "unit": "bottle", "quantity": 10}]),
        "split": "1", "pay_cash": "10000", "pay_mpamba": "5000", "pay_credit": "15000",
        "customer_name": "Chisomo", "client_txn_id": "http-1",
    }, HTTP_ACCEPT="application/json")
    assert r.status_code == 200, r.content[:300]
    assert cash_in(business) == D("15000.00")
    assert LiquorCredit.objects.get(business=business).amount == D("15000.00")


@pytest.mark.django_db
def test_sale_saved_without_split_keeps_its_payment_method():
    """A sale given only payment_method="bank" (no per-method amounts) stays a
    bank sale; save() used to force it to cash."""
    from decimal import Decimal

    from django.contrib.auth import get_user_model

    from inventory.models import MerchProduct
    from inventory.models_verticals import LiquorSale
    from tenants.models import Business

    user = get_user_model().objects.create_user(username="liq-pm", email="liq-pm@example.com", password="x-Pass-2026!")
    biz = Business.objects.create(name="Liquor PM Check", business_kind="liquor", created_by=user)
    product = MerchProduct.objects.create(business=biz, kind="liquor", name="PM Lager", category="beer", is_active=True)
    for method, field in (("bank", "bank_amount"), ("mobile_money", "mobile_money_amount"), ("cash", "cash_amount")):
        sale = LiquorSale.objects.create(business=biz, product=product, unit="bottle", quantity=2,
                                         unit_price=Decimal("1500"), total_price=Decimal("3000"),
                                         payment_method=method, sold_by=user)
        sale.refresh_from_db()
        assert sale.payment_method == method
        assert getattr(sale, field) == Decimal("3000")


def _whisky(business, user, price_per_shot=None):
    w = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name="Jameson 750ml", category="whisky",
                     container_volume_ml=750, serving_size_ml=25, price_per_bottle=D("45000"),
                     price_per_shot=price_per_shot, is_active=True, track_inventory=True)
    S.configure_product(w)
    S.receive_stock(business=business, product_id=w.pk, unit="bottle", quantity=3, cost_per_unit=D("30000"), user=user)
    return w


def test_credit_form_charges_the_unit_price_not_the_bottle_price(bar):
    """3 whisky shots on credit used to be billed as 3 bottles (MK 135,000)."""
    user, business, location, beer = bar
    client = setup_authenticated_client(user, business, location)
    whisky = _whisky(business, user)                       # no shot price configured yet
    client.post("/liquor/credits/record/", {"customer_name": "Chikondi", "product_id": whisky.pk,
                                            "quantity": "3", "unit": "shot"})
    assert not LiquorCredit.objects.filter(business=business).exists()   # refused, not billed as bottles

    whisky.price_per_shot = D("1500")
    whisky.save(update_fields=["price_per_shot"])
    client.post("/liquor/credits/record/", {"customer_name": "Chikondi", "product_id": whisky.pk,
                                            "quantity": "3", "unit": "shot"})
    assert LiquorCredit.objects.get(business=business).amount == D("4500.00")


def test_beer_cannot_be_sold_by_the_shot_on_credit(bar):
    user, business, location, beer = bar
    client = setup_authenticated_client(user, business, location)
    client.post("/liquor/credits/record/", {"customer_name": "Chikondi", "product_id": beer.pk,
                                            "quantity": "2", "unit": "shot"})
    assert not LiquorCredit.objects.filter(business=business).exists()


def test_record_credit_opens_the_till_in_credit_mode_and_cart_makes_one_credit(bar):
    import json

    user, business, location, beer = bar
    client = setup_authenticated_client(user, business, location)
    whisky = _whisky(business, user, price_per_shot=D("2000"))
    r = client.get("/liquor/credits/record/")
    assert r.status_code == 302 and r.url.endswith("?mode=credit")
    page = client.get(r.url)
    assert page.status_code == 200 and page.context["credit_mode"] is True

    r = client.post("/liquor/pos/", {
        "lines": json.dumps([{"product_id": whisky.pk, "unit": "shot", "quantity": 3},
                             {"product_id": beer.pk, "unit": "bottle", "quantity": 2}]),
        "sale_type": "credit", "customer_name": "Kondwani Banda", "customer_phone": "0991112233",
        "client_txn_id": "credit-cart-1",
    }, HTTP_ACCEPT="application/json")
    assert r.status_code == 200, r.content[:300]
    credit = LiquorCredit.objects.get(business=business)
    assert credit.amount == D("12000.00")                  # 3 x 2,000 + 2 x 3,000
    assert LiquorSale.objects.filter(linked_credit=credit).count() == 2
    assert cash_in(business) == D("0")                      # nothing received yet


def _agent_client(business, username):
    from django.contrib.auth import get_user_model
    from django.test import Client
    from tenants.models import Membership
    agent = get_user_model().objects.create_user(username=username, email=f"{username}@example.com",
                                                 password="Agent-Check-2026!", first_name="Chikondi")
    Membership.objects.create(user=agent, business=business, role="AGENT", status="ACTIVE")
    c = Client()
    c.force_login(agent)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    return agent, c


def test_agent_records_part_payments_clears_and_reverses_without_approval(bar):
    """No approval queue: whoever records a repayment is named on it, the balance
    drops at once, part-payments work, and a mistake can be reversed."""
    from django.urls import reverse
    user, business, _, beer = bar
    credit = LiquorCredit.objects.get(pk=sell_split(business, user, beer)["credit_id"])  # owes 150,000
    before_in = cash_in(business)
    agent, c = _agent_client(business, "bar-agent")

    r = c.post(reverse("liquor:submit_credit_payment", args=[credit.pk]), {"amount": "50000", "method": "cash"})
    assert r.status_code == 302
    pay = LiquorCreditPayment.objects.get(credit=credit)
    assert pay.status == LiquorCreditPaymentStatus.APPROVED and pay.paid_by == agent
    credit.refresh_from_db()
    assert credit.balance == D("100000.00") and credit.status == LiquorCreditStatus.PARTIAL
    assert cash_in(business) - before_in == D("50000.00")

    # over-payment is refused, nothing recorded
    c.post(reverse("liquor:submit_credit_payment", args=[credit.pk]), {"amount": "999999", "method": "cash"})
    assert LiquorCreditPayment.objects.filter(credit=credit).count() == 1

    # the agent reverses their own mistaken entry: debt back, cash out booked
    r = c.post(reverse("liquor:reverse_credit_payment", args=[pay.pk]), {"reason": "typed wrong amount"})
    assert r.status_code == 302
    pay.refresh_from_db(); credit.refresh_from_db()
    assert pay.status == LiquorCreditPaymentStatus.REVERSED and pay.reviewed_by == agent
    assert credit.balance == D("150000.00")
    assert cash_out(business) == D("50000.00")

    # another agent cannot reverse someone else's payment
    c.post(reverse("liquor:submit_credit_payment", args=[credit.pk]), {"amount": "20000", "method": "cash"})
    second = LiquorCreditPayment.objects.filter(credit=credit, status=LiquorCreditPaymentStatus.APPROVED).get()
    _, other = _agent_client(business, "bar-agent-2")
    other.post(reverse("liquor:reverse_credit_payment", args=[second.pk]), {"reason": "x"})
    second.refresh_from_db()
    assert second.status == LiquorCreditPaymentStatus.APPROVED

    # the agent clears the remaining balance in one tap
    r = c.post(reverse("liquor:clear_credit", args=[credit.pk]), {"method": "airtel_money"})
    assert r.status_code == 302
    credit.refresh_from_db()
    assert credit.balance == D("0.00") and credit.status == LiquorCreditStatus.SETTLED
    assert cash_in(business, "airtel_money") - D("100000.00") == D("130000.00")  # 100k from the sale + 130k cleared


def _spirit(business, name, user):
    p = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name=name, category="spirits",
                     container_volume_ml=750, serving_size_ml=25, price_per_bottle=D("30000"),
                     price_per_shot=D("1500"), is_active=True, track_inventory=True)
    S.configure_product(p)
    return p


def _edit_post(p, **over):
    data = {"category": "spirits", "name": p.name, "brand": "", "container_volume_ml": "750", "serving_size_ml": "25",
            "price_per_bottle": "30000", "price_per_serving": "1500", "cost_per_container": "", "cost_per_pack": "",
            "price_per_pack": "", "bottles_per_crate": "", "liquor_packaging": ""}
    data.update(over)
    return data


def test_product_edit_duplicate_name_is_a_form_error_not_a_crash(bar):
    """Production: POST /liquor/products/39/edit/ (Amarula) with name 'Malawi Gin'
    raised IntegrityError (business_id, name). It must be a clear form error."""
    from django.test import Client
    from django.urls import reverse
    user, business, _, _ = bar
    gin = _spirit(business, "Malawi Gin", user)
    amarula = _spirit(business, "Amarula", user)
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    url = reverse("liquor:v3_product_edit", args=[amarula.pk])

    r = c.post(url, _edit_post(amarula, name="Malawi Gin"))
    assert r.status_code == 200 and "already called" in r.content.decode()
    amarula.refresh_from_db(); assert amarula.name == "Amarula"
    r = c.post(url, _edit_post(amarula, name="malawi gin"))  # case-insensitive
    assert r.status_code == 200 and "already called" in r.content.decode()

    # saving unchanged, and a genuine rename, both work
    assert c.post(url, _edit_post(amarula)).status_code == 302
    assert c.post(url, _edit_post(amarula, name="Amarula Cream", price_per_bottle="32000")).status_code == 302
    amarula.refresh_from_db()
    assert amarula.name == "Amarula Cream" and amarula.price_per_bottle == D("32000")
    gin.refresh_from_db(); assert gin.name == "Malawi Gin"


def test_merchant_sets_prices_in_bulk_and_at_stock_in(bar):
    """Havilla Spot's own prices: editable in one screen and at stock-in;
    a confirmed price is remembered; past sales are not touched."""
    from django.test import Client
    from django.urls import reverse
    user, business, _, beer = bar  # Castle Lite: 20/crate, MK 3,000
    gin = _spirit(business, "Malawi Gin", user)
    sell_split(business, user, beer, payments={"cash": "600000"}, key="before-price")
    old_total = LiquorSale.objects.filter(business=business).aggregate(t=Sum("total_price"))["t"]
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()

    assert c.get(reverse("liquor:v3_prices")).status_code == 200
    r = c.post(reverse("liquor:v3_prices"), {f"price_per_bottle_{beer.pk}": "3500", f"bottles_per_crate_{beer.pk}": "24",
                                             f"price_per_shot_{gin.pk}": "1,200"})
    assert r.status_code == 302
    beer.refresh_from_db(); gin.refresh_from_db()
    assert beer.price_per_bottle == D("3500") and beer.bottles_per_crate == 24 and gin.price_per_shot == D("1200")
    assert LiquorSale.objects.filter(business=business).aggregate(t=Sum("total_price"))["t"] == old_total

    # invalid input: nothing saved
    c.post(reverse("liquor:v3_prices"), {f"price_per_bottle_{beer.pk}": "abc", f"price_per_shot_{gin.pk}": "999"})
    gin.refresh_from_db(); assert gin.price_per_shot == D("1200")

    # stock-in with the merchant's case cost and a new bottle price
    r = c.post(reverse("liquor:v3_stock_in"), {"product_id": beer.pk, "unit": "crate", "quantity": "2",
                                               "cost_per_unit": "50420.17", "price_per_bottle": "4000"})
    assert r.status_code == 302
    beer.refresh_from_db(); assert beer.price_per_bottle == D("4000")


def test_soft_drink_created_received_by_case_and_sold(bar):
    """Non-alcoholic products: own category, merchant prices, case of 24, sold singly."""
    from django.test import Client
    from django.urls import reverse
    user, business, _, _ = bar
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    r = c.post(reverse("liquor:v3_product_new"), {"category": "soft_drinks", "name": "Coca-Cola 300ml",
               "bottles_per_crate": "24", "cost_per_pack": "9600", "price_per_bottle": "700", "container_volume_ml": "300"})
    assert r.status_code == 302, r.content.decode()[:500]
    coke = MerchProduct.objects.get(business=business, name="Coca-Cola 300ml")
    from inventory import liquor_rules as R
    assert R.display_category(coke) == "soft_drinks" and coke.cost_per_bottle == D("400.00")
    assert R.stock_in_units(coke) == ("crate", "bottle") and R.sale_units(coke) == ("bottle",)
    r = c.post(reverse("liquor:v3_stock_in"), {"product_id": coke.pk, "unit": "crate", "quantity": "1", "cost_per_unit": "9600"})
    assert r.status_code == 302 and bottles(coke) == 24
    res = create_liquor_sale_cart(business=business, user=user, client_txn_id="coke-1", payments={"cash": "1400"},
                                  lines=[{"product_id": coke.pk, "unit": "bottle", "quantity": 2}])
    assert res["total"] == D("1400.00") and bottles(coke) == 22
    pos = c.get(reverse("liquor:v3_pos")).content.decode()
    assert "soft_drinks" in pos


def test_sale_shows_one_confirmation_then_category_tiles(bar):
    import json
    from django.test import Client
    from django.urls import reverse
    user, business, _, beer = bar
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    page = c.get(reverse("liquor:v3_pos")).content.decode()
    assert 'id="tiles"' in page and 'data-testid="sale-done"' not in page
    r = c.post(reverse("liquor:v3_pos"), {"lines": json.dumps([{"product_id": beer.pk, "unit": "bottle", "quantity": 2,
                                                                 "unit_price": "3000"}]),
                                          "payment_method": "cash", "client_txn_id": "done-1"},
               HTTP_ACCEPT="application/json")
    assert r.status_code == 200 and r.json()["ok"]
    done = c.get(reverse("liquor:v3_pos")).content.decode()
    assert 'data-testid="sale-done"' in done and "MK 6,000" in done and "2 items" in done
    assert 'data-testid="sale-done"' not in c.get(reverse("liquor:v3_pos")).content.decode()  # shown once


def _pos_post(c, lines, **extra):
    import json
    from django.urls import reverse
    data = {"lines": json.dumps(lines), "payment_method": "cash"}
    data.update(extra)
    return c.post(reverse("liquor:v3_pos"), data, HTTP_ACCEPT="application/json")


def test_price_changed_during_the_sale_is_recorded_and_optionally_remembered(bar):
    """Amarula shot priced MK 700: cashier sells it at MK 1,000 right in the sale.
    Revenue, cash and stock reconcile; only 'save as default' changes the price list."""
    from django.test import Client
    user, business, _, beer = bar
    am = _spirit(business, "Amarula", user)
    am.price_per_shot = D("700"); am.save(update_fields=["price_per_shot"])
    S.receive_stock(business=business, product_id=am.pk, unit="bottle", quantity=2, cost_per_unit=D("30000"), user=user)
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    cash0 = cash_in(business)

    # one-time price: recorded at 1,000, default stays 700
    r = _pos_post(c, [{"product_id": am.pk, "unit": "shot", "quantity": 3, "unit_price": "1000"}], client_txn_id="pe-1")
    assert r.json()["ok"]
    sale = LiquorSale.objects.filter(business=business, product=am).latest("pk")
    assert sale.total_price == D("3000.00") and cash_in(business) - cash0 == D("3000.00")
    am.refresh_from_db(); assert am.price_per_shot == D("700")

    # saved as default by a manager
    _pos_post(c, [{"product_id": am.pk, "unit": "shot", "quantity": 1, "unit_price": "1000", "save_default": True}],
              client_txn_id="pe-2")
    am.refresh_from_db(); assert am.price_per_shot == D("1000")
    assert LiquorSale.objects.filter(business=business, product=am).aggregate(t=Sum("total_price"))["t"] == D("4000.00")

    # credit + split at an edited beer price
    r = _pos_post(c, [{"product_id": beer.pk, "unit": "bottle", "quantity": 2, "unit_price": "3500"}],
                  client_txn_id="pe-3", split="1", pay_cash="2000", pay_credit="5000", customer_name="Mike")
    assert r.json()["ok"], r.content
    credit = LiquorCredit.objects.filter(business=business, customer_name="Mike").get()
    assert credit.amount == D("5000.00")
    beer.refresh_from_db(); assert beer.price_per_bottle == D("3000")  # one-time

    # an agent cannot change the default price list
    agent, ac = _agent_client(business, "price-agent")
    _pos_post(ac, [{"product_id": am.pk, "unit": "shot", "quantity": 1, "unit_price": "1500", "save_default": True}],
              client_txn_id="pe-4")
    am.refresh_from_db(); assert am.price_per_shot == D("1000")
    assert LiquorSale.objects.filter(business=business, product=am, total_price=D("1500.00")).exists()


def test_dashboard_trend_has_gross_profit_from_costed_sales_only(bar):
    from django.test import Client
    user, business, _, beer = bar
    sell_split(business, user, beer, payments={"cash": "600000"}, key="gp-1")  # 200 bottles: 600k revenue, 400k cost
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    data = c.get("/liquor/api/business-insights/?days=30").json()
    trend = data["revenue_trend"]
    assert sum(d["revenue"] for d in trend) == 600000
    assert sum(d["gross_profit"] for d in trend) == 200000


def test_products_page_groups_and_shows_prices(bar):
    from django.test import Client
    from django.urls import reverse
    user, business, _, beer = bar
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    html = c.get(reverse("liquor:v3_products")).content.decode()
    assert "Beer · 1" in html and "Castle Lite" in html and "MK 3,000" in html and 'id="pl-q"' in html


def test_inventory_hub_counts_the_same_stock_as_the_sell_screen(bar):
    """Hub used old shift snapshots and showed 0 bottles while selling showed stock."""
    from django.test import Client
    from django.urls import reverse
    user, business, _, beer = bar  # 10 crates x 20 = 200 bottles in the ledger
    c = Client(); c.force_login(user)
    s = c.session; s["active_business_id"] = business.pk; s.save()
    r = c.get(reverse("liquor:inventory_dashboard"))
    assert r.status_code == 200
    assert r.context["total_stock"] == 200 and r.context["out_of_stock_count"] == 0
    beer_battery = [b for b in r.context["category_batteries"] if b["key"] == "beer"][0]
    assert beer_battery["current_stock"] == 200 and beer_battery["percentage"] is None
