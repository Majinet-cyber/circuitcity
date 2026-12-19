"""Shared stock receiving: each vertical's own quantities through one receipt (owner brief 2026-12-18)."""
from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_receiving import StockReceipt
from inventory.services.stock_receiving import ADAPTERS, adapter_for, receive_batch
from tests.critical.conftest import bootstrap_business_with_user

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _shop(kind):
    user, business, location = bootstrap_business_with_user(kind, role="MANAGER")
    return user, business, location


def test_every_inventory_vertical_with_a_stock_service_has_an_adapter():
    kinds = {k for spec in ADAPTERS.values() for k in spec["kinds"]}
    assert {"clothing", "mixed_retail", "liquor", "pharmacy", "grocery", "butchery", "energy", "welding"} <= kinds
    # Phones keep their own IMEI scan-in (strict 15-digit IMEI); no bulk path bypasses it.
    assert "phones" not in kinds


def test_liquor_crates_become_bottles_on_one_receipt():
    user, b, loc = _shop(BusinessKind.LIQUOR)
    beer = MerchProduct.objects.create(business=b, kind=BusinessKind.LIQUOR, name="Carlsberg Green 375ml",
                                       category="beer", quantity_in_stock=0, bottles_per_crate=20, pack_label="Crate",
                                       price_per_bottle=D("1500"), cost_per_bottle=D("0"), is_active=True,
                                       track_inventory=True)
    r = receive_batch(b, user, items=[{"product_id": beer.pk, "unit": "crate", "quantity": "3", "unit_cost": "24000"}],
                      supplier_name="Southern Bottlers", invoice_ref="SB-77", location_id=loc.pk)
    beer.refresh_from_db()
    assert r.vertical == "liquor" and beer.cost_per_bottle == D("1200.00")
    line = r.lines.get()
    assert line.unit == "crate" and line.quantity == 3 and line.unit_cost == D("24000.00")
    assert r.goods_cost == D("72000.00")
    with pytest.raises(ValidationError, match="purchase cost"):
        receive_batch(b, user, items=[{"product_id": beer.pk, "unit": "crate", "quantity": "1", "unit_cost": ""}])
    with pytest.raises(ValidationError):
        receive_batch(b, user, items=[{"product_id": beer.pk, "unit": "crate", "quantity": "1.5", "unit_cost": "1"}])


def test_pharmacy_batch_and_expiry_and_expired_stock_refused():
    user, b, _ = _shop(BusinessKind.PHARMACY)
    soon = timezone.localdate() + timedelta(days=200)
    r = receive_batch(b, user, items=[{"product_name": "Paracetamol 500mg", "category": "tablets_capsules",
                                       "quantity": "100", "unit": "tablet", "cost_price": "20", "selling_price": "50",
                                       "batch_number": "PX1", "expiry_date": soon.isoformat()}])
    p = MerchProduct.objects.get(business=b, name="Paracetamol 500mg")
    assert p.quantity_in_stock == 100 and "PX1" in r.lines.get().variant_label
    with pytest.raises(ValidationError, match="past"):
        receive_batch(b, user, items=[{"product_id": p.pk, "quantity": "5", "unit": "tablet", "cost_price": "20",
                                       "selling_price": "50", "expiry_date": "2020-01-01"}])
    p.refresh_from_db()
    assert p.quantity_in_stock == 100 and StockReceipt.objects.filter(business=b).count() == 1


def test_butchery_grams_and_whole_pieces():
    from inventory.models_butchery import ButcheryProduct

    user, b, _ = _shop(BusinessKind.BUTCHERY)
    mince = ButcheryProduct.objects.create(business=b, name="Mince", unit="kg", cost_price=D("6000"),
                                           selling_price=D("9000"), stock_quantity=D("2.000"))
    sausage = ButcheryProduct.objects.create(business=b, name="Sausage", unit="pcs", cost_price=D("300"),
                                             selling_price=D("500"), stock_quantity=D("0"))
    r = receive_batch(b, user, items=[{"product_id": mince.pk, "quantity": "2500", "unit": "g", "unit_cost": "7000"},
                                      {"product_id": sausage.pk, "quantity": "40", "unit": "pcs"}])
    mince.refresh_from_db(); sausage.refresh_from_db()
    assert mince.stock_quantity == D("4.500") and sausage.stock_quantity == 40
    assert mince.cost_price == D("6555.56")  # (2 x 6000 + 2.5 x 7000) / 4.5
    assert sausage.cost_price == D("300")  # blank cost leaves the known cost alone
    assert r.uncosted_lines == 1
    with pytest.raises(ValidationError, match="whole pieces"):
        receive_batch(b, user, items=[{"product_id": sausage.pk, "quantity": "1.5", "unit": "pcs"}])


def test_energy_new_kit_and_restock_reaverage_and_blank_cost_is_not_zero():
    from inventory.models_energy import EnergyProduct

    user, b, _ = _shop(BusinessKind.ENERGY)
    receive_batch(b, user, items=[{"new_product_name": "200W Solar Kit", "category": "other", "quantity": "4",
                                   "unit_cost": "300000", "selling_price": "420000"}])
    kit = EnergyProduct.objects.get(business=b, name="200W Solar Kit")
    receive_batch(b, user, items=[{"product_id": kit.pk, "quantity": "4", "unit_cost": "340000"}])
    receive_batch(b, user, items=[{"product_id": kit.pk, "quantity": "2"}])
    kit.refresh_from_db()
    assert kit.quantity_in_stock == 10 and kit.cost_price == D("320000.00") and kit.selling_price == D("420000.00")
    with pytest.raises(ValidationError):
        receive_batch(b, user, items=[{"product_id": kit.pk, "quantity": "1.5"}])


def test_welding_materials_and_grocery_on_their_own_receipts():
    from inventory.models_welding import WeldingMaterial

    user, b, _ = _shop(BusinessKind.WELDING)
    tube = WeldingMaterial.objects.create(business=b, name="Square tube 25x25", code="ST25", price_mwk=D("1"),
                                          quantity_in_stock=D("0"), price_confirmed=False)
    r = receive_batch(b, user, items=[{"product_id": tube.pk, "quantity": "12", "unit_cost": "18500"}],
                      invoice_ref="HW-9")
    tube.refresh_from_db()
    assert tube.quantity_in_stock == 12 and tube.price_mwk == D("18500") and tube.price_confirmed
    assert r.vertical == "welding" and r.goods_cost == D("222000.00")

    guser, g, _ = _shop(BusinessKind.GROCERY)
    rice = MerchProduct.objects.create(name="Rice 5kg", business=g, kind=BusinessKind.GROCERY, quantity_in_stock=0)
    gr = receive_batch(g, guser, items=[{"product_id": rice.pk, "quantity": "10", "unit": "base", "unit_cost": "9000"}])
    rice.refresh_from_db()
    assert rice.quantity_in_stock == 10 and gr.vertical == "grocery"


def test_one_vertical_cannot_receive_another_businesss_products():
    from inventory.models_welding import WeldingMaterial

    user, b, _ = _shop(BusinessKind.WELDING)
    _, other, _ = _shop(BusinessKind.WELDING)
    theirs = WeldingMaterial.objects.create(business=other, name="Flat bar", code="FB", price_mwk=D("1"),
                                            quantity_in_stock=D("5"))
    with pytest.raises(ValidationError, match="not found"):
        receive_batch(b, user, items=[{"product_id": theirs.pk, "quantity": "100"}])
    theirs.refresh_from_db()
    assert theirs.quantity_in_stock == 5 and not StockReceipt.objects.exists()


def test_adapter_chosen_from_the_business():
    _, b, _ = _shop(BusinessKind.PHARMACY)
    assert adapter_for(b) == "pharmacy"


def test_receiving_history_for_managers_only_and_never_another_business():
    from django.urls import reverse

    from tests.critical.conftest import create_membership, create_user, setup_authenticated_client

    user, b, loc = _shop(BusinessKind.ENERGY)
    r = receive_batch(b, user, items=[{"new_product_name": "Gel battery 200Ah", "quantity": "3", "unit_cost": "450000"}],
                      supplier_name="Sun Traders", invoice_ref="ST-501")
    c = setup_authenticated_client(user, b, loc)
    page = c.get(reverse("inventory:receiving_list")).content.decode()
    assert "Sun Traders" in page and "ST-501" in page and "1,350,000" in page
    detail = c.get(reverse("inventory:receiving_detail", args=[r.pk])).content.decode()
    assert "Gel battery 200Ah" in detail and "450,000" in detail
    assert "Sun Traders" in c.get(reverse("inventory:receiving_list"), {"q": "gel battery"}).content.decode()

    ouser, other, oloc = _shop(BusinessKind.ENERGY)
    oc = setup_authenticated_client(ouser, other, oloc)
    assert oc.get(reverse("inventory:receiving_detail", args=[r.pk])).status_code == 404
    assert "Sun Traders" not in oc.get(reverse("inventory:receiving_list")).content.decode()

    agent = create_user("agent-recv@example.test")
    create_membership(agent, b, role="AGENT")
    ac = setup_authenticated_client(agent, b, loc)
    assert ac.get(reverse("inventory:receiving_list")).status_code in (302, 403)
