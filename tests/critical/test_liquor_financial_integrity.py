"""
Liquor vertical: financial-integrity regression tests.

Covers the defects fixed on branch improve/production-hardening:

* Stock is tracked in base units (beer/cider = bottles, spirits = shots,
  glass wine = glasses) and every write path converts consistently.
* Pack stock-in uses the product's configured pack size, not a constant.
* Spirits stock-in records cost per shot AND per bottle (previously the
  per-shot cost was written into cost_per_bottle).
* Voiding a sale restores stock in base units, is idempotent, cancels the
  linked credit, writes a reversing wallet entry and removes the sale from
  revenue / COGS / profit.
* A double-submitted sell form (same client_txn_id) creates one sale.
* A price typed at the till does not overwrite catalogue prices.
* Stock cannot go negative and businesses cannot see or reverse each
  other's sales.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_verticals import LiquorCredit, LiquorCreditStatus, LiquorSale, LiquorWalletEntry
from inventory.services.liquor_sale import (
    OutOfStockError,
    SaleAlreadyVoidedError,
    create_liquor_sale,
    create_liquor_sale_by_barcode,
    void_liquor_sale,
)
from inventory.services_liquor_stockin import (
    BeerStockInAdapter,
    SpiritsStockInAdapter,
    save_stock_in_transaction,
)
from tests.critical.conftest import bootstrap_business_with_user, create_membership, create_user, setup_authenticated_client

pytestmark = pytest.mark.critical


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _beer(business, **kw):
    defaults = dict(
        business=business,
        kind=BusinessKind.LIQUOR,
        name="Carlsberg Green 375ml",
        category="beer",
        quantity_in_stock=0,
        bottles_per_crate=20,
        pack_label="Crate",
        price_per_bottle=Decimal("1500.00"),
        cost_per_bottle=Decimal("0.00"),
        is_active=True,
        track_inventory=True,
    )
    defaults.update(kw)
    return MerchProduct.objects.create(**defaults)


def _spirit(business, **kw):
    defaults = dict(
        business=business,
        kind=BusinessKind.LIQUOR,
        name="Malawi Gin 750ml",
        category="spirits",
        quantity_in_stock=0,
        has_shots=True,
        shots_per_bottle=24,
        price_per_shot=Decimal("700.00"),
        price_per_bottle=Decimal("15000.00"),
        is_active=True,
        track_inventory=True,
    )
    defaults.update(kw)
    return MerchProduct.objects.create(**defaults)


def _revenue(business):
    agg = LiquorSale.objects.filter(business=business).aggregate(r=Sum("total_price"), c=Sum("total_cost"))
    return agg["r"] or Decimal("0"), agg["c"] or Decimal("0")


@pytest.fixture
def liquor_setup(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    return user, business, location


# ----------------------------------------------------------------------------
# Pack -> unit conversion and costing (the 20-bottle example from the spec)
# ----------------------------------------------------------------------------
def test_one_pack_of_20_then_sell_3_leaves_17_with_correct_cost_and_profit(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business)

    data = BeerStockInAdapter.adapt(
        {"number_of_crates": 1, "cost_per_crate": "20000", "loose_bottles": 0, "_bottles_per_crate": 20}
    )
    save_stock_in_transaction(beer, data, user, business=business)
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 20
    assert beer.cost_per_bottle == Decimal("1000.00")

    create_liquor_sale(
        business=business, product_id=beer.id, user=user, quantity=3, unit="bottle", unit_price=Decimal("1500.00")
    )
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 17

    revenue, cogs = _revenue(business)
    assert revenue == Decimal("4500.00")
    assert cogs == Decimal("3000.00")
    assert revenue - cogs == Decimal("1500.00")


def test_pack_size_comes_from_product_not_a_constant(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, name="Castel 24-pack", bottles_per_crate=24)
    data = BeerStockInAdapter.adapt(
        {"number_of_crates": 2, "cost_per_crate": "24000", "loose_bottles": 0, "_bottles_per_crate": 24}
    )
    save_stock_in_transaction(beer, data, user, business=business)
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 48
    assert beer.cost_per_bottle == Decimal("1000.00")


def test_beer_cannot_be_sold_by_the_crate(liquor_setup):
    # Business rule: beer is received in crates but sold only by the bottle.
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=45, cost_per_bottle=Decimal("1000.00"))
    with pytest.raises(ValidationError):
        create_liquor_sale(
            business=business, product_id=beer.id, user=user, quantity=2, unit="crate", unit_price=Decimal("28000.00")
        )
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 45


# ----------------------------------------------------------------------------
# Spirits costing (cost per shot and per bottle)
# ----------------------------------------------------------------------------
def test_spirits_stock_in_records_cost_per_shot_and_per_bottle(liquor_setup):
    user, business, _ = liquor_setup
    gin = _spirit(business)
    data = SpiritsStockInAdapter.adapt(
        {
            "number_of_bottles": 2,
            "shots_per_bottle": 24,
            "cost_per_bottle": "9600",
            "price_per_shot": "700",
            "reserved_barman_shots": 0,
        }
    )
    save_stock_in_transaction(gin, data, user, business=business)
    gin.refresh_from_db()

    assert gin.quantity_in_stock == 48  # shots
    assert gin.cost_per_shot == Decimal("400.00")
    assert gin.cost_per_bottle == Decimal("9600.00")

    create_liquor_sale(
        business=business, product_id=gin.id, user=user, quantity=3, unit="shot", unit_price=Decimal("700.00")
    )
    sale = LiquorSale.objects.get(business=business)
    assert sale.total_cost == Decimal("1200.00")
    assert sale.profit == Decimal("900.00")


def test_selling_a_spirits_bottle_deducts_all_its_shots(liquor_setup):
    user, business, _ = liquor_setup
    gin = _spirit(business, quantity_in_stock=48, cost_per_shot=Decimal("400"), cost_per_bottle=Decimal("9600"))
    create_liquor_sale(
        business=business, product_id=gin.id, user=user, quantity=1, unit="bottle", unit_price=Decimal("15000.00")
    )
    gin.refresh_from_db()
    assert gin.quantity_in_stock == 24


# ----------------------------------------------------------------------------
# Void / reversal
# ----------------------------------------------------------------------------
def test_void_restores_base_units_and_removes_revenue(liquor_setup):
    user, business, _ = liquor_setup
    gin = _spirit(business, quantity_in_stock=48, cost_per_shot=Decimal("400"), cost_per_bottle=Decimal("9600"))
    result = create_liquor_sale(
        business=business, product_id=gin.id, user=user, quantity=1, unit="bottle", unit_price=Decimal("15000.00")
    )
    assert _revenue(business) == (Decimal("15000.00"), Decimal("9600.00"))

    void = void_liquor_sale(business=business, sale_id=result["sale_id"], user=user, reason="Wrong product")
    gin.refresh_from_db()
    assert void["stock_restored"] == 24
    assert gin.quantity_in_stock == 48
    assert _revenue(business) == (Decimal("0"), Decimal("0"))

    voided = LiquorSale.all_objects.get(pk=result["sale_id"])
    assert voided.is_voided and voided.voided_by == user and voided.void_reason == "Wrong product"

    # Cash book balances: one income, one reversing expense
    entries = LiquorWalletEntry.objects.filter(business=business, related_sale=voided)
    income = entries.filter(entry_type="income").aggregate(s=Sum("amount"))["s"]
    expense = entries.filter(entry_type="expense").aggregate(s=Sum("amount"))["s"]
    assert income == expense == Decimal("15000.00")


def test_void_twice_is_refused_and_stock_is_not_restored_twice(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    sale_id = create_liquor_sale(
        business=business, product_id=beer.id, user=user, quantity=4, unit="bottle", unit_price=Decimal("1500")
    )["sale_id"]
    void_liquor_sale(business=business, sale_id=sale_id, user=user, reason="Mistake")
    with pytest.raises(SaleAlreadyVoidedError):
        void_liquor_sale(business=business, sale_id=sale_id, user=user, reason="Mistake again")
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 10


def test_void_credit_sale_cancels_unpaid_credit(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    result = create_liquor_sale(
        business=business,
        product_id=beer.id,
        user=user,
        quantity=2,
        unit="bottle",
        unit_price=Decimal("1500"),
        sale_type="credit",
        customer_name="Chikondi",
    )
    sale = LiquorSale.objects.get(pk=result["sale_id"])
    assert sale.linked_credit_id == result["credit_id"]

    void_liquor_sale(business=business, sale_id=sale.id, user=user, reason="Customer returned drinks")
    credit = LiquorCredit.objects.get(pk=result["credit_id"])
    assert credit.status == LiquorCreditStatus.CANCELLED
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 10


def test_void_refused_when_credit_partly_paid(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    result = create_liquor_sale(
        business=business, product_id=beer.id, user=user, quantity=2, unit="bottle",
        unit_price=Decimal("1500"), sale_type="credit", customer_name="Thoko",
    )
    LiquorCredit.objects.filter(pk=result["credit_id"]).update(amount_paid=Decimal("1000"))
    with pytest.raises(ValidationError):
        void_liquor_sale(business=business, sale_id=result["sale_id"], user=user, reason="x")
    assert not LiquorSale.all_objects.get(pk=result["sale_id"]).is_voided


def test_void_requires_reason(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    sale_id = create_liquor_sale(
        business=business, product_id=beer.id, user=user, quantity=1, unit="bottle", unit_price=Decimal("1500")
    )["sale_id"]
    with pytest.raises(ValidationError):
        void_liquor_sale(business=business, sale_id=sale_id, user=user, reason="  ")


def test_rollback_endpoint_uses_void_service(liquor_setup):
    user, business, location = liquor_setup
    gin = _spirit(business, quantity_in_stock=48, cost_per_shot=Decimal("400"), cost_per_bottle=Decimal("9600"))
    sale_id = create_liquor_sale(
        business=business, product_id=gin.id, user=user, quantity=1, unit="bottle", unit_price=Decimal("15000")
    )["sale_id"]
    client = setup_authenticated_client(user, business, location)

    resp = client.post(f"/verticals/liquor/sales/{sale_id}/rollback/", {"reason": "Customer changed mind"})
    assert resp.status_code == 200, resp.content[:300]
    assert resp.json()["ok"] is True
    gin.refresh_from_db()
    assert gin.quantity_in_stock == 48

    resp2 = client.post(f"/verticals/liquor/sales/{sale_id}/rollback/", {"reason": "again"})
    assert resp2.status_code == 400
    gin.refresh_from_db()
    assert gin.quantity_in_stock == 48


def test_agent_cannot_rollback(liquor_setup):
    manager, business, location = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    sale_id = create_liquor_sale(
        business=business, product_id=beer.id, user=manager, quantity=1, unit="bottle", unit_price=Decimal("1500")
    )["sale_id"]
    agent = create_user()
    create_membership(agent, business, role="AGENT", location=location)
    client = setup_authenticated_client(agent, business, location)
    resp = client.post(f"/verticals/liquor/sales/{sale_id}/rollback/", {"reason": "x"})
    assert resp.status_code in (302, 403)
    assert not LiquorSale.all_objects.get(pk=sale_id).is_voided


# ----------------------------------------------------------------------------
# Duplicate submission, stock floor, price integrity, tenant isolation
# ----------------------------------------------------------------------------
def test_same_client_txn_id_creates_one_sale(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    kwargs = dict(
        business=business, product_id=beer.id, user=user, quantity=2, unit="bottle",
        unit_price=Decimal("1500"), client_txn_id="form-abc123",
    )
    first = create_liquor_sale(**kwargs)
    second = create_liquor_sale(**kwargs)
    assert second["duplicate"] is True and second["sale_id"] == first["sale_id"]
    assert LiquorSale.objects.filter(business=business).count() == 1
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 8


def test_sell_view_double_submit_records_one_sale(liquor_setup):
    user, business, location = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    client = setup_authenticated_client(user, business, location)
    payload = {"product_id": beer.id, "quantity": 1, "mode": "bottle", "sale_type": "cash", "client_txn_id": "dbl-1"}
    client.post("/liquor/sell/", payload)
    client.post("/liquor/sell/", payload)
    assert LiquorSale.objects.filter(business=business).count() == 1
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 9


def test_cannot_oversell(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=2, cost_per_bottle=Decimal("1000"))
    with pytest.raises(OutOfStockError):
        create_liquor_sale(
            business=business, product_id=beer.id, user=user, quantity=3, unit="bottle", unit_price=Decimal("1500")
        )
    beer.refresh_from_db()
    assert beer.quantity_in_stock == 2
    assert LiquorSale.objects.filter(business=business).count() == 0


def test_till_price_override_does_not_change_catalogue(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(
        business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"), barcode="6001234567890",
        selling_price=Decimal("28000.00"),
    )
    create_liquor_sale_by_barcode(
        business=business, user=user, barcode="6001234567890", quantity=1, unit="bottle", unit_price=Decimal("1200")
    )
    beer.refresh_from_db()
    assert beer.price_per_bottle == Decimal("1500.00")
    assert beer.selling_price == Decimal("28000.00")
    assert LiquorSale.objects.get(business=business).unit_price == Decimal("1200.00")


def test_other_business_cannot_void_sale(liquor_setup):
    user, business, _ = liquor_setup
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    sale_id = create_liquor_sale(
        business=business, product_id=beer.id, user=user, quantity=1, unit="bottle", unit_price=Decimal("1500")
    )["sale_id"]
    other_user, other_business, _ = bootstrap_business_with_user(BusinessKind.LIQUOR)
    with pytest.raises(ValidationError):
        void_liquor_sale(business=other_business, sale_id=sale_id, user=other_user, reason="attack")
    assert not LiquorSale.all_objects.get(pk=sale_id).is_voided
    assert LiquorSale.objects.filter(business=other_business).count() == 0


def test_manager_without_role_group_can_rollback(liquor_setup):
    """Regression: managers created by sign-up have a MANAGER Membership but no
    biz:{id}:MANAGER auth group; role checks must use the Membership."""
    manager, business, location = liquor_setup
    manager.groups.clear()
    beer = _beer(business, quantity_in_stock=10, cost_per_bottle=Decimal("1000"))
    sale_id = create_liquor_sale(
        business=business, product_id=beer.id, user=manager, quantity=1, unit="bottle", unit_price=Decimal("1500")
    )["sale_id"]
    client = setup_authenticated_client(manager, business, location)
    resp = client.post(f"/verticals/liquor/sales/{sale_id}/rollback/", {"reason": "Returned"})
    assert resp.status_code == 200, resp.content[:200]
    assert LiquorSale.all_objects.get(pk=sale_id).is_voided


def test_membership_in_other_business_grants_nothing(liquor_setup):
    from core.context import _extract_roles_for

    manager, business, _ = liquor_setup
    _, other_business, _ = bootstrap_business_with_user(BusinessKind.LIQUOR)
    assert _extract_roles_for(manager, business).is_manager
    assert not _extract_roles_for(manager, other_business).is_manager
