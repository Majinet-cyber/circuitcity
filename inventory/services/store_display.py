"""Read-only receipt breakdowns for the shared store dashboard and sales history."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Exists, OuterRef, Sum, Value
from django.db.models.functions import Concat

from inventory.models_mixed_retail import RetailPaymentMethod
from inventory.services.mixed_retail import METHOD_TO_SALE
from wallet.models import SalePayment

_PREFIX = "retail:receipt:"


def _payments(business):
    return SalePayment.objects.filter(business=business, is_reversed=False)


def payment_mix(business, sales, revenue):
    """Count allocations once per live receipt, even for a multi-line cart.

    Use the sales period, not the posting date. Older sales have only a method on
    the sale line. Keep those visible without double-counting allocated receipts.
    """
    payments = _payments(business)
    refs = sales.exclude(receipt_ref="").annotate(ref=Concat(Value(_PREFIX), "receipt_ref")).values("ref")
    totals = defaultdict(Decimal)
    for row in payments.filter(reference__in=refs).values("method").annotate(total=Sum("amount")):
        totals[METHOD_TO_SALE[row["method"]]] += row["total"]

    booked = payments.filter(reference=Concat(Value(_PREFIX), OuterRef("receipt_ref")))
    legacy = sales.filter(~Exists(booked))
    for row in legacy.values("payment_method").annotate(total=Sum("total_amount")):
        totals[row["payment_method"]] += row["total"]

    labels = dict(RetailPaymentMethod.choices)
    return [
        {"method": key, "label": labels.get(key, key.replace("_", " ").title()), "total": amount,
         "share": round(amount * 100 / revenue) if revenue else 0}
        for key, amount in sorted(totals.items(), key=lambda item: -item[1])
    ]


def show_receipt_methods(business, sales):
    """Label each visible line with its receipt's methods, without repeating receipt totals."""
    refs = {_PREFIX + sale.receipt_ref for sale in sales if sale.receipt_ref}
    methods = defaultdict(list)
    for payment in _payments(business).filter(reference__in=refs).only("method", "reference"):
        methods[payment.reference].append((payment.method, payment.get_method_display()))
    for sale in sales:
        sale.receipt_methods = methods.get(_PREFIX + sale.receipt_ref) or [
            (sale.payment_method, sale.get_payment_method_display())
        ]
