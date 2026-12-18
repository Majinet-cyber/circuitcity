"""Shared offline sync engine: exactly-once, conflicts kept, server-side revalidation."""
import json
from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models_mixed_retail import RetailExpense, RetailProduct, RetailSale, RetailSerialUnit
from inventory.services import mixed_retail as svc
from offline.models import OfflineDevice, SyncOperation

pytestmark = pytest.mark.django_db
SYNC = "offline:sync"


@pytest.fixture
def on(settings):
    settings.EMAJINET_OFFLINE = True
    return settings


def _shop(role="MANAGER"):
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role=role)
    return setup_authenticated_client(user, business, location), business, user


def _second_device(business, role="AGENT"):
    """Another user of the same business on another phone."""
    from django.contrib.auth import get_user_model
    from tenants.models import Membership

    from tests.critical.conftest import setup_authenticated_client

    u = get_user_model().objects.create_user(username=f"agent{business.pk}", password="testpass123",
                                             email=f"a{business.pk}@x.test")
    Membership.objects.create(user=u, business=business, role=role, is_active=True)
    loc = business.locations.first() if hasattr(business, "locations") else None
    return setup_authenticated_client(u, business, loc), u


def _product(business, name="Sugar 2kg", qty="5", cost="2000", price="2600", serials=None):
    p = RetailProduct.objects.create(business=business, name=name, cost_price=Decimal(cost), selling_price=Decimal(price),
                                     stock_quantity=Decimal("0"), unit="pcs", track_serials=bool(serials))
    if serials:
        svc.receive_stock(business=business, product_id=p.pk, serials="\n".join(serials), unit_cost=cost)
    elif Decimal(qty) > 0:
        svc.receive_stock(business=business, product_id=p.pk, quantity=qty, unit_cost=cost)
    p.refresh_from_db()
    return p


def _sale_op(op_id, product, qty="1", serials=None, method="cash", offline=True, price=None, **payload):
    line = {"product_id": product.pk, "quantity": qty, "unit_price": price or "", "serials": serials or []}
    return {"id": op_id, "type": "retail.sale", "offline": offline, "created_at": "2026-12-18T09:00:00Z",
            "payload": {"lines": [line], "payment_method": method, **payload}}


def _sync(c, business, user, ops, device="dev-1", **extra):
    body = {"device_id": device, "app_version": "2.1.0", "business_id": business.pk, "user_id": user.pk,
            "pending": len(ops), "ops": ops, **extra}
    return c.post(reverse(SYNC), data=json.dumps(body), content_type="application/json")


# ------------------------------------------------------------------ exactly once
def test_offline_sale_applies_once_even_when_resent(on):
    c, b, u = _shop()
    p = _product(b)
    op = _sale_op("L0000000001A", p, qty="2")
    r1 = _sync(c, b, u, [op]).json()
    assert r1["ok"] and r1["acks"][0]["status"] == "applied"
    # Acknowledgement lost: the phone sends the same record again (twice).
    r2 = _sync(c, b, u, [op]).json()
    r3 = _sync(c, b, u, [op, op]).json()
    assert r2["acks"][0]["status"] == "applied" and r2["acks"][0]["duplicate"]
    assert all(a["duplicate"] for a in r3["acks"])
    assert RetailSale.objects.filter(business=b, receipt_ref="L0000000001A").count() == 1
    p.refresh_from_db()
    assert p.stock_quantity == Decimal("3")
    assert SyncOperation.objects.get(business=b, client_op_id="L0000000001A").attempts == 4


def test_offline_price_is_preserved(on):
    c, b, u = _shop()
    p = _product(b, price="2600")
    _sync(c, b, u, [_sale_op("L0000000002A", p, price="2500")])
    p.selling_price = Decimal("3000"); p.save()  # price changed after the offline sale
    s = RetailSale.objects.get(business=b, receipt_ref="L0000000002A")
    assert s.unit_price == Decimal("2500.00") and s.total_amount == Decimal("2500.00")


def test_multiple_offline_sales_in_one_batch(on):
    c, b, u = _shop()
    p = _product(b, qty="10")
    ops = [_sale_op(f"L00000000{i:02d}B", p) for i in range(5)]
    acks = _sync(c, b, u, ops).json()["acks"]
    assert [a["status"] for a in acks] == ["applied"] * 5
    p.refresh_from_db(); assert p.stock_quantity == Decimal("5")


# ------------------------------------------------------------------ conflicts
def test_two_devices_sell_the_same_imei(on):
    c1, b, u1 = _shop()
    c2, u2 = _second_device(b)
    phone = _product(b, name="TECNO SPARK 40", cost="250000", price="300000", serials=["356938035643809"])
    a = _sync(c1, b, u1, [_sale_op("LDEVICE1SALE", phone, serials=["356938035643809"])], device="d1").json()["acks"][0]
    z = _sync(c2, b, u2, [_sale_op("LDEVICE2SALE", phone, serials=["356938035643809"])], device="d2").json()["acks"][0]
    assert a["status"] == "applied"
    assert z["status"] == "conflict" and z["code"] == "serial_unavailable"
    kept = SyncOperation.objects.get(business=b, client_op_id="LDEVICE2SALE")
    assert kept.payload["lines"][0]["serials"] == ["356938035643809"]  # original kept, never discarded
    assert RetailSerialUnit.objects.get(serial="356938035643809").status == RetailSerialUnit.SOLD
    assert RetailSale.objects.filter(business=b, is_rolled_back=False).count() == 1


def test_last_item_sold_by_two_offline_agents_then_reconciled_by_retry(on):
    c1, b, u1 = _shop()
    c2, u2 = _second_device(b)
    p = _product(b, qty="1")
    assert _sync(c1, b, u1, [_sale_op("LLASTITEM001", p)], device="d1").json()["acks"][0]["status"] == "applied"
    z = _sync(c2, b, u2, [_sale_op("LLASTITEM002", p)], device="d2").json()["acks"][0]
    assert z["status"] == "conflict" and z["code"] == "insufficient_stock"
    # Manager stocks in, then retries: the second sale is applied exactly once.
    svc.receive_stock(business=b, product_id=p.pk, quantity="1", unit_cost="2000")
    op = SyncOperation.objects.get(business=b, client_op_id="LLASTITEM002")
    r = c1.post(reverse("offline:resolve", args=[op.pk]), {"action": "retry"})
    assert r.status_code == 302
    op.refresh_from_db(); assert op.status == "applied" and op.resolved_by_id == u1.pk
    c1.post(reverse("offline:resolve", args=[op.pk]), {"action": "retry"})  # second click: no-op
    assert RetailSale.objects.filter(business=b, receipt_ref="LLASTITEM002").count() == 1


def test_deactivated_product_is_a_conflict_and_can_be_dismissed_with_reason(on):
    c, b, u = _shop()
    p = _product(b)
    p.is_active = False; p.save()
    ack = _sync(c, b, u, [_sale_op("LINACTIVE001", p)]).json()["acks"][0]
    assert ack["status"] == "conflict" and ack["code"] == "product_inactive"
    op = SyncOperation.objects.get(business=b, client_op_id="LINACTIVE001")
    c.post(reverse("offline:resolve", args=[op.pk]), {"action": "dismiss", "note": "Customer refunded in cash"})
    op.refresh_from_db()
    assert op.status == "dismissed" and op.resolution_note == "Customer refunded in cash"
    assert SyncOperation.objects.filter(pk=op.pk).exists()  # history kept


def test_agent_cannot_resolve_conflicts(on):
    c1, b, u1 = _shop()
    c2, u2 = _second_device(b)
    p = _product(b, qty="0")
    _sync(c2, b, u2, [_sale_op("LAGENTCONF01", p)], device="d2")
    op = SyncOperation.objects.get(business=b, client_op_id="LAGENTCONF01")
    assert c2.post(reverse("offline:resolve", args=[op.pk]), {"action": "dismiss", "note": "x"}).status_code == 404


# ------------------------------------------------------------------ payments
def test_offline_mobile_money_is_not_accepted_as_confirmed(on):
    c, b, u = _shop()
    p = _product(b)
    ack = _sync(c, b, u, [_sale_op("LAIRTELOFF01", p, method="airtel_money", offline=True)]).json()["acks"][0]
    assert ack["status"] == "rejected" and ack["code"] == "payment_needs_internet"
    assert not RetailSale.objects.filter(business=b, receipt_ref="LAIRTELOFF01").exists()
    # The same payment recorded while online goes through the normal flow.
    ok = _sync(c, b, u, [_sale_op("LAIRTELONL01", p, method="airtel_money", offline=False)]).json()["acks"][0]
    assert ok["status"] == "applied"


def test_offline_credit_sale_needs_customer_and_keeps_balance(on):
    c, b, u = _shop()
    p = _product(b, price="2600")
    bad = _sale_op("LCREDITBAD01", p, method="credit", payments={"cash": "1000", "credit": "rest"})
    assert _sync(c, b, u, [bad]).json()["acks"][0]["code"] == "credit_needs_name"
    good = _sale_op("LCREDITOK001", p, method="credit", payments={"cash": "1000", "credit": "rest"},
                    customer_name="Chikondi")
    assert _sync(c, b, u, [good]).json()["acks"][0]["status"] == "applied"
    s = RetailSale.objects.get(business=b, receipt_ref="LCREDITOK001")
    assert s.balance_due == Decimal("1600.00") and s.amount_paid == Decimal("1000.00")


# ------------------------------------------------------------------ security
def test_records_from_another_business_or_user_stay_on_the_device(on):
    c, b, u = _shop()
    p = _product(b)
    r = _sync(c, b, u, [_sale_op("LWRONGBIZ001", p)], business_id=b.pk + 999).json()
    assert r["code"] == "wrong_business"
    r = _sync(c, b, u, [_sale_op("LWRONGUSR001", p)], user_id=u.pk + 999).json()
    assert r["code"] == "wrong_user"
    assert not SyncOperation.objects.filter(client_op_id__in=["LWRONGBIZ001", "LWRONGUSR001"]).exists()


def test_manipulated_payload_cannot_touch_another_business(on):
    c, b, u = _shop()
    c2, b2, u2 = _shop()
    theirs = _product(b2, name="Their stock")
    ack = _sync(c, b, u, [_sale_op("LCROSSTEN001", theirs)]).json()["acks"][0]
    assert ack["status"] == "conflict" and ack["code"] == "product_missing"
    theirs.refresh_from_db(); assert theirs.stock_quantity == Decimal("5")
    assert not RetailSale.objects.filter(business=b2).exists()
    op = SyncOperation.objects.get(business=b, client_op_id="LCROSSTEN001")
    assert c2.post(reverse("offline:resolve", args=[op.pk]), {"action": "retry"}).status_code == 404


def test_same_id_in_two_businesses_does_not_collide(on):
    c1, b1, u1 = _shop()
    c2, b2, u2 = _shop()
    p1, p2 = _product(b1), _product(b2)
    assert _sync(c1, b1, u1, [_sale_op("LSAMEIDXX001", p1)]).json()["acks"][0]["status"] == "applied"
    assert _sync(c2, b2, u2, [_sale_op("LSAMEIDXX001", p2)]).json()["acks"][0]["status"] == "applied"


def test_unauthenticated_and_disabled(settings):
    from django.test import Client

    r = Client().post(reverse(SYNC), data="{}", content_type="application/json")
    assert r.status_code in (302, 401, 403)
    settings.EMAJINET_OFFLINE = False
    c, b, u = _shop()
    assert _sync(c, b, u, []).status_code == 409
    assert c.get(reverse("offline:bootstrap")).status_code == 404


def test_pilot_business_only(settings):
    settings.EMAJINET_OFFLINE = False
    c, b, u = _shop()
    settings.EMAJINET_OFFLINE_BUSINESS_IDS = frozenset({b.pk})
    assert _sync(c, b, u, []).status_code == 200


def test_unknown_type_and_bad_ids_are_rejected(on):
    c, b, u = _shop()
    acks = _sync(c, b, u, [{"id": "LUNKNOWNTYP1", "type": "drop.tables", "payload": {}},
                           {"id": "x", "type": "retail.sale", "payload": {}}]).json()["acks"]
    assert acks[0]["status"] == "rejected" and acks[0]["code"] == "unknown_type"
    assert acks[1]["status"] == "rejected"


# ------------------------------------------------------------------ dependencies, expenses, devices
def test_dependent_operation_waits_for_its_parent(on):
    c, b, u = _shop()
    p = _product(b, qty="0")
    parent = _sale_op("LPARENTOP001", p)  # conflicts: no stock
    child = {"id": "LCHILDOP0001", "type": "retail.expense", "after": "LPARENTOP001",
             "payload": {"description": "Delivery for sale", "amount": "500"}}
    acks = _sync(c, b, u, [parent, child]).json()["acks"]
    assert acks[0]["status"] == "conflict" and acks[1]["status"] == "waiting"
    assert not RetailExpense.objects.filter(business=b).exists()


def test_offline_expense_once(on):
    c, b, u = _shop()
    op = {"id": "LEXPENSE0001", "type": "retail.expense", "offline": True,
          "payload": {"description": "Transport", "amount": "1,500", "category": "transport", "expense_date": "2026-12-17"}}
    _sync(c, b, u, [op]); _sync(c, b, u, [op])
    e = RetailExpense.objects.get(business=b)
    assert e.amount == Decimal("1500.00") and str(e.expense_date) == "2026-12-17"
    bad = dict(op, id="LEXPENSE0002", payload={"description": "x", "amount": "-5"})
    assert _sync(c, b, u, [bad]).json()["acks"][0]["status"] == "rejected"


def test_device_reports_last_known_status(on):
    c, b, u = _shop()
    _sync(c, b, u, [], device="phone-A", pending=7, failed=2)
    d = OfflineDevice.objects.get(business=b, device_id="phone-A")
    assert d.reported_pending == 7 and d.reported_failed == 2 and d.app_version == "2.1.0"


def test_bootstrap_contains_only_this_business(on):
    c, b, u = _shop()
    c2, b2, u2 = _shop()
    _product(b, name="Mine"); _product(b2, name="Theirs")
    data = c.get(reverse("offline:bootstrap")).json()
    names = [p["name"] for p in data["products"]]
    assert "Mine" in names and "Theirs" not in names
    assert {m for m, _ in data["offline_payment_methods"]} == {"cash", "credit"}
    assert "password" not in json.dumps(data).lower()


def test_status_page_and_service_worker(on):
    c, b, u = _shop()
    assert c.get(reverse("offline:status")).status_code == 200
    sw = c.get(reverse("offline:sw"))
    assert sw.status_code == 200 and b"em-offline-pages" in sw.content and "no-store" in sw["Cache-Control"]
    from django.test import Client

    assert Client().get(reverse("offline:fallback")).status_code == 200


def test_base_template_only_registers_offline_when_enabled(settings):
    settings.EMAJINET_OFFLINE = False
    c, b, u = _shop()
    page = c.get(reverse("mixed_retail:sell")).content.decode()
    assert "window.EM_OFFLINE={enabled:false}" in page and "em-offline.js" not in page
    settings.EMAJINET_OFFLINE = True
    _product(b)
    page = c.get(reverse("mixed_retail:sell")).content.decode()
    assert "em-offline.js" in page and '"business_id": %d' % b.pk in page
    assert 'data-em-offline="retail.sale"' in page


def test_device_report_counts_records_answered_in_the_same_sync(on):
    c, b, u = _shop()
    p = _product(b)
    _sync(c, b, u, [_sale_op("LREPORTED001", p)], device="phone-B", pending=1)
    assert OfflineDevice.objects.get(business=b, device_id="phone-B").reported_pending == 0


def test_hq_sees_devices_and_conflicts_merchants_do_not(on):
    c, b, u = _shop()
    p = _product(b, qty="0")
    _sync(c, b, u, [_sale_op("LHQVISIBLE01", p)], device="phone-HQ", pending=3)
    assert c.get("/hq/offline-sync/").status_code in (302, 403, 404)
    from django.contrib.auth import get_user_model
    from django.test import Client

    staff = get_user_model().objects.create_user(username="hqstaff", password="x", is_staff=True)
    hq = Client(); hq.force_login(staff)
    page = hq.get("/hq/offline-sync/")
    assert page.status_code == 200
    html = page.content.decode()
    assert b.name in html and "Conflicts waiting for managers" in html
