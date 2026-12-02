# inventory/services/liquor_sale.py
"""
Liquor Sale Service - centralized business logic for all liquor sales.
Ensures all sales are atomic and safe against race conditions.

SIMPLIFICATION RULES:
- NO BARCODE required for liquor (barcode is optional)
- Enforce real-world unit rules (beer=bottle/crate, cider=bottle/6-pack, etc.)
- Use shared conversion helper from liquor_config
"""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, Any, Optional
import logging

from django.db import transaction
from django.db.models import F
from django.core.exceptions import ValidationError
from django.utils import timezone

from inventory.models import MerchProduct
from inventory.models_verticals import (
    LiquorSale,
    LiquorCredit,
    LiquorWalletEntry,
    LiquorUnitType,
    LiquorSaleType,
    LiquorCreditStatus,
)
from inventory.business_kinds import BusinessKind

logger = logging.getLogger(__name__)


class OutOfStockError(Exception):
    """Raised when there's insufficient stock for a sale"""

    pass


@transaction.atomic
def stock_in_liquor(
    *,
    business,
    product_id: int,
    user,
    quantity: int,
    unit: str,
    cost_per_unit: Decimal,
    location=None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Backwards-compatible wrapper around liquor_stock.receive_stock."""
    from inventory.services import liquor_stock

    result = liquor_stock.receive_stock(
        business=business, product_id=product_id, unit=unit, quantity=quantity,
        cost_per_unit=cost_per_unit, user=user, location=location, notes=notes or "",
    )
    result["sellable_added"] = result["units_added"]
    result["barman_shots_recorded"] = 0
    return result


def _payment_split(total, is_credit, payment_method, cash_amount, bank_amount, mobile_money_amount):
    from inventory.models_verticals import PaymentMethod

    if is_credit:
        return PaymentMethod.CASH, Decimal("0.00"), Decimal("0.00"), Decimal("0.00")
    cash_amount, bank_amount, mobile_money_amount = (
        Decimal(str(x or 0)) for x in (cash_amount, bank_amount, mobile_money_amount)
    )
    mix = cash_amount + bank_amount + mobile_money_amount
    method = (payment_method or "").lower()
    if not method:
        if bank_amount > 0 and cash_amount == 0 and mobile_money_amount == 0:
            method = "bank"
        elif mobile_money_amount > 0 and cash_amount == 0 and bank_amount == 0:
            method = "mobile_money"
        else:
            method = "cash"
    if method == "mobile":
        method = "mobile_money"
    if mix == 0:
        if method == "bank":
            bank_amount = total
        elif method == "mobile_money":
            mobile_money_amount = total
        else:
            cash_amount = total
        mix = total
    if mix != total:
        raise ValidationError(f"Payment mix total (K{mix}) must equal sale total (K{total})")
    enum = {"cash": PaymentMethod.CASH, "bank": PaymentMethod.BANK, "mobile_money": PaymentMethod.MOBILE_MONEY}
    return enum.get(method, PaymentMethod.CASH), cash_amount, bank_amount, mobile_money_amount


@transaction.atomic
def create_liquor_sale(
    *,
    business,
    product_id: int,
    user,
    quantity: int,
    unit: str,
    unit_price: Optional[Decimal] = None,
    sale_type: str = "cash",  # "cash" or "credit"
    customer_name: Optional[str] = None,
    customer_phone: Optional[str] = None,
    notes: Optional[str] = None,
    cash_amount: Decimal = Decimal("0.00"),
    bank_amount: Decimal = Decimal("0.00"),
    mobile_money_amount: Decimal = Decimal("0.00"),
    payment_method: Optional[str] = None,  # "cash", "bank", "mobile_money"
    shift=None,
    client_txn_id: Optional[str] = None,
    location=None,
    _create_credit: bool = True,
    _record_wallet: bool = True,
    cart_ref: str = "",
) -> Dict[str, Any]:
    """
    Record one liquor sale line atomically.

    * The selling unit is validated against the product category
      (inventory/liquor_rules.py); e.g. beer can only be sold by the bottle.
    * Stock is taken through inventory.services.liquor_stock: whole bottles,
      unopened containers, or millilitres poured from opened containers.
    * Cost of goods sold is recorded at the current weighted-average cost
      and stored on the sale, together with the exact stock taken, so a
      reversal restores precisely what was consumed.
    * ``client_txn_id`` makes the call idempotent per rendered sell form.
    """
    from inventory import liquor_rules as R
    from inventory.services import liquor_stock

    client_txn_id = (client_txn_id or "").strip()[:64] or None

    try:
        product = MerchProduct.objects.select_for_update().get(
            pk=product_id, business=business, kind=BusinessKind.LIQUOR, is_active=True
        )
    except MerchProduct.DoesNotExist:
        raise ValidationError("Product not found or not available")

    # Idempotency (the product row lock serialises concurrent requests).
    if client_txn_id:
        existing = LiquorSale.all_objects.filter(business=business, client_txn_id=client_txn_id).first()
        if existing is not None:
            return {
                "ok": True,
                "duplicate": True,
                "sale_id": existing.id,
                "credit_id": existing.linked_credit_id,
                "message": f"Sale #{existing.id} was already recorded",
            }

    is_credit = sale_type == "credit"
    if is_credit and not (customer_name or "").strip():
        raise ValidationError("Customer name is required for credit sales")

    liquor_stock.ensure_ready(product)
    R.validate_product_config(product)
    unit = R.validate_sale_unit(product, unit)
    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        raise ValidationError("Quantity must be a whole number.")
    if quantity <= 0:
        raise ValidationError("Quantity must be at least 1.")

    if unit_price in (None, ""):
        unit_price = R.default_sale_price(product, unit)
        if not unit_price:
            raise ValidationError(f"{product.name} has no selling price per {R.unit_label(unit).lower()}.")
    unit_price = Decimal(str(unit_price))
    if unit_price <= 0:
        raise ValidationError("Sale total must be greater than zero")
    total = (Decimal(quantity) * unit_price).quantize(Decimal("0.01"))

    method_enum, cash_amount, bank_amount, mobile_money_amount = _payment_split(
        total, is_credit, payment_method, cash_amount, bank_amount, mobile_money_amount
    )

    location = liquor_stock.resolve_location(business, location)
    qty_before = product.quantity_in_stock or 0
    if product.track_inventory:
        try:
            take = liquor_stock.take_for_sale(product, unit, quantity, location, user=user)
        except liquor_stock.InsufficientStockError as e:
            raise OutOfStockError("; ".join(e.messages))
    else:
        take = liquor_stock.Take()
        if R.is_poured(product) and unit == R.serving_unit(product):
            take.cost = liquor_stock._value(product, 0, quantity * R.poured_config(product).serving_ml)
        elif R.is_poured(product):
            take.cost = liquor_stock._value(product, quantity, 0)
        else:
            take.cost = liquor_stock._value(product, quantity * R.bottles_per_stock_unit(product, unit), 0)

    total_cost = take.cost
    unit_cost = (total_cost / quantity).quantize(Decimal("0.01"))

    sale = LiquorSale.objects.create(
        business=business,
        product=product,
        shift=shift,
        location=location,
        unit=unit,
        quantity=quantity,
        unit_price=unit_price,
        total_price=total,
        unit_cost=unit_cost,
        total_cost=total_cost,
        sale_type=LiquorSaleType.CREDIT if is_credit else LiquorSaleType.SALE,
        is_credit=is_credit,
        sold_by=user,
        notes=notes or "",
        payment_method=method_enum,
        cash_amount=cash_amount,
        bank_amount=bank_amount,
        mobile_money_amount=mobile_money_amount,
        client_txn_id=client_txn_id,
        stock_units_moved=take.units,
        stock_ml_moved=take.ml,
        cart_ref=(cart_ref or "")[:64],
    )
    if product.track_inventory:
        liquor_stock.record_sale_movement(product, location, sale, take, unit, quantity, user=user)

    credit = None
    if is_credit and _create_credit:
        credit = LiquorCredit.objects.create(
            business=business,
            customer_name=customer_name,
            customer_phone=customer_phone or "",
            amount=total,
            amount_paid=Decimal("0.00"),
            status=LiquorCreditStatus.OPEN,
            notes=notes or f"{product.name} - {quantity} {unit}",
            related_sale=sale,
            created_by=user,
        )
        sale.linked_credit = credit
        sale.save(update_fields=["linked_credit"])
    elif not is_credit and _record_wallet:
        LiquorWalletEntry.objects.create(
            business=business,
            amount=total,
            description=f"Sale: {product.name} ({quantity} {R.unit_label(unit, quantity).lower()})"[:255],
            entry_type="income",
            related_sale=sale,
            created_by=user,
        )

    def _notify():
        try:
            _send_sale_notification(
                business=business, sale=sale, product=product, user=user, quantity=quantity, unit=unit,
                unit_price=unit_price, total=total, is_credit=is_credit, customer_name=customer_name,
                payment_method=method_enum, cash_amount=cash_amount, bank_amount=bank_amount,
                mobile_money_amount=mobile_money_amount,
            )
        except Exception as email_err:  # never block a sale on email
            logger.error(f"Sale email notification failed for sale #{sale.id}: {email_err}", exc_info=True)

    transaction.on_commit(_notify)

    # Low-stock / out-of-stock alert, once, when this sale crosses the threshold.
    def _stock_alert():
        try:
            from inventory.views_liquor_inventory import LOW_STOCK_THRESHOLD, _send_stock_alert_if_needed

            if qty_before > LOW_STOCK_THRESHOLD >= (product.quantity_in_stock or 0) or (
                qty_before > 0 and (product.quantity_in_stock or 0) == 0
            ):
                _send_stock_alert_if_needed(product, business)
        except Exception as alert_err:
            logger.error(f"Stock alert failed for product {product.pk}: {alert_err}", exc_info=True)

    if product.track_inventory:
        transaction.on_commit(_stock_alert)

    unit_text = R.unit_label(unit, quantity).lower()
    return {
        "ok": True,
        "sale_id": sale.id,
        "credit_id": credit.id if credit else None,
        "total": total,
        "cost": total_cost,
        "message": (
            f"Sold {quantity} {unit_text} of {product.name}"
            if not is_credit
            else f"Credit sale recorded: {quantity} {unit_text} of {product.name} for {customer_name}"
        ),
    }


@transaction.atomic
def create_liquor_sale_cart(
    *,
    business,
    user,
    lines,
    sale_type: str = "cash",
    customer_name: Optional[str] = None,
    customer_phone: Optional[str] = None,
    payment_method: Optional[str] = "cash",
    payments: Optional[Dict[str, Any]] = None,
    notes: Optional[str] = None,
    client_txn_id: Optional[str] = None,
    location=None,
    shift=None,
) -> Dict[str, Any]:
    """
    Record several lines (different products and units) as ONE sale:
    all lines succeed or none do.

    Payment: either ``payments`` (a split such as {"cash": 200000, "bank":
    150000, "airtel_money": 100000, "mpamba": 0, "credit": 150000}) or the
    legacy ``payment_method`` / ``sale_type`` (one method or full credit).
    The split must equal the cart total; a credit portion needs a customer.
    Revenue and COGS are recognised once, at sale time (credit included);
    only the received portion is posted to Cash & Bank; the credit portion
    becomes ONE customer credit for the cart.

    lines: [{"product_id": int, "unit": str, "quantity": int, "unit_price": optional}]
    """
    import uuid

    from wallet import payment_allocation as PA

    if not lines:
        raise ValidationError("Add at least one item.")
    if len(lines) > 50:
        raise ValidationError("Too many items in one sale.")
    base_key = (client_txn_id or "").strip()[:56] or None
    cart_ref = base_key or uuid.uuid4().hex

    # Idempotent replay of an already recorded cart
    if base_key and LiquorSale.all_objects.filter(business=business, client_txn_id=f"{base_key}:0").exists():
        existing = list(LiquorSale.all_objects.filter(business=business, cart_ref=cart_ref).order_by("pk"))
        return {
            "ok": True, "duplicate": True, "sale_ids": [x.pk for x in existing],
            "total": sum((x.total_price for x in existing), Decimal("0.00")),
            "credit_id": existing[0].linked_credit_id if existing else None,
            "cart_ref": cart_ref,
        }

    full_credit_legacy = payments is None and sale_type == "credit"
    if full_credit_legacy and not (customer_name or "").strip():
        raise ValidationError("Customer name is required for credit sales")

    sale_ids = []
    for i, line in enumerate(lines):
        r = create_liquor_sale(
            business=business,
            product_id=line["product_id"],
            user=user,
            quantity=line.get("quantity"),
            unit=line.get("unit"),
            unit_price=line.get("unit_price"),
            sale_type="credit" if full_credit_legacy else "cash",
            customer_name=customer_name,
            customer_phone=customer_phone,
            notes=notes,
            payment_method=payment_method if payments is None else "cash",
            shift=shift,
            location=location,
            client_txn_id=f"{base_key}:{i}" if base_key else None,
            _create_credit=False,
            _record_wallet=False,
            cart_ref=cart_ref,
        )
        sale_ids.append(r["sale_id"])

    sales = list(LiquorSale.objects.filter(pk__in=sale_ids).order_by("pk"))
    total = sum((x.total_price for x in sales), Decimal("0.00"))

    if payments is not None:
        alloc = PA.validate(total, payments, customer_name=customer_name or "", customer_phone=customer_phone or "")
    elif full_credit_legacy:
        alloc = PA.validate(total, {"credit": total}, customer_name=customer_name or "",
                            customer_phone=customer_phone or "")
    else:
        alloc = PA.single(total, payment_method or "cash")

    # Spread the received amounts over the lines (proportionally, remainder on
    # the last line) so per-line payment-mix reports stay consistent.
    fields = {"cash": "cash_amount", "bank": "bank_amount", "airtel_money": "mobile_money_amount",
              "mpamba": "mobile_money_amount"}
    per_line = {x.pk: {"cash_amount": Decimal("0.00"), "bank_amount": Decimal("0.00"),
                       "mobile_money_amount": Decimal("0.00")} for x in sales}
    for method, amount in alloc.parts.items():
        if method not in fields:
            continue
        remaining = amount
        for idx, sale in enumerate(sales):
            if idx == len(sales) - 1:
                share = remaining
            else:
                share = min((amount * sale.total_price / total).quantize(Decimal("0.01")), remaining)
            per_line[sale.pk][fields[method]] += share
            remaining -= share
    is_full_credit = alloc.received == 0
    method_map = {"cash": "cash", "bank": "bank", "airtel_money": "mobile_money", "mpamba": "mobile_money",
                  "credit": "cash"}
    for sale in sales:
        LiquorSale.all_objects.filter(pk=sale.pk).update(
            sale_type=LiquorSaleType.CREDIT if is_full_credit else LiquorSaleType.SALE,
            is_credit=is_full_credit,
            payment_method=method_map[alloc.primary_method],
            **per_line[sale.pk],
        )

    credit_id = None
    if alloc.credit > 0:
        credit = LiquorCredit.objects.create(
            business=business, customer_name=alloc.customer_name, customer_phone=alloc.customer_phone,
            amount=alloc.credit, amount_paid=Decimal("0.00"), status=LiquorCreditStatus.OPEN,
            notes=notes or f"{len(sales)} item(s), sale {cart_ref[:12]}", related_sale=sales[0], created_by=user,
        )
        LiquorSale.all_objects.filter(pk__in=sale_ids).update(linked_credit=credit)
        credit_id = credit.id

    PA.record(business, f"liquor:cart:{cart_ref}", alloc, created_by=user, category="Liquor sale")
    if alloc.received > 0:
        LiquorWalletEntry.objects.create(
            business=business, amount=alloc.received,
            description=(f"Sale {cart_ref[:12]}: " + ", ".join(f"{lbl} MK {amt:,.0f}" for lbl, amt in alloc.breakdown()))[:255],
            entry_type="income", related_sale=sales[0], created_by=user,
        )
    return {
        "ok": True, "duplicate": False, "sale_ids": sale_ids, "total": total, "credit_id": credit_id,
        "received": alloc.received, "credit": alloc.credit, "breakdown": alloc.breakdown(), "cart_ref": cart_ref,
    }


@transaction.atomic
def void_liquor_cart(*, business, cart_ref: str, user, reason: str, restore_stock: bool = True) -> Dict[str, Any]:
    """
    Reverse a whole sale (all lines of a cart): stock restored per line,
    the cart's customer credit cancelled (refused if partly repaid), money
    received refunded through Cash & Bank, and the payment split reversed.
    """
    from inventory.services import liquor_stock
    from wallet import payment_allocation as PA

    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A reason is required to void a sale")
    sales = list(LiquorSale.all_objects.select_for_update().filter(business=business, cart_ref=cart_ref).order_by("pk"))
    if not sales:
        raise ValidationError("Sale not found")
    if all(x.is_voided for x in sales):
        raise SaleAlreadyVoidedError("This sale is already voided")
    credit_ids = {x.linked_credit_id for x in sales if x.linked_credit_id}
    credits = list(LiquorCredit.objects.select_for_update().filter(pk__in=credit_ids))
    for c in credits:
        if c.amount_paid > 0:
            raise ValidationError(
                f"The customer has already repaid MK {c.amount_paid:,.2f} on this credit. "
                "Reverse or refund the repayment first."
            )
    restored = 0
    total = Decimal("0.00")
    for x in sales:
        if x.is_voided:
            continue
        product = MerchProduct.objects.select_for_update().get(pk=x.product_id)
        if restore_stock and product.track_inventory:
            restored += liquor_stock.restore_for_sale(x, user=user, reason=reason)
        total += x.total_price
        LiquorSale.all_objects.filter(pk=x.pk).update(
            is_voided=True, voided_at=timezone.now(), voided_by=user, void_reason=reason[:255],
            stock_restored_units=0,
        )
    for c in credits:
        c.status = LiquorCreditStatus.CANCELLED
        c.save(update_fields=["status"])
    refunded = PA.reverse(business, f"liquor:cart:{cart_ref}", created_by=user, reason=reason)
    received = sum((amt for m, amt in refunded.items() if m != "credit"), Decimal("0.00"))
    if received > 0:
        LiquorWalletEntry.objects.create(
            business=business, amount=received, description=f"Reversal of sale {cart_ref[:12]} - {reason}"[:255],
            entry_type="expense", related_sale=sales[0], created_by=user,
        )
    return {"ok": True, "sale_id": sales[0].pk, "stock_restored": restored, "revenue_impact": -total,
            "refunded": received, "credit_cancelled": bool(credits)}


class SaleAlreadyVoidedError(ValidationError):
    """Raised when a void is requested for a sale that is already voided."""


@transaction.atomic
def void_liquor_sale(
    *,
    business,
    sale_id: int,
    user,
    reason: str,
    restore_stock: bool = True,
) -> Dict[str, Any]:
    """
    Reverse (void) a liquor sale: the single source of truth for every
    rollback/void entry point.

    - Locks the sale; a second void is refused.
    - Restores exactly the stock the sale consumed (bottles, sealed
      containers, or millilitres back into the opened container).
    - Reduces/cancels the linked customer credit (refused if the customer
      has already paid something on it - record the refund first).
    - Writes a reversing wallet entry for paid sales.
    - Keeps the row (is_voided=True) for audit; the default manager excludes
      it from revenue, COGS and profit.
    """
    from inventory.services import liquor_stock

    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A reason is required to void a sale")
    try:
        sale = LiquorSale.all_objects.select_for_update().get(pk=sale_id, business=business)
    except LiquorSale.DoesNotExist:
        raise ValidationError("Sale not found")
    if sale.is_voided:
        raise SaleAlreadyVoidedError(f"Sale #{sale.id} is already voided")

    # Sales made through the cart carry their payment split at cart level;
    # reverse the whole sale so payments, credit and stock stay consistent.
    if sale.cart_ref:
        from wallet.models import SalePayment

        ref = f"liquor:cart:{sale.cart_ref}"
        cart_payments = SalePayment.objects.select_for_update().filter(business=business, reference=ref, is_reversed=False)
        if cart_payments.exists():
            siblings = LiquorSale.all_objects.filter(business=business, cart_ref=sale.cart_ref).exclude(pk=sale.pk)
            if not siblings.filter(is_voided=False).exists():
                return void_liquor_cart(business=business, cart_ref=sale.cart_ref, user=user, reason=reason,
                                        restore_stock=restore_stock)
            received = cart_payments.exclude(method="credit")
            if received.exists():
                raise ValidationError(
                    "This item was sold together with other items and part of the sale was paid. Void the "
                    "whole sale so the payments are refunded correctly."
                )
            # Entirely unpaid credit sale: returning one item reduces what the
            # customer owes (handled below via the linked credit) and the
            # recorded credit allocation by the same amount.
            credit_row = cart_payments.filter(method="credit").first()
            if credit_row is not None:
                remaining = credit_row.amount - (sale.total_price or Decimal("0"))
                if remaining > 0:
                    SalePayment.objects.filter(pk=credit_row.pk).update(amount=remaining)
                else:
                    SalePayment.objects.filter(pk=credit_row.pk).update(is_reversed=True, reversed_at=timezone.now())

    if sale.linked_credit_id:
        credit = LiquorCredit.objects.select_for_update().get(pk=sale.linked_credit_id)
    else:
        credit = LiquorCredit.objects.select_for_update().filter(business=business, related_sale=sale).first()
    if credit is not None and credit.amount_paid > 0:
        raise ValidationError(
            f"Customer has already paid MK {credit.amount_paid:,.2f} on this credit. "
            f"Record the refund before voiding the sale."
        )

    product = MerchProduct.objects.select_for_update().get(pk=sale.product_id)
    stock_restored = 0
    if restore_stock and product.track_inventory:
        stock_restored = liquor_stock.restore_for_sale(sale, user=user, reason=reason)

    if credit is not None:
        remaining = (credit.amount or Decimal("0")) - (sale.total_price or Decimal("0"))
        if remaining > 0:
            credit.amount = remaining
            credit.save(update_fields=["amount"])
        else:
            credit.status = LiquorCreditStatus.CANCELLED
            credit.save(update_fields=["status"])
    elif not sale.is_free and sale.total_price > 0:
        LiquorWalletEntry.objects.create(
            business=business,
            amount=sale.total_price,
            description=f"Reversal of sale #{sale.id}: {product.name} ({sale.quantity} {sale.unit}) - {reason}"[:255],
            entry_type="expense",
            related_sale=sale,
            created_by=user,
        )

    sale.is_voided = True
    sale.voided_at = timezone.now()
    sale.voided_by = user
    sale.void_reason = reason[:255]
    sale.stock_restored_units = stock_restored
    sale.save(update_fields=["is_voided", "voided_at", "voided_by", "void_reason", "stock_restored_units"])

    logger.info(
        "Liquor sale %s voided by user %s (business %s): stock_restored=%s reason=%s",
        sale.id, getattr(user, "id", None), business.id, stock_restored, reason,
    )
    return {
        "ok": True,
        "sale_id": sale.id,
        "stock_restored": stock_restored,
        "revenue_impact": -sale.total_price,
        "credit_cancelled": credit is not None,
    }


def _send_sale_notification(
    *,
    business,
    sale,
    product,
    user,
    quantity: int,
    unit: str,
    unit_price,
    total,
    is_credit: bool,
    customer_name=None,
    payment_method=None,
    cash_amount=None,
    bank_amount=None,
    mobile_money_amount=None,
) -> None:
    """Send sale notification email to business manager. Non-blocking helper."""
    from inventory.views_liquor_inventory import _get_manager_email
    manager_email = _get_manager_email(business)
    if not manager_email:
        logger.info(f"No manager email for business {business.id}, skipping sale notification")
        return

    # Build payment type description
    if is_credit:
        payment_desc = "Credit Sale"
    else:
        amounts = {}
        if cash_amount and cash_amount > 0:
            amounts["Cash"] = cash_amount
        if bank_amount and bank_amount > 0:
            amounts["Bank Transfer"] = bank_amount
        if mobile_money_amount and mobile_money_amount > 0:
            amounts["Mobile Money"] = mobile_money_amount
        if len(amounts) > 1:
            payment_desc = "Split Payment: " + ", ".join(f"{k} MK {v:,.0f}" for k, v in amounts.items())
        elif amounts:
            payment_desc = list(amounts.keys())[0]
        else:
            payment_desc = str(payment_method or "Cash")

    from cc.services.email_dispatcher import send_event_email, EmailEvent
    from django.utils import timezone
    send_event_email(
        EmailEvent.SALE_OCCURRED,
        to=manager_email,
        context={
            "business_name": business.name,
            "sale_id": sale.id,
            "cashier": getattr(user, "get_full_name", lambda: getattr(user, "username", "Unknown"))() or getattr(user, "username", "Unknown"),
            "product_name": product.name,
            "product_category": product.category or "Unknown",
            "quantity": quantity,
            "unit": unit,
            "unit_price": str(unit_price),
            "total_revenue": str(total),
            "payment_type": payment_desc,
            "is_credit": is_credit,
            "customer_name": customer_name or "",
            "timestamp": timezone.now().strftime("%Y-%m-%d %H:%M:%S"),
            "subject": f"Sale Completed - {business.name}",
        },
        business=business,
        user=user,
        force=True,
    )
    logger.info(f"Sale notification email sent for sale #{sale.id} to {manager_email}")


@transaction.atomic
def create_liquor_sale_by_barcode(
    *,
    business,
    user,
    barcode: str,
    quantity: int = 1,
    unit: str = "bottle",  # "bottle", "shot", or "glass"
    unit_price: Optional[Decimal] = None,
    sale_type: str = "cash",
    customer_name: Optional[str] = None,
    customer_phone: Optional[str] = None,
    notes: Optional[str] = None,
    cash_amount: Decimal = Decimal("0.00"),
    bank_amount: Decimal = Decimal("0.00"),
    mobile_money_amount: Decimal = Decimal("0.00"),
    payment_method: Optional[str] = None,  # "cash", "bank", "mobile_money"
    shift=None,
) -> Dict[str, Any]:
    """
    Create a liquor sale by barcode (for Quick Sell / Fast Sell).

    This function:
    - Looks up product by barcode
    - Determines appropriate unit and price
    - Creates sale atomically

    Args:
        business: Business instance
        user: User making the sale
        barcode: Product barcode
        quantity: Quantity to sell
        unit: Unit type ("bottle", "shot", or "glass") - defaults to "bottle"
        unit_price: Price per unit (if None, uses product's default price)
        sale_type: "cash" or "credit"
        customer_name: Customer name (required for credit sales)
        customer_phone: Customer phone (optional)
        notes: Sale notes (optional)
        cash_amount: Cash payment amount
        bank_amount: Bank payment amount
        mobile_money_amount: Mobile money payment amount
        shift: LiquorShift instance (optional)

    Returns:
        Dict with:
            - ok: bool
            - sale_id: int (if ok)
            - message: str
            - error: str (if not ok)

    Raises:
        OutOfStockError: If insufficient stock
        ValidationError: If validation fails
    """
    from inventory.utils_barcodes import normalize_barcode

    # Normalize barcode
    barcode = normalize_barcode(barcode)
    if not barcode:
        raise ValidationError("Invalid barcode")

    # Find product by barcode
    try:
        product = MerchProduct.objects.select_for_update().get(
            business=business, kind=BusinessKind.LIQUOR, is_active=True, barcode=barcode
        )
    except MerchProduct.DoesNotExist:
        raise ValidationError(f"Product with barcode '{barcode}' not found")
    except MerchProduct.MultipleObjectsReturned:
        # If multiple products have same barcode, get first one
        product = (
            MerchProduct.objects.select_for_update()
            .filter(business=business, kind=BusinessKind.LIQUOR, is_active=True, barcode=barcode)
            .first()
        )
        if not product:
            raise ValidationError(f"Product with barcode '{barcode}' not found")

    # Determine unit if not provided (default to bottle)
    if not unit or unit not in ("bottle", "shot", "glass"):
        # Auto-detect based on category
        category = (product.category or "").lower()
        if category in ("beer", "cider"):
            unit = "bottle"
        elif category == "wine":
            unit = "glass"
        elif category in ("spirits", "whiskey"):
            unit = "shot"
        else:
            unit = "bottle"  # Default

    # Determine price if not provided
    if unit_price is None:
        if unit == "shot":
            unit_price = product.price_per_shot or Decimal("0.00")
        elif unit == "glass":
            unit_price = product.price_per_glass or Decimal("0.00")
        else:
            # For bottle, try price_per_bottle first, then fall back to selling_price
            unit_price = product.price_per_bottle or getattr(product, "selling_price", None) or Decimal("0.00")

        if unit_price == Decimal("0.00"):
            raise ValidationError(f"{product.name} does not have a price per {unit} set")
    else:
        # A price typed at the till applies to this sale. It never OVERWRITES
        # an existing catalogue price (previously a one-off shot price
        # replaced selling_price, the per-pack price used for beer/cider).
        # If the product has no price for this unit yet, the first price
        # entered becomes its default so staff are not asked again.
        unit_price = Decimal(str(unit_price))
        field = {"shot": "price_per_shot", "glass": "price_per_glass"}.get(unit, "price_per_bottle")
        fields = []
        if unit_price > 0 and not getattr(product, field, None):
            setattr(product, field, unit_price)
            fields.append(field)
            if field == "price_per_bottle" and not product.selling_price:
                product.selling_price = unit_price
                fields.append("selling_price")
        if fields:
            product.save(update_fields=fields)

    # Use the main sale creation function
    return create_liquor_sale(
        business=business,
        product_id=product.id,
        user=user,
        quantity=quantity,
        unit=unit,
        unit_price=unit_price,
        sale_type=sale_type,
        customer_name=customer_name,
        customer_phone=customer_phone,
        notes=notes,
        cash_amount=cash_amount,
        bank_amount=bank_amount,
        mobile_money_amount=mobile_money_amount,
        payment_method=payment_method,
        shift=shift,
    )
