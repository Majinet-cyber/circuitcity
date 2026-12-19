"""Stock receiving: one auditable record per delivery, shared by every inventory vertical.

A merchant receives goods (from a supplier, on a date, against an invoice, at a store); each line says
what came in, how many, and what it cost. The record is written in the same transaction as the stock
changes it causes (through each vertical's own stock-in service), so there is never stock without a
receipt or a receipt without stock. `client_key` makes a retried or double-tapped save a no-op.

Stock purchases are not cost of goods sold (CLAUDE.md 14): `total_cost` is what was paid for stock;
COGS is recorded only when items are sold.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class StockReceipt(models.Model):
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="stock_receipts",
                                 db_index=True)
    location = models.ForeignKey("inventory.Location", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="stock_receipts")
    vertical = models.CharField(max_length=30, db_index=True, help_text="Adapter that applied the stock, e.g. clothing")
    supplier_name = models.CharField(max_length=150, blank=True, default="")
    supplier_phone = models.CharField(max_length=30, blank=True, default="")
    invoice_ref = models.CharField(max_length=80, blank=True, default="", help_text="Supplier's invoice / delivery note")
    received_on = models.DateField(default=timezone.localdate, db_index=True)
    notes = models.TextField(blank=True, default="")
    goods_cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"),
                                     help_text="Sum of lines with a known cost")
    extra_costs = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"),
                                      validators=[MinValueValidator(Decimal("0"))],
                                      help_text="Transport, duty, handling paid for this delivery")
    uncosted_lines = models.PositiveIntegerField(default=0, help_text="Lines received without a known cost")
    total_units = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal("0"))
    client_key = models.CharField(max_length=64, blank=True, default="",
                                  help_text="Set by the page; the same key never saves twice")
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="stock_receipts")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_on", "-created_at"]
        indexes = [models.Index(fields=["business", "-received_on"])]
        constraints = [
            models.UniqueConstraint(fields=["business", "client_key"], condition=~models.Q(client_key=""),
                                    name="stock_receipt_unique_client_key"),
        ]

    @property
    def total_cost(self) -> Decimal:
        return (self.goods_cost or Decimal("0")) + (self.extra_costs or Decimal("0"))

    def __str__(self):
        return f"Receipt {self.pk} · {self.supplier_name or 'no supplier'} · {self.received_on}"


class StockReceiptLine(models.Model):
    receipt = models.ForeignKey(StockReceipt, on_delete=models.CASCADE, related_name="lines")
    product_label = models.CharField(max_length=200, help_text="What came in, as shown to the merchant")
    product_ref = models.CharField(max_length=60, blank=True, default="",
                                   help_text="Adapter reference, e.g. merch:12 or merch:12/variant:40")
    variant_label = models.CharField(max_length=120, blank=True, default="")
    quantity = models.DecimalField(max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))])
    unit = models.CharField(max_length=20, blank=True, default="unit")
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                    help_text="Blank = cost unknown (never treated as zero)")
    barcode = models.CharField(max_length=64, blank=True, default="")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["receipt", "position"]

    @property
    def line_cost(self):
        return None if self.unit_cost is None else (self.quantity * self.unit_cost).quantize(Decimal("0.01"))

    def __str__(self):
        return f"{self.quantity} × {self.product_label}"
