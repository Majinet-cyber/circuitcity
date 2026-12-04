"""
Liquor stock ledger.

LiquorStockBalance  - current stock of one product at one location.
LiquorStockMovement - append-only record of every change to that balance
                      (receipts, sales, reversals, container openings,
                      spillage, breakage, corrections, transfers), with the
                      cost value of the movement. Balances can always be
                      reconciled against the sum of movements.

Only inventory.services.liquor_stock writes these tables.
"""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

User = settings.AUTH_USER_MODEL


class LiquorStockBalance(models.Model):
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="liquor_stock_balances")
    product = models.ForeignKey("inventory.MerchProduct", on_delete=models.CASCADE, related_name="liquor_balances")
    location = models.ForeignKey(
        "inventory.Location", null=True, blank=True, on_delete=models.PROTECT, related_name="liquor_balances"
    )
    # COUNTED products (beer, cider, other): bottles.
    # POURED products (spirits, whisky, wine): unopened (sealed) bottles/casks.
    units = models.IntegerField(default=0)
    # POURED products only: millilitres remaining in opened containers.
    open_ml = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "location"], name="uniq_liquor_balance_product_location"),
            models.UniqueConstraint(
                fields=["product"], condition=models.Q(location__isnull=True), name="uniq_liquor_balance_product_noloc"
            ),
            models.CheckConstraint(condition=models.Q(units__gte=0), name="liquor_balance_units_nonneg"),
            models.CheckConstraint(condition=models.Q(open_ml__gte=0), name="liquor_balance_open_ml_nonneg"),
        ]
        indexes = [models.Index(fields=["business", "product"])]

    def __str__(self):
        return f"{self.product_id}@{self.location_id}: {self.units} units + {self.open_ml} ml"


class LiquorStockMovement(models.Model):
    RECEIPT = "receipt"
    SALE = "sale"
    SALE_REVERSAL = "sale_reversal"
    OPEN_CONTAINER = "open_container"
    ADJUSTMENT = "adjustment"
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"
    OPENING_BALANCE = "opening_balance"
    TYPES = [
        (RECEIPT, "Stock received"),
        (SALE, "Sale"),
        (SALE_REVERSAL, "Sale reversed"),
        (OPEN_CONTAINER, "Container opened"),
        (ADJUSTMENT, "Adjustment"),
        (TRANSFER_OUT, "Assigned to staff"),
        (TRANSFER_IN, "Returned from staff"),
        (OPENING_BALANCE, "Opening balance (migration)"),
    ]

    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="liquor_stock_movements")
    product = models.ForeignKey("inventory.MerchProduct", on_delete=models.CASCADE, related_name="liquor_movements")
    location = models.ForeignKey(
        "inventory.Location", null=True, blank=True, on_delete=models.SET_NULL, related_name="liquor_movements"
    )
    movement_type = models.CharField(max_length=20, choices=TYPES, db_index=True)
    reason = models.CharField(max_length=30, blank=True, default="")
    # Transaction as entered (e.g. 2 crates, 3 shots)
    unit = models.CharField(max_length=10, blank=True, default="")
    quantity = models.IntegerField(default=0)
    # Effect on the balance
    units_delta = models.IntegerField(default=0)
    ml_delta = models.IntegerField(default=0)
    # Cost value of the movement (positive = stock value added)
    value = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    sale = models.ForeignKey(
        "inventory.LiquorSale", null=True, blank=True, on_delete=models.SET_NULL, related_name="stock_movements"
    )
    notes = models.CharField(max_length=255, blank=True, default="")
    # Receipts recorded together as one delivery share this reference ("Repeat last delivery").
    delivery_ref = models.CharField(max_length=32, blank=True, default="", db_index=True)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["business", "-created_at"]),
            models.Index(fields=["product", "-created_at"]),
            models.Index(fields=["business", "movement_type", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.movement_type} {self.product_id}: {self.units_delta:+d} units {self.ml_delta:+d} ml"
