"""Phones dealer credit: give phones now, get paid later."""
import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from inventory.models import InventoryItem, Location, Product
from inventory.models_phone_credit import PhoneCredit
from sales.models import Sale
from tenants.models import Business, Membership

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def shop():
    biz = Business.objects.create(name="Credit Phones", business_kind="PHONES", slug="credit-phones", status="ACTIVE")
    loc = (Location.objects.filter(business=biz).order_by("-is_default", "pk").first()
           or Location.objects.create(business=biz, name="Main"))
    mgr = User.objects.create_user(username="mgr@credit.test", email="mgr@credit.test", password="x-pass-123")
    Membership.objects.create(user=mgr, business=biz, role="MANAGER", status="ACTIVE", location=loc)
    product = Product.objects.create(brand="Tecno", model="Spark 20")
    items = [
        InventoryItem.objects.create(business=biz, product=product, imei=f"35000000000000{i}", order_price=Decimal("150000"),
                                     selling_price=Decimal("200000"), current_location=loc, status="IN_STOCK")
        for i in range(3)
    ]
    c = Client()
    c.force_login(mgr)
    s = c.session
    s["active_business_id"] = biz.pk
    s.save()
    return {"biz": biz, "mgr": mgr, "items": items, "client": c}


def _give(shop, n=2, price="180000"):
    lines = [{"item_id": it.pk, "price": price} for it in shop["items"][:n]]
    return shop["client"].post(reverse("inventory:phone_credit_new"), {
        "dealer_name": "Chisomo Phones", "dealer_phone": "0999000111", "dealer_shop": "Limbe",
        "due_date": "2030-01-01", "lines": json.dumps(lines),
    })


def test_pages_load(shop):
    c = shop["client"]
    assert c.get(reverse("inventory:phone_credit")).status_code == 200
    assert c.get(reverse("inventory:phone_credit_new")).status_code == 200
    data = c.get(reverse("inventory:phone_credit_stock"), {"q": "Tecno"}).json()
    assert len(data["items"]) == 3


def test_give_on_credit_sells_phones_and_tracks_balance(shop):
    r = _give(shop)
    assert r.status_code == 302
    credit = PhoneCredit.objects.get(business=shop["biz"])
    assert credit.phones_count == 2
    assert credit.total == Decimal("360000.00")
    assert credit.balance == Decimal("360000.00")
    sold = InventoryItem.objects.filter(pk__in=[i.pk for i in shop["items"][:2]])
    assert all(i.status == "SOLD" for i in sold)
    assert Sale.objects.filter(item__in=sold, is_rolled_back=False).count() == 2
    # Credit is a receivable: nothing reached Cash & Bank yet
    from wallet.models import CashBankTransaction
    assert not CashBankTransaction.objects.filter(business=shop["biz"]).exists()

    detail = shop["client"].get(reverse("inventory:phone_credit_detail", args=[credit.pk]))
    assert detail.status_code == 200
    assert b"Chisomo Phones" in detail.content


def test_payments_reduce_balance_and_post_cash(shop):
    _give(shop)
    credit = PhoneCredit.objects.get(business=shop["biz"])
    c = shop["client"]
    c.post(reverse("inventory:phone_credit_pay", args=[credit.pk]), {"amount": "100000", "method": "airtel_money"})
    assert credit.balance == Decimal("260000.00")
    from wallet.models import CashBankTransaction
    assert CashBankTransaction.objects.filter(business=shop["biz"], category="Credit repayment").count() == 1

    # Cannot take more than is owed
    c.post(reverse("inventory:phone_credit_pay", args=[credit.pk]), {"amount": "999999", "method": "cash"})
    assert credit.balance == Decimal("260000.00")

    c.post(reverse("inventory:phone_credit_pay", args=[credit.pk]), {"amount": "260000", "method": "cash"})
    assert credit.balance == Decimal("0.00")
    assert credit.is_settled

    # Undo a payment: balance comes back
    pay = credit.payments.filter(method="cash").first()
    c.post(reverse("inventory:phone_credit_payment_undo", args=[pay.pk]))
    assert credit.balance == Decimal("260000.00")


def test_cannot_give_sold_phone_or_typo_price(shop):
    _give(shop, n=1)
    before = PhoneCredit.objects.count()
    r = _give(shop, n=1)  # same phone again
    assert r.status_code == 200
    assert PhoneCredit.objects.count() == before
    r = shop["client"].post(reverse("inventory:phone_credit_new"), {
        "dealer_name": "X", "lines": json.dumps([{"item_id": shop["items"][2].pk, "price": "180"}]),
    })
    assert r.status_code == 200
    assert InventoryItem.objects.get(pk=shop["items"][2].pk).status == "IN_STOCK"


def test_other_business_cannot_see_credit(shop):
    _give(shop, n=1)
    credit = PhoneCredit.objects.get(business=shop["biz"])
    other = Business.objects.create(name="Other", business_kind="PHONES", slug="other-credit", status="ACTIVE")
    u = User.objects.create_user(username="o@credit.test", email="o@credit.test", password="x-pass-123")
    Membership.objects.create(user=u, business=other, role="MANAGER", status="ACTIVE")
    c = Client()
    c.force_login(u)
    s = c.session
    s["active_business_id"] = other.pk
    s.save()
    assert c.get(reverse("inventory:phone_credit_detail", args=[credit.pk])).status_code == 404
