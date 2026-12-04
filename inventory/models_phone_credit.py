"""
Phones: credit given to dealers (the shop acting as a supplier).

A dealer takes phones now and pays later. Every phone is a normal Sale (so
stock, IMEI history and profit stay correct); the money is a receivable until
the dealer pays. Payments are posted to Cash & Bank when received.

If a phone on credit is rolled back (returned), it drops out of what the dealer
owes automatically, because the amount owed is worked out from the sales that
are still active.
"""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone

__all__ = ["PhoneCredit", "PhoneCreditLine", "PhoneCreditPayment"]


class PhoneCredit(models.Model):
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="phone_credits")
    dealer_name = models.CharField(max_length=120, db_index=True)
    dealer_phone = models.CharField(max_length=30, blank=True, default="")
    dealer_shop = models.CharField(max_length=120, blank=True, default="", help_text="Shop or market")
    due_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="phone_credits_given"
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["business", "-created_at"])]

    def __str__(self):
        return f"{self.dealer_name} · {self.pk}"

    # --- money (always worked out, never stored, so it cannot drift) ---
    @property
    def total(self) -> Decimal:
        return self.lines.filter(sale__is_rolled_back=False).aggregate(t=Sum("price"))["t"] or Decimal("0.00")

    @property
    def paid(self) -> Decimal:
        return self.payments.filter(is_reversed=False).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")

    @property
    def balance(self) -> Decimal:
        return max(self.total - self.paid, Decimal("0.00"))

    @property
    def phones_count(self) -> int:
        return self.lines.filter(sale__is_rolled_back=False).count()

    @property
    def is_settled(self) -> bool:
        return self.total > 0 and self.balance <= 0

    @property
    def is_overdue(self) -> bool:
        return bool(self.due_date and self.due_date < timezone.localdate() and self.balance > 0)


class PhoneCreditLine(models.Model):
    credit = models.ForeignKey(PhoneCredit, on_delete=models.CASCADE, related_name="lines")
    sale = models.OneToOneField("sales.Sale", on_delete=models.PROTECT, related_name="phone_credit_line")
    item = models.ForeignKey("inventory.InventoryItem", on_delete=models.PROTECT, related_name="phone_credit_lines")
    price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])

    class Meta:
        ordering = ["pk"]


class PhoneCreditPayment(models.Model):
    METHODS = [("cash", "Cash"), ("bank", "Bank"), ("airtel_money", "Airtel Money"), ("mpamba", "TNM Mpamba")]

    credit = models.ForeignKey(PhoneCredit, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField(max_length=20, choices=METHODS, default="cash")
    reference = models.CharField(max_length=100, blank=True, default="")
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="phone_credit_payments"
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    is_reversed = models.BooleanField(default=False)
    reversed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
