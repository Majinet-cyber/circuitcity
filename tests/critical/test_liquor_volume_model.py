"""
Liquor acceptance tests: category unit rules, volume-based stock, costing,
reversals, adjustments, mixed carts, location isolation and ledger
reconciliation. Worked examples are taken from the product requirements.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db.models import Sum

from inventory import liquor_rules as R
from inventory.business_kinds import BusinessKind
from inventory.models import LiquorStockBalance, LiquorStockMovement, MerchProduct
from inventory.models_verticals import LiquorCredit, LiquorCreditStatus, LiquorSale
from inventory.services import liquor_stock as S
from inventory.services.liquor_sale import (
    OutOfStockError,
    create_liquor_sale,
    create_liquor_sale_cart,
    void_liquor_sale,
)
from tests.critical.conftest import bootstrap_business_with_user, create_location, setup_authenticated_client

pytestmark = pytest.mark.critical
D = Decimal


@pytest.fixture
def ctx(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    return user, business, location


def _product(business, **kw):
    p = MerchProduct(business=business, kind=BusinessKind.LIQUOR, is_active=True, track_inventory=True, **kw)
    S.configure_product(p)
    return p


def beer(business, crate=20, price="3000"):
    return _product(business, name="Carlsberg 375ml", category="beer", bottles_per_crate=crate,
                    price_per_bottle=D(price))


def spirit(business, category="spirits", vol=750, shot=30, shot_price="3500", bottle_price="75000"):
    return _product(business, name="Smirnoff 750ml", category=category, container_volume_ml=vol,
                    serving_size_ml=shot, price_per_shot=D(shot_price), price_per_bottle=D(bottle_price))


def wine(business, packaging="bottle", vol=750, glass=150, glass_price="2500", full_price="12000"):
    return _product(business, name=f"House wine ({packaging})", category="wine", liquor_packaging=packaging,
                    container_volume_ml=vol, serving_size_ml=glass, price_per_glass=D(glass_price),
                    price_per_bottle=D(full_price))


def cider(business, bottle_price="2000", pack_price="11000"):
    return _product(business, name="Savanna Dry", category="cider", price_per_bottle=D(bottle_price),
                    price_per_pack=D(pack_price))


def receive(business, user, p, unit, qty, cost, location=None):
    return S.receive_stock(business=business, product_id=p.pk, unit=unit, quantity=qty, cost_per_unit=D(cost),
                           user=user, location=location)


def sell(business, user, p, unit, qty, location=None, **kw):
    return create_liquor_sale(business=business, product_id=p.pk, user=user, quantity=qty, unit=unit,
                              location=location, **kw)


def balance(p, location=None):
    qs = LiquorStockBalance.objects.filter(product=p)
    if location is not None:
        qs = qs.filter(location=location)
    agg = qs.aggregate(u=Sum("units"), ml=Sum("open_ml"))
    return agg["u"] or 0, agg["ml"] or 0


def pnl(business):
    a = LiquorSale.objects.filter(business=business).aggregate(r=Sum("total_price"), c=Sum("total_cost"))
    r, c = a["r"] or D("0"), a["c"] or D("0")
    return r, c, r - c


def assert_ledger_reconciles(p):
    m = LiquorStockMovement.objects.filter(product=p).aggregate(u=Sum("units_delta"), ml=Sum("ml_delta"))
    assert (m["u"] or 0, m["ml"] or 0) == balance(p)


# --------------------------------------------------------------------- rules
@pytest.mark.parametrize(
    "factory,allowed_sale,allowed_in",
    [
        (beer, {"bottle"}, {"crate", "bottle"}),  # beer may be received by the crate or as loose bottles (2026-12 brief)
        (cider, {"bottle", "six_pack"}, {"six_pack", "bottle"}),
        (spirit, {"shot", "bottle"}, {"bottle"}),
        (lambda b: spirit(b, category="whisky"), {"shot", "bottle"}, {"bottle"}),
        (wine, {"glass", "bottle"}, {"bottle"}),
        (lambda b: wine(b, packaging="cask", vol=5000, glass=200), {"glass", "cask"}, {"cask"}),
    ],
)
def test_units_are_derived_from_category(ctx, factory, allowed_sale, allowed_in):
    _, business, _ = ctx
    p = factory(business)
    assert set(R.sale_units(p)) == allowed_sale
    assert set(R.stock_in_units(p)) == allowed_in


@pytest.mark.parametrize(
    "factory,bad_unit",
    [
        (beer, "shot"), (beer, "glass"), (beer, "crate"), (beer, "six_pack"),
        (cider, "shot"), (cider, "glass"),
        (spirit, "glass"), (spirit, "six_pack"), (spirit, "crate"),
        (wine, "shot"), (wine, "cask"),
        (lambda b: wine(b, packaging="cask", vol=5000, glass=200), "bottle"),
        (lambda b: wine(b, packaging="cask", vol=5000, glass=200), "shot"),
    ],
)
def test_prohibited_sale_units_rejected_by_backend(ctx, factory, bad_unit):
    user, business, _ = ctx
    p = factory(business)
    unit_in = R.stock_in_units(p)[0]
    receive(business, user, p, unit_in, 2, "10000")
    before = balance(p)
    with pytest.raises(ValidationError):
        sell(business, user, p, bad_unit, 1, unit_price=D("1000"))
    assert balance(p) == before
    assert LiquorSale.objects.filter(business=business).count() == 0


@pytest.mark.parametrize("factory,bad_unit", [(beer, "shot"), (beer, "six_pack"), (spirit, "shot"), (spirit, "crate"),
                                              (wine, "glass"), (cider, "crate")])
def test_prohibited_stock_in_units_rejected(ctx, factory, bad_unit):
    user, business, _ = ctx
    p = factory(business)
    with pytest.raises(ValidationError):
        receive(business, user, p, bad_unit, 1, "1000")
    assert balance(p) == (0, 0)


def test_prohibited_unit_rejected_over_http(ctx):
    user, business, location = ctx
    p = beer(business)
    receive(business, user, p, "crate", 1, "40000")
    client = setup_authenticated_client(user, business, location)
    client.post("/liquor/sell/", {"product_id": p.pk, "quantity": 1, "mode": "shot", "unit_price": "500"})
    assert LiquorSale.objects.filter(business=business).count() == 0
    assert balance(p) == (20, 0)


def test_product_config_is_required(ctx):
    _, business, _ = ctx
    with pytest.raises(ValidationError):
        _product(business, name="Gin", category="spirits", price_per_shot=D("1000"))  # no volume / shot size
    with pytest.raises(ValidationError):
        S.receive_stock(business=business, product_id=_product(business, name="Beer", category="beer", price_per_bottle=D("1000")).pk, unit="crate", quantity=1, cost_per_unit=D("1000"))  # no crate size
    with pytest.raises(ValidationError):
        _product(business, name="Wine", category="wine", container_volume_ml=750, serving_size_ml=900)


# ---------------------------------------------------------------------- beer
def test_beer_worked_example(ctx):
    user, business, _ = ctx
    p = beer(business, crate=20, price="3000")
    receive(business, user, p, "crate", 10, "40000")
    p.refresh_from_db()
    assert balance(p) == (200, 0)
    assert p.quantity_in_stock == 200
    assert p.cost_per_bottle == D("2000.00")

    sell(business, user, p, "bottle", 3)
    p.refresh_from_db()
    assert p.quantity_in_stock == 197
    assert pnl(business) == (D("9000.00"), D("6000.00"), D("3000.00"))
    assert_ledger_reconciles(p)


def test_beer_crate_size_is_per_product(ctx):
    user, business, _ = ctx
    p = beer(business, crate=24)
    receive(business, user, p, "crate", 2, "48000")
    p.refresh_from_db()
    assert balance(p) == (48, 0)
    assert p.cost_per_bottle == D("2000.00")


# ------------------------------------------------------------------- spirits
@pytest.mark.parametrize("category", ["spirits", "whisky", "whiskey"])
def test_spirits_worked_example(ctx, category):
    user, business, _ = ctx
    p = spirit(business, category=category)
    assert p.category in ("spirits", "whisky")
    assert R.poured_config(p).servings_per_container == 25
    receive(business, user, p, "bottle", 10, "50000")
    p.refresh_from_db()
    assert p.cost_per_shot == D("2000.00")

    sell(business, user, p, "shot", 1)
    assert balance(p) == (9, 720)  # one bottle opened, 30 ml poured
    assert pnl(business) == (D("3500.00"), D("2000.00"), D("1500.00"))

    sell(business, user, p, "shot", 6)
    assert S.describe_stock(p)["text"] == "9 full bottles + 18 shots remaining in an opened bottle"

    sell(business, user, p, "bottle", 1)
    assert balance(p) == (8, 540)  # full-bottle sale never touches the opened bottle
    r, c, gp = pnl(business)
    assert r == D("3500") * 7 + D("75000")
    assert c == D("2000") * 7 + D("50000")
    assert_ledger_reconciles(p)


def test_leftover_liquid_is_never_sold_as_a_full_bottle(ctx):
    user, business, _ = ctx
    p = spirit(business)
    receive(business, user, p, "bottle", 1, "50000")
    sell(business, user, p, "shot", 1)  # opens the only bottle
    with pytest.raises(OutOfStockError):
        sell(business, user, p, "bottle", 1)
    assert balance(p) == (0, 720)
    # ...but the remaining 24 shots can still be poured
    sell(business, user, p, "shot", 24)
    assert balance(p) == (0, 0)
    with pytest.raises(OutOfStockError):
        sell(business, user, p, "shot", 1)


def test_residual_liquid_and_pours_spanning_bottles(ctx):
    user, business, _ = ctx
    p = spirit(business, vol=700, shot=30)  # 23 shots + 10 ml residual per bottle
    receive(business, user, p, "bottle", 2, "46000")
    sell(business, user, p, "shot", 23)
    assert balance(p) == (1, 10)
    assert S.describe_stock(p)["residual_ml"] == 10
    sell(business, user, p, "shot", 1)  # 10 ml left + new bottle opened
    assert balance(p) == (0, 680)
    with pytest.raises(OutOfStockError):
        sell(business, user, p, "bottle", 1)
    # cost is pro-rata by volume: 46000 / 700 * 30 * 24
    assert pnl(business)[1] == (D("46000") / 700 * 30 * 24).quantize(D("0.01"))


# ---------------------------------------------------------------------- wine
def test_bottled_wine_glasses_and_bottles(ctx):
    user, business, _ = ctx
    p = wine(business)  # 750 / 150 = 5 glasses
    assert R.poured_config(p).servings_per_container == 5
    receive(business, user, p, "bottle", 4, "10000")
    sell(business, user, p, "glass", 2)
    sell(business, user, p, "bottle", 1)
    assert balance(p) == (2, 450)
    assert S.describe_stock(p)["sellable"] == {"glass": 13, "bottle": 2}
    r, c, _ = pnl(business)
    assert r == D("2500") * 2 + D("12000")
    assert c == D("2000") * 2 + D("10000")


def test_cask_wine_glasses_and_full_cask(ctx):
    user, business, _ = ctx
    p = wine(business, packaging="cask", vol=5000, glass=200, glass_price="3000", full_price="60000")
    assert R.poured_config(p).servings_per_container == 25
    receive(business, user, p, "cask", 2, "45000")
    sell(business, user, p, "glass", 3)
    assert balance(p) == (1, 4400)
    sell(business, user, p, "cask", 1)
    assert balance(p) == (0, 4400)
    with pytest.raises(OutOfStockError):
        sell(business, user, p, "cask", 1)
    assert pnl(business)[1] == D("1800") * 3 + D("45000")


# --------------------------------------------------------------------- cider
def test_cider_worked_example(ctx):
    user, business, _ = ctx
    p = cider(business, bottle_price="2000", pack_price="11000")  # discounted pack
    receive(business, user, p, "six_pack", 10, "9000")
    assert balance(p) == (60, 0)
    sell(business, user, p, "six_pack", 2)
    sell(business, user, p, "bottle", 3)
    assert balance(p) == (45, 0)
    r, c, gp = pnl(business)
    assert r == D("22000") + D("6000")
    assert c == D("1500") * 15
    p.refresh_from_db()
    assert p.quantity_in_stock == 45


def test_cider_single_bottle_receipt_shares_the_same_stock(ctx):
    user, business, _ = ctx
    p = cider(business)
    receive(business, user, p, "bottle", 4, "1600")
    receive(business, user, p, "six_pack", 1, "9000")
    assert balance(p) == (10, 0)
    with pytest.raises(OutOfStockError):
        sell(business, user, p, "six_pack", 2)


# ------------------------------------------------------------------- costing
def test_weighted_average_cost_and_historical_cost_preserved(ctx):
    user, business, _ = ctx
    p = beer(business)
    receive(business, user, p, "crate", 1, "40000")  # 2000 / bottle
    sale1 = sell(business, user, p, "bottle", 10)
    receive(business, user, p, "crate", 1, "46000")  # 10 @2000 + 20 @2300 -> 2200 avg
    p.refresh_from_db()
    assert p.cost_per_bottle == D("2200.00")
    sale2 = sell(business, user, p, "bottle", 1)
    assert LiquorSale.objects.get(pk=sale1["sale_id"]).total_cost == D("20000.00")
    assert LiquorSale.objects.get(pk=sale2["sale_id"]).total_cost == D("2200.00")
    p.price_per_bottle = D("5000")
    p.save()
    assert LiquorSale.objects.get(pk=sale1["sale_id"]).total_price == D("30000.00")


def test_stock_valuation(ctx):
    user, business, _ = ctx
    p = spirit(business)
    receive(business, user, p, "bottle", 2, "50000")
    sell(business, user, p, "shot", 5)  # 150 ml poured
    assert S.stock_valuation(business)["value"] == D("100000") - D("10000")


# ----------------------------------------------------------------- reversals
def test_reversing_a_shot_restores_liquid_not_a_sealed_bottle(ctx):
    user, business, _ = ctx
    p = spirit(business)
    receive(business, user, p, "bottle", 2, "50000")
    res = sell(business, user, p, "shot", 2)
    assert balance(p) == (1, 690)
    void_liquor_sale(business=business, sale_id=res["sale_id"], user=user, reason="Poured by mistake")
    assert balance(p) == (1, 750)  # the bottle stays opened
    assert pnl(business) == (D("0"), D("0"), D("0"))
    assert_ledger_reconciles(p)


def test_reversing_full_bottle_and_pack_sales(ctx):
    user, business, _ = ctx
    s = spirit(business)
    c = cider(business)
    receive(business, user, s, "bottle", 3, "50000")
    receive(business, user, c, "six_pack", 2, "9000")
    a = sell(business, user, s, "bottle", 2)
    b = sell(business, user, c, "six_pack", 1)
    void_liquor_sale(business=business, sale_id=a["sale_id"], user=user, reason="Returned")
    void_liquor_sale(business=business, sale_id=b["sale_id"], user=user, reason="Returned")
    assert balance(s) == (3, 0)
    assert balance(c) == (12, 0)


# --------------------------------------------------------------- adjustments
def test_spillage_breakage_and_corrections(ctx):
    user, business, _ = ctx
    p = spirit(business)
    receive(business, user, p, "bottle", 3, "50000")
    S.open_container(business=business, product_id=p.pk, user=user)
    S.adjust_stock(business=business, product_id=p.pk, reason="SPILLAGE", servings=2, user=user)
    assert balance(p) == (2, 690)
    S.adjust_stock(business=business, product_id=p.pk, reason="BREAKAGE", units=-1, user=user)
    assert balance(p) == (1, 690)
    with pytest.raises(ValidationError):  # cannot add stock except as a count correction
        S.adjust_stock(business=business, product_id=p.pk, reason="BREAKAGE", units=1, user=user)
    with pytest.raises(ValidationError):  # never negative
        S.adjust_stock(business=business, product_id=p.pk, reason="BREAKAGE", units=-5, user=user)
    with pytest.raises(ValidationError):
        S.adjust_stock(business=business, product_id=p.pk, reason="SPILLAGE", ml=1000, user=user)
    S.adjust_stock(business=business, product_id=p.pk, reason="CORRECTION", units=1, user=user)
    assert balance(p) == (2, 690)
    assert_ledger_reconciles(p)


def test_beer_spillage_must_be_recorded_in_bottles(ctx):
    user, business, _ = ctx
    p = beer(business)
    receive(business, user, p, "crate", 1, "40000")
    with pytest.raises(ValidationError):
        S.adjust_stock(business=business, product_id=p.pk, reason="SPILLAGE", servings=1, user=user)
    S.adjust_stock(business=business, product_id=p.pk, reason="BREAKAGE", units=-2, user=user)
    assert balance(p) == (18, 0)


# -------------------------------------------------------------- mixed carts
def test_mixed_cart_records_all_lines(ctx):
    user, business, _ = ctx
    b, w, c = beer(business), spirit(business, category="whisky"), cider(business)
    receive(business, user, b, "crate", 1, "40000")
    receive(business, user, w, "bottle", 1, "50000")
    receive(business, user, c, "six_pack", 1, "9000")
    res = create_liquor_sale_cart(business=business, user=user, client_txn_id="cart-1", lines=[
        {"product_id": b.pk, "unit": "bottle", "quantity": 2},
        {"product_id": w.pk, "unit": "shot", "quantity": 3},
        {"product_id": c.pk, "unit": "six_pack", "quantity": 1},
    ])
    assert res["total"] == D("6000") + D("10500") + D("11000")
    assert (balance(b), balance(w), balance(c)) == ((18, 0), (0, 660), (0, 0))
    again = create_liquor_sale_cart(business=business, user=user, client_txn_id="cart-1", lines=[
        {"product_id": b.pk, "unit": "bottle", "quantity": 2},
        {"product_id": w.pk, "unit": "shot", "quantity": 3},
        {"product_id": c.pk, "unit": "six_pack", "quantity": 1},
    ])
    assert again["duplicate"] is True
    assert LiquorSale.objects.filter(business=business).count() == 3


def test_mixed_cart_is_all_or_nothing(ctx):
    user, business, _ = ctx
    b, w = beer(business), spirit(business)
    receive(business, user, b, "crate", 1, "40000")
    receive(business, user, w, "bottle", 1, "50000")
    with pytest.raises(OutOfStockError):
        create_liquor_sale_cart(business=business, user=user, lines=[
            {"product_id": b.pk, "unit": "bottle", "quantity": 2},
            {"product_id": w.pk, "unit": "bottle", "quantity": 2},  # only one bottle
        ])
    assert LiquorSale.objects.filter(business=business).count() == 0
    assert balance(b) == (20, 0)


def test_credit_cart_one_credit_and_partial_void(ctx):
    user, business, _ = ctx
    b = beer(business)
    receive(business, user, b, "crate", 1, "40000")
    res = create_liquor_sale_cart(business=business, user=user, sale_type="credit", customer_name="Mphatso",
                                  lines=[{"product_id": b.pk, "unit": "bottle", "quantity": 2},
                                         {"product_id": b.pk, "unit": "bottle", "quantity": 1}])
    credit = LiquorCredit.objects.get(pk=res["credit_id"])
    assert credit.amount == D("9000.00")
    void_liquor_sale(business=business, sale_id=res["sale_ids"][1], user=user, reason="Returned one")
    credit.refresh_from_db()
    assert credit.amount == D("6000.00") and credit.status == LiquorCreditStatus.OPEN
    void_liquor_sale(business=business, sale_id=res["sale_ids"][0], user=user, reason="Returned all")
    credit.refresh_from_db()
    assert credit.status == LiquorCreditStatus.CANCELLED
    assert balance(b) == (20, 0)


def test_pos_endpoint_processes_cart(ctx):
    import json

    user, business, location = ctx
    b, w = beer(business), spirit(business)
    receive(business, user, b, "crate", 1, "40000", location=location)
    receive(business, user, w, "bottle", 1, "50000", location=location)
    client = setup_authenticated_client(user, business, location)
    payload = {"lines": json.dumps([{"product_id": b.pk, "unit": "bottle", "quantity": 1},
                                    {"product_id": w.pk, "unit": "shot", "quantity": 2}]),
               "payment_method": "mobile_money", "client_txn_id": "pos-1"}
    r = client.post("/liquor/pos/", payload, HTTP_ACCEPT="application/json")
    assert r.status_code == 200, r.content[:300]
    assert r.json()["ok"]
    client.post("/liquor/pos/", payload, HTTP_ACCEPT="application/json")
    sales = LiquorSale.objects.filter(business=business)
    assert sales.count() == 2
    assert all(s.payment_method == "mobile_money" and s.mobile_money_amount == s.total_price for s in sales)


# -------------------------------------------------------- locations / legacy
def test_stock_is_location_specific(ctx):
    user, business, loc_a = ctx
    loc_b = create_location(business)
    p = beer(business)
    receive(business, user, p, "crate", 1, "40000", location=loc_a)
    with pytest.raises(OutOfStockError):
        sell(business, user, p, "bottle", 1, location=loc_b)
    sell(business, user, p, "bottle", 1, location=loc_a)
    assert balance(p, loc_a) == (19, 0)
    assert balance(p, loc_b) == (0, 0)


def test_other_business_location_rejected(ctx):
    user, business, _ = ctx
    _, other, other_loc = bootstrap_business_with_user(BusinessKind.LIQUOR)
    p = beer(business)
    with pytest.raises(ValidationError):
        receive(business, user, p, "crate", 1, "40000", location=other_loc)


def test_legacy_stock_is_adopted_without_changing_sellable_units(ctx):
    user, business, _ = ctx
    legacy = MerchProduct.objects.create(
        business=business, kind=BusinessKind.LIQUOR, name="Old gin", category="whiskey", has_shots=True,
        shots_per_bottle=24, quantity_in_stock=50, price_per_shot=D("1000"), cost_per_bottle=D("24000"),
        is_active=True, track_inventory=True,
    )
    sell(business, user, legacy, "shot", 1)
    legacy.refresh_from_db()
    assert legacy.category == "whisky"
    assert legacy.quantity_in_stock == 49
    assert LiquorStockMovement.objects.filter(product=legacy, movement_type="opening_balance").exists()


def test_stock_overview_with_active_location_counts_ledger(db):
    """/liquor/stock/ crashed when a location was active (filtered products by a
    non-existent location field) and always showed 0 (read a missing attribute)."""
    from decimal import Decimal

    from inventory.business_kinds import BusinessKind
    from inventory.liquor_utils import get_stock_overview_data
    from inventory.models import MerchProduct
    from inventory.services import liquor_stock as S
    from tests.critical.conftest import bootstrap_business_with_user

    user, business, location = bootstrap_business_with_user(BusinessKind.LIQUOR, role="MANAGER")
    beer = MerchProduct(business=business, kind=BusinessKind.LIQUOR, name="Kuche Kuche", category="beer",
                        bottles_per_crate=12, price_per_bottle=Decimal("1500"), is_active=True, track_inventory=True)
    S.configure_product(beer)
    S.receive_stock(business=business, product_id=beer.pk, unit="crate", quantity=2, cost_per_unit=Decimal("12000"),
                    user=user, location=location)
    data = get_stock_overview_data(business, location)
    rows = {r["category"]: r["current"] for r in data["categories"]}
    assert rows["beer"] == 24


def test_beer_received_as_loose_bottles(ctx):
    user, business, _ = ctx
    p = beer(business, crate=20)
    receive(business, user, p, "bottle", 7, "2500")
    assert sum(balance(p)) >= 0 and S.sellable_units_total(p) == 7
