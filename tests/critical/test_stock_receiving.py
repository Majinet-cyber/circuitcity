"""Shared stock receiving + clothing variants and barcodes (owner briefs 2026-12-18)."""
import threading
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_receiving import StockReceipt
from inventory.models_verticals import ClothingVariant
from inventory.services import clothing_sales
from inventory.services.stock_receiving import receive_batch
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _shop(kind=BusinessKind.CLOTHING):
    user, business, location = bootstrap_business_with_user(kind, role="MANAGER")
    return user, business, location


BOOTS = {"category": "boot", "style": "Leather Boots", "selling_price": "45000", "cost_price": "30000",
         "rows": [{"color": "Brown", "size": "42", "qty": "10"},
                  {"color": "Red", "size": "42", "qty": "5"},
                  {"color": "Black", "size": "42", "qty": "5"}]}


def _variants(product):
    return {(v.color, v.size): v.quantity_in_stock for v in ClothingVariant.objects.filter(product=product)}


def test_20_boots_in_three_colours_in_one_save_with_a_receipt():
    user, b, loc = _shop()
    r = receive_batch(b, user, vertical="clothing", items=[BOOTS], supplier_name="Lilongwe Shoes",
                      invoice_ref="INV-0042", extra_costs="5,000", location_id=loc.pk)
    p = MerchProduct.objects.get(business=b)
    assert p.name == "Leather Boots" and p.has_colors and p.has_sizes
    assert _variants(p) == {("Brown", "42"): 10, ("Red", "42"): 5, ("Black", "42"): 5}
    assert r.total_units == 20 and r.lines.count() == 3 and r.received_by == user and r.location == loc
    assert r.goods_cost == Decimal("600000.00") and r.extra_costs == Decimal("5000.00")
    assert r.total_cost == Decimal("605000.00") and r.uncosted_lines == 0
    assert p.cost_price == Decimal("30000.00")  # stock purchase sets cost; it is not COGS


def test_colours_by_sizes_and_per_variant_price_override():
    user, b, _ = _shop()
    rows = [{"color": c, "size": s, "qty": "2"} for c in ("White", "Navy") for s in ("S", "M", "L")]
    rows[-1]["price"] = "16000"  # Navy L costs more
    receive_batch(b, user, items=[{"category": "shirt", "style": "Polo", "selling_price": "15000", "rows": rows}])
    p = MerchProduct.objects.get(business=b)
    assert len(_variants(p)) == 6 and sum(_variants(p).values()) == 12
    navy_l = ClothingVariant.objects.get(product=p, color="Navy", size="L")
    assert navy_l.get_selling_price() == Decimal("16000.00")
    assert ClothingVariant.objects.get(product=p, color="White", size="S").get_selling_price() == Decimal("15000.00")


def test_blank_cost_stays_unknown_on_the_receipt():
    user, b, _ = _shop()
    r = receive_batch(b, user, items=[{**BOOTS, "cost_price": ""}])
    assert r.uncosted_lines == 3 and r.goods_cost == 0
    assert all(l.unit_cost is None for l in r.lines.all())


def test_restock_adds_to_variants_and_new_colours_never_a_duplicate_product():
    user, b, _ = _shop()
    receive_batch(b, user, items=[BOOTS])
    p = MerchProduct.objects.get(business=b)
    receive_batch(b, user, items=[{"product_id": p.pk, "selling_price": "45000",
                                   "rows": [{"color": "Brown", "size": "42", "qty": "4"},
                                            {"color": "Tan", "size": "43", "qty": "3"}]}])
    # Same name typed again is the same product, not a second "Leather Boots".
    receive_batch(b, user, items=[{**BOOTS, "rows": [{"color": "red", "size": "42", "qty": "1"}]}])
    assert MerchProduct.objects.filter(business=b).count() == 1
    v = _variants(p)
    assert v[("Brown", "42")] == 14 and v[("Tan", "43")] == 3 and v[("Red", "42")] == 6


@pytest.mark.parametrize("bad, msg", [
    ({"rows": [{"color": "Brown", "size": "42", "qty": "2"}, {"color": "brown", "size": "42", "qty": "1"}]}, "twice"),
    ({"rows": [{"color": "Brown", "size": "42", "qty": "1.5"}]}, ""),
    ({"rows": [{"color": "Brown", "size": "42", "qty": "-2"}]}, ""),
    ({"selling_price": "", "rows": [{"color": "Brown", "size": "42", "qty": "2"}]}, "selling price"),
    ({"rows": [{"color": "Brown", "size": "42", "qty": "2", "cost": "-5"}]}, "cost"),
    ({"category": "not-a-thing"}, "Choose"),
    ({"rows": []}, "at least one"),
])
def test_bad_rows_save_nothing(bad, msg):
    user, b, _ = _shop()
    with pytest.raises(ValidationError) as exc:
        receive_batch(b, user, items=[{**BOOTS, **bad}])
    assert msg.lower() in " ".join(exc.value.messages).lower()
    assert not MerchProduct.objects.filter(business=b).exists() and not StockReceipt.objects.filter(business=b).exists()


def test_a_bad_second_product_rolls_back_the_first():
    user, b, _ = _shop()
    with pytest.raises(ValidationError):
        receive_batch(b, user, items=[BOOTS, {**BOOTS, "style": "Sandals", "category": "sandal", "selling_price": "x"}])
    assert not MerchProduct.objects.filter(business=b).exists()


def test_receipt_fields_validated():
    user, b, _ = _shop()
    _, other, other_loc = _shop()
    for kwargs in ({"received_on": "2999-01-01"}, {"extra_costs": "-1"}, {"location_id": other_loc.pk}):
        with pytest.raises(ValidationError):
            receive_batch(b, user, items=[BOOTS], **kwargs)
    with pytest.raises(ValidationError):
        receive_batch(b, user, vertical="general_store", items=[BOOTS])  # not this business's stock-in
    assert not StockReceipt.objects.exists()


def test_double_tap_saves_once():
    user, b, _ = _shop()
    receive_batch(b, user, items=[BOOTS], client_key="abc123")
    with pytest.raises(ValidationError, match="already saved"):
        receive_batch(b, user, items=[BOOTS], client_key="abc123")
    assert sum(_variants(MerchProduct.objects.get(business=b)).values()) == 20


def test_restock_of_another_businesss_product_is_refused():
    user, b, _ = _shop()
    ouser, other, _ = _shop()
    receive_batch(other, ouser, items=[BOOTS])
    theirs = MerchProduct.objects.get(business=other)
    with pytest.raises(ValidationError, match="not found"):
        receive_batch(b, user, items=[{"product_id": theirs.pk, "selling_price": "1",
                                       "rows": [{"color": "Brown", "size": "42", "qty": "50"}]}])
    assert _variants(theirs)[("Brown", "42")] == 10


# ---------------------------------------------------------------- barcodes and selling


def test_barcode_keeps_leading_zeros_and_selects_the_exact_variant_then_sells_and_returns_it():
    user, b, _ = _shop()
    rows = [{"color": "Brown", "size": "42", "qty": "10", "barcode": "0012345678905"},
            {"color": "Red", "size": "42", "qty": "5", "barcode": "CODE39-RED42"}]
    receive_batch(b, user, items=[{**BOOTS, "rows": rows}])
    brown = ClothingVariant.objects.get(color="Brown", product__business=b)
    assert brown.barcode == "0012345678905"
    hit = clothing_sales.resolve_code(b, "0012345678905")
    assert hit["kind"] == "variant" and hit["variant_id"] == brown.pk
    assert clothing_sales.resolve_code(b, "CODE39-RED42")["kind"] == "variant"
    with pytest.raises(ValidationError):
        clothing_sales.resolve_code(b, "12345678905")  # zeros are part of the code

    sale = clothing_sales.sell(business=b, user=user, lines=[{"variant_id": brown.pk, "quantity": 2}])
    brown.refresh_from_db()
    red = ClothingVariant.objects.get(color="Red", product__business=b)
    assert brown.quantity_in_stock == 8 and red.quantity_in_stock == 5  # only the exact variant
    clothing_sales.return_items(business=b, receipt_ref=sale["receipt_ref"], user=user, reason="wrong size")
    brown.refresh_from_db()
    assert brown.quantity_in_stock == 10


def test_a_barcode_shared_by_colours_asks_which_one():
    user, b, _ = _shop()
    rows = [{"color": c, "size": "42", "qty": "2", "barcode": "5901234123457"} for c in ("Brown", "Black")]
    receive_batch(b, user, items=[{**BOOTS, "rows": rows}])
    hit = clothing_sales.resolve_code(b, "5901234123457")
    assert hit["kind"] == "choose_variant" and len(hit["variants"]) == 2


def test_another_shops_barcode_is_not_found():
    user, b, _ = _shop()
    ouser, other, _ = _shop()
    receive_batch(other, ouser, items=[{**BOOTS, "rows": [{"color": "Brown", "size": "42", "qty": "1",
                                                            "barcode": "96385074"}]}])
    with pytest.raises(ValidationError):
        clothing_sales.resolve_code(b, "96385074")


def test_stock_lookup_finds_the_product_by_variant_barcode_and_by_name():
    user, b, loc = _shop()
    receive_batch(b, user, items=[{**BOOTS, "rows": [{"color": "Brown", "size": "42", "qty": "3",
                                                       "barcode": "0400000000017"}]}])
    c = setup_authenticated_client(user, b, loc)
    url = reverse("verticals:clothing_stock_lookup_api")
    d = c.get(url, {"code": "0400000000017"}).json()
    assert d["found"] and d["product"]["name"] == "Leather Boots" and d["product"]["in_stock"] == 3
    assert d["product"]["variants"][0]["barcode"] == "0400000000017" and d["product"]["matched_variant_id"]
    assert c.get(url, {"code": "0000000000000"}).json() == {"ok": True, "found": False, "code": "0000000000000"}
    assert c.get(url, {"q": "leather"}).json()["results"][0]["name"] == "Leather Boots"


@pytest.mark.django_db(transaction=True)
def test_two_tills_restocking_at_once_both_count():
    if connection.vendor != "postgresql":
        pytest.skip("row locks need Postgres")
    user, b, _ = _shop()
    receive_batch(b, user, items=[BOOTS])
    pid = MerchProduct.objects.get(business=b).pk
    errors = []

    def restock():
        try:
            receive_batch(b, user, items=[{"product_id": pid, "selling_price": "45000",
                                           "rows": [{"color": "Brown", "size": "42", "qty": "3"}]}])
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=restock) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert ClothingVariant.objects.get(product_id=pid, color="Brown").quantity_in_stock == 22


# ---------------------------------------------------------------- general store adapter


def test_general_store_receives_several_products_in_one_receipt_with_their_units():
    from inventory.models_mixed_retail import RetailProduct

    user, b, _ = _shop(BusinessKind.MIXED_RETAIL)
    sugar = RetailProduct.objects.create(business=b, name="Sugar", unit="kg", selling_price=Decimal("2500"))
    soap = RetailProduct.objects.create(business=b, name="Soap", unit="pcs", selling_price=Decimal("800"))
    r = receive_batch(b, user, items=[{"product_id": sugar.pk, "quantity": "12.5", "unit_cost": "2000"},
                                      {"product_id": soap.pk, "quantity": "24", "selling_price": "900"}],
                      supplier_name="Wholesale Ltd")
    sugar.refresh_from_db(); soap.refresh_from_db()
    assert sugar.stock_quantity == Decimal("12.5") and soap.stock_quantity == 24 and soap.selling_price == 900
    assert r.vertical == "general_store" and r.lines.count() == 2 and r.uncosted_lines == 1
    assert [l.unit for l in r.lines.all()] == ["kg", "pcs"]
    with pytest.raises(ValidationError):
        receive_batch(b, user, items=[{"product_id": soap.pk, "quantity": "1.5"}])  # pcs are whole


# ---------------------------------------------------------------- the steps page


def test_steps_page_saves_colours_and_sizes_with_a_receipt_and_offers_next_actions(settings):
    import json

    settings.EMAJINET_CLOTHING_STOCK_STEPS = True
    user, b, loc = _shop()
    c = setup_authenticated_client(user, b, loc)
    url = reverse("verticals:clothing_quick_add_step1")
    page = c.get(url).content.decode()
    assert "js/em-scan.js" in page and "js/clothing-stock-steps.js" in page and 'data-scan="1"' in page
    rows = [{"color": "Brown", "size": "42", "qty": 10, "barcode": "0012345678905"},
            {"color": "Red", "size": "42", "qty": 5, "price": "47000"}, {"color": "Black", "size": "42", "qty": 5}]
    post = {"category": "boot", "style": "Chelsea Boots", "selling_price": "45000", "cost_price": "30000",
            "rows_json": json.dumps(rows), "batch_id": "b-1", "supplier_name": "Mzuzu Shoes", "invoice_ref": "A9"}
    r = c.post(url, post, follow=True)
    assert r.resolver_match.url_name == "clothing_quick_add_success"
    html = r.content.decode()
    assert "In stock now:</strong> 20" in html and 'data-testid="after-stock-actions"' in html
    assert "?product=" in html and "Scan next product" in html and "Start selling" in html
    rc = StockReceipt.objects.get(business=b)
    assert rc.supplier_name == "Mzuzu Shoes" and rc.invoice_ref == "A9" and rc.total_units == 20
    # The same form sent again (double tap / back + resend) adds nothing.
    r2 = c.post(url, post)
    assert r2.status_code == 200 and "already saved" in r2.content.decode()
    assert sum(_variants(MerchProduct.objects.get(business=b)).values()) == 20
    # "Add another colour or size" opens the product with its variants.
    p = MerchProduct.objects.get(business=b)
    r3 = c.get(url, {"product": p.pk})
    assert r3.context["existing"]["in_stock"] == 20 and len(r3.context["existing"]["variants"]) == 3


def test_steps_page_refused_save_keeps_what_was_counted(settings):
    import json

    settings.EMAJINET_CLOTHING_STOCK_STEPS = True
    user, b, loc = _shop()
    c = setup_authenticated_client(user, b, loc)
    rows = json.dumps([{"color": "Brown", "size": "42", "qty": 2}])
    r = c.post(reverse("verticals:clothing_quick_add_step1"),
               {"category": "boot", "style": "Chelsea Boots", "selling_price": "", "rows_json": rows, "batch_id": "x"})
    assert r.status_code == 200 and "Nothing was saved" in r.content.decode()
    assert "Brown" in r.content.decode() and not MerchProduct.objects.filter(business=b).exists()
