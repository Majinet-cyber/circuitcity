"""Commit real checkouts, with all mail delivered to a private test outbox."""

from decimal import Decimal as D
from unittest.mock import patch

import pytest
from django.db import transaction

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from inventory.models_mixed_retail import RetailProduct, RetailSale
from inventory.models_verticals import ClothingSale, CementSale, GrocerySale
from inventory.services import liquor_stock, mixed_retail
from inventory.services.liquor_sale import create_liquor_sale_cart
from notifications.models import NotificationEvent
from notifications.services import notify_sale_completion
from tenants.models import Membership
from tests.critical.conftest import bootstrap_business_with_user, create_user

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def delivery(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.CELERY_BROKER_URL = ""


def receipts(business):
    return NotificationEvent.objects.filter(business=business, event_type="SALE_INSTANT")


def checkout(user, business, ref="TILL-42"):
    lines = []
    for product, unit, qty in (("Exercise book", "pcs", "2"), ("Sugar", "kg", "1.5")):
        p, _ = RetailProduct.objects.get_or_create(
            business=business,
            name=product,
            unit=unit,
            defaults=dict(cost_price=D("2000"), selling_price=D("3000"), stock_quantity=D("12")),
        )
        lines.append({"product_id": p.pk, "quantity": qty})
    return mixed_retail.sell(
        business=business,
        user=user,
        lines=lines,
        receipt_ref=ref,
        payments={"cash": "5000", "airtel_money": "3000", "mpamba": "2000", "credit": "500"},
        customer_name="Private Customer",
    )


def test_general_store_one_private_email_per_active_owner_and_manager(
    mailoutbox, django_capture_on_commit_callbacks
):
    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL)
    owner = create_user()
    business.created_by = owner  # legacy owner without a membership
    business.save(update_fields=["created_by"])
    agent = create_user()
    Membership.objects.create(business=business, user=agent, location=location, role="AGENT")
    Membership.objects.create(business=business, user=create_user(), role="MANAGER", status="REJECTED")
    inactive = create_user()
    inactive.is_active = False
    inactive.save(update_fields=["is_active"])
    Membership.objects.create(business=business, user=inactive, role="MANAGER")
    with django_capture_on_commit_callbacks(execute=True):
        checkout(agent, business)
        assert not receipts(business).exists()
    assert set(receipts(business).values_list("recipient_email", flat=True)) == {user.email, owner.email}
    assert receipts(business).filter(status="SENT").count() == 2
    for address in (user.email, owner.email):
        (message,) = [m for m in mailoutbox if "TILL-42" in m.body and m.to == [address]]
        for detail in (
            "Exercise book",
            "Sugar",
            "1.5 kg",
            "10,500",
            "3,500",
            "Cash",
            "Airtel Money",
            "TNM Mpamba",
            "On credit",
            business.name,
        ):
            assert detail in message.body
            assert detail in message.alternatives[0][0]
        assert "2 × Exercise book" in message.subject and "Profit MWK 3,500" in message.subject
        assert "Stock left · 10 pcs" in message.body and "Stock left · 10.5 kg" in message.body
        assert "Private Customer" not in message.body
    with django_capture_on_commit_callbacks(execute=True):
        assert checkout(agent, business)["duplicate"]
        for line in RetailSale.objects.filter(business=business):
            notify_sale_completion(line)
    assert len([m for m in mailoutbox if "TILL-42" in m.body]) == 2


def test_liquor_cart_final_split_and_duplicate(mailoutbox, django_capture_on_commit_callbacks):
    user, business, _ = bootstrap_business_with_user(BusinessKind.LIQUOR)
    lines = []
    for name in ("Castle Lite", "Carlsberg Green"):
        p = MerchProduct(
            business=business,
            kind=BusinessKind.LIQUOR,
            name=name,
            category="beer",
            bottles_per_crate=20,
            price_per_bottle=D("3000"),
            is_active=True,
            track_inventory=True,
        )
        liquor_stock.configure_product(p)
        liquor_stock.receive_stock(
            business=business, product_id=p.pk, unit="crate", quantity=4, cost_per_unit=D("40000"), user=user
        )
        lines.append({"product_id": p.pk, "quantity": 2, "unit": "bottle"})
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(2):
            create_liquor_sale_cart(
                business=business,
                user=user,
                lines=lines,
                client_txn_id="bar-1",
                payments={"cash": "4000", "mpamba": "5000", "credit": "3000"},
                customer_name="Regular customer",
            )
    event = receipts(business).get()
    assert event.status == "SENT" and event.recipient_email == user.email
    assert len(event.payload["lines"]) == 2
    (message,) = [m for m in mailoutbox if "Carlsberg Green" in m.body]
    assert "Stock left · 78 bottles" in message.body
    assert all(d in message.body for d in ("Castle Lite", "12,000", "TNM Mpamba", "On credit", "3,000"))


def test_rollback_and_mail_failure_cannot_change_stock(django_capture_on_commit_callbacks):
    user, business, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL)
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError), transaction.atomic():
            checkout(user, business)
            raise RuntimeError("abort sale")
    assert not receipts(business).exists()
    assert not RetailSale.objects.filter(business=business).exists()
    with patch("notifications.services.send_email", side_effect=RuntimeError("offline")):
        with django_capture_on_commit_callbacks(execute=True):
            checkout(user, business)
    assert receipts(business).get().status == "FAILED"
    assert RetailProduct.objects.get(business=business, name="Sugar").stock_quantity == D("10.5")


def test_busy_hour_and_same_ref_in_two_stores(django_capture_on_commit_callbacks):
    for _ in range(2):
        user, business, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL)
        NotificationEvent.objects.bulk_create(
            [
                NotificationEvent(
                    business=business,
                    event_type="SALE_INSTANT",
                    status="SENT",
                    dedupe_key=f"earlier-{n}",
                    recipient_email=user.email,
                )
                for n in range(30)
            ]
        )
        with django_capture_on_commit_callbacks(execute=True):
            checkout(user, business)
        assert receipts(business).filter(status="SENT", recipient_email=user.email).count() == 31


@pytest.mark.parametrize(
    ("kind", "model"),
    [
        (BusinessKind.GROCERY, GrocerySale),
        (BusinessKind.CLOTHING, ClothingSale),
        (BusinessKind.CEMENT, CementSale),
    ],
)
def test_other_tills_and_resaves(kind, model, django_capture_on_commit_callbacks):
    user, business, _ = bootstrap_business_with_user(kind)
    product = MerchProduct.objects.create(name="Local product", business=business, kind=kind)
    with django_capture_on_commit_callbacks(execute=True):
        sale = model.objects.create(
            product=product,
            business=business,
            quantity=2,
            unit_price=D("400"),
            total_price=D("800"),
            unit_cost=D("200"),
            total_cost=D("400"),
            sold_by=user,
        )
        sale.save()
    event = receipts(business).get()
    assert event.status == "SENT" and event.recipient_email == user.email
    assert event.payload["product_name"] == product.name and D(event.payload["revenue"]) == 800


def test_no_sale_email_for_corrections_or_removed_creator(django_capture_on_commit_callbacks):
    user, business, _ = bootstrap_business_with_user(BusinessKind.GROCERY)
    p = MerchProduct.objects.create(name="Rice", business=business, kind=BusinessKind.GROCERY)
    with django_capture_on_commit_callbacks(execute=True):
        GrocerySale.objects.create(product=p, business=business, unit_price=D("100"), sale_type="correction")
        GrocerySale.objects.create(product=p, business=business, unit_price=D("100"), is_deleted=True)
    assert not receipts(business).exists()
    Membership.objects.filter(user=user, business=business).update(status="REJECTED")
    with django_capture_on_commit_callbacks(execute=True):
        GrocerySale.objects.create(product=p, business=business, unit_price=D("100"))
    assert not receipts(business).exists()


def test_large_phone_and_computer_sale_one_receipt(mailoutbox, django_capture_on_commit_callbacks):
    import json
    from django.urls import reverse
    from tests.critical.test_phone_pos import _laptop, _phone
    from tests.critical.conftest import setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.PHONES)
    client = setup_authenticated_client(user, business, location)
    phone = _phone(business, location, "356789012345751")
    _phone(business, location, "356789012345752")
    lap = _laptop(business, location, "ABC1234")
    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            reverse("inventory:phone_pos"),
            {
                "lines": json.dumps(
                    [{"id": phone.pk, "price": "500000"}, {"id": f"e{lap.pk}", "price": "950000"}]
                ),
                "split": "1",
                "pay_cash": "700000",
                "pay_bank": "750000",
            },
        )
    event = receipts(business).get()
    assert event.status == "SENT" and D(event.payload["profit"]) == 550000
    assert not NotificationEvent.objects.filter(event_type="IMPORTANT_ALERT", business=business).exists()
    (message,) = [m for m in mailoutbox if "SPARK 40" in m.subject]
    assert "Big Sale" in message.subject and "1,450,000" in message.subject
    assert all(
        part in message.body
        for part in [
            "TECNO SPARK 40",
            "IMEI 356789012345751",
            "Stock left · 1 at this location",
            "250 G9",
            "ABC1234",
            "Stock left · 0 at this location",
            "700,000",
            "Bank transfer",
            "750,000",
        ]
    )


def test_liquor_partial_bottle_shows_remaining_servings(mailoutbox, django_capture_on_commit_callbacks):
    from tests.critical.test_liquor_volume_model import receive, sell, spirit

    user, business, _ = bootstrap_business_with_user(BusinessKind.LIQUOR)
    product = spirit(business)
    receive(business, user, product, "bottle", 3, "40000")
    with django_capture_on_commit_callbacks(execute=True):
        sell(business, user, product, "shot", 2)
    (message,) = [m for m in mailoutbox if "Smirnoff" in m.subject]
    assert "2 shots" in message.body and "2 full bottles" in message.body and "23 shots" in message.body


def test_pharmacy_stock_excludes_expired_batches(mailoutbox, django_capture_on_commit_callbacks):
    from datetime import timedelta
    from django.utils import timezone
    from inventory.models_pharmacy import PharmacyBatch
    from inventory.services import pharmacy_sale

    user, business, _ = bootstrap_business_with_user(BusinessKind.PHARMACY)
    p = MerchProduct.objects.create(
        business=business,
        kind=BusinessKind.PHARMACY,
        name="Tablets",
        category="tablets_capsules",
        strip_size=10,
        box_size=10,
    )
    for days in (-10, 30, 60):
        PharmacyBatch.objects.create(
            business=business,
            merch_product=p,
            batch_number=str(days),
            quantity=15,
            expiry_date=timezone.localdate() + timedelta(days=days),
            cost_price=D("50"),
            selling_price=D("100"),
        )
    with django_capture_on_commit_callbacks(execute=True):
        pharmacy_sale.checkout(
            business=business,
            user=user,
            receipt_ref="rx-1",
            lines=[{"product_id": p.pk, "quantity": 2, "unit": "strip"}],
        )
    (message,) = [m for m in mailoutbox if "Tablets" in m.subject]
    assert "Stock left · 10 base units" in message.body and "2,000" in message.body


def test_gym_plan_no_inventory_or_invented_cost(mailoutbox, django_capture_on_commit_callbacks):
    from inventory.models_verticals import GymMember, GymPlan
    from inventory.services import gym_payments

    user, business, _ = bootstrap_business_with_user(BusinessKind.GYM)
    plan = GymPlan.objects.create(business=business, name="Day pass", duration_days=1, price=D("3000"))
    member = GymMember.objects.create(business=business, name="Gym member", membership_fee=D("3000"))
    with django_capture_on_commit_callbacks(execute=True):
        gym_payments.record_membership(business=business, user=user, member_id=member.pk, plan_id=plan.pk)
    (message,) = [m for m in mailoutbox if "Day pass" in m.subject]
    assert "Stock left" not in message.body and "Gross profit unavailable" in message.body


def test_weight_sale_and_zero_stock_snapshot(mailoutbox, django_capture_on_commit_callbacks):
    from inventory.models_butchery import ButcheryProduct
    from inventory.services import butchery

    user, business, _ = bootstrap_business_with_user(BusinessKind.BUTCHERY)
    beef = ButcheryProduct.objects.create(
        business=business,
        name="Steak",
        category="beef",
        meat_type="beef",
        unit="kg",
        cost_price=D("8000"),
        selling_price=D("12000"),
        stock_quantity=D("0.75"),
    )
    with django_capture_on_commit_callbacks(execute=True):
        butchery.sell(
            business=business, user=user, lines=[{"product_id": beef.pk, "quantity": "750", "unit": "g"}]
        )
    (msg,) = [m for m in mailoutbox if "Steak" in m.subject]
    assert "0.75 kg" in msg.body and "Stock left · 0 kg" in msg.body and "3,000" in msg.body


def test_size_specific_clothing_balance_and_loss(mailoutbox, django_capture_on_commit_callbacks):
    from inventory.models_verticals import ClothingVariant
    from inventory.services import clothing_sales

    user, business, _ = bootstrap_business_with_user(BusinessKind.CLOTHING)
    tee = MerchProduct.objects.create(
        business=business,
        name="T-shirt",
        kind="clothing",
        category="shirt",
        cost_price=D("4000"),
        selling_price=D("6000"),
    )
    m = ClothingVariant.objects.create(product=tee, size="M", color="Blue", quantity_in_stock=3)
    ClothingVariant.objects.create(product=tee, size="L", color="Blue", quantity_in_stock=9)
    with django_capture_on_commit_callbacks(execute=True):
        clothing_sales.sell(
            business=business, user=user, lines=[{"variant_id": m.pk, "quantity": 2, "unit_price": "3500"}]
        )
    (msg,) = [m for m in mailoutbox if "T-shirt" in m.subject]
    assert "M / Blue" in msg.body and "Stock left · 1" in msg.body and "Profit MWK -1,000" in msg.subject


def test_paid_marketplace_order_only_on_transition(mailoutbox, django_capture_on_commit_callbacks):
    from inventory.models_marketplace import MarketplaceListing, MarketplaceOrder

    _, business, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL)
    listing = MarketplaceListing.objects.create(business=business, title="Notebook")
    with django_capture_on_commit_callbacks(execute=True):
        order = MarketplaceOrder.objects.create(
            listing=listing,
            seller_business=business,
            quantity=2,
            unit_price=D("800"),
            buyer_name="Private buyer",
        )
    assert not receipts(business).exists()
    with django_capture_on_commit_callbacks(execute=True):
        order.mark_paid()
        order.save()
    event = receipts(business).get()
    assert event.status == "SENT" and event.payload["product_name"] == "Notebook"
    assert "Private buyer" not in str(event.payload)


def test_crop_and_ledger_generate_one_receipt_for_the_final_stock(django_capture_on_commit_callbacks):
    from inventory.models_farm import FarmCrop, FarmCropSale, FarmLedgerEntry

    user, business, _ = bootstrap_business_with_user(BusinessKind.FARM)
    crop = FarmCrop.objects.create(business=business, name="Rice", unit="kg", quantity_available=D("40"))
    with django_capture_on_commit_callbacks(execute=True), transaction.atomic():
        entry = FarmLedgerEntry.objects.create(
            business=business,
            entry_type="sale",
            quantity=5,
            unit="kg",
            description="Rice",
            amount_mwk=D("25000"),
            created_by=user,
        )
        FarmCropSale.objects.create(
            business=business,
            crop=crop,
            ledger_entry=entry,
            quantity=5,
            unit_price_mwk=D("5000"),
            created_by=user,
        )
        crop.quantity_available = D("35")
        crop.save(update_fields=["quantity_available"])
    receipt = receipts(business).get()
    assert receipt.payload["lines"][0]["stock_left"] == "35 kg"


def test_energy_depletion_and_other_store_rejected(django_capture_on_commit_callbacks):
    from inventory.models_energy import EnergyItemSale, EnergyProduct

    user, business, _ = bootstrap_business_with_user(BusinessKind.ENERGY)
    _, other, _ = bootstrap_business_with_user(BusinessKind.ENERGY)
    product = EnergyProduct.objects.create(business=business, name="Solar panel", quantity_in_stock=2)
    with django_capture_on_commit_callbacks(execute=True):
        EnergyItemSale.objects.create(
            business=business,
            product=product,
            quantity=1,
            unit_price=D("65000"),
            unit_cost=D("40000"),
            sold_by=user,
        )
        product.quantity_in_stock = 1
        product.save(update_fields=["quantity_in_stock"])
        EnergyItemSale.objects.create(
            business=other, product=product, quantity=1, unit_price=D("65000"), unit_cost=D("40000")
        )
    event = receipts(business).get()
    assert D(event.payload["profit"]) == 25000 and event.payload["lines"][0]["stock_left"].startswith("1")
    assert not receipts(other).exists()
