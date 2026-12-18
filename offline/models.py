"""Shared offline synchronisation records (one engine for every vertical).

SyncOperation is the server-side idempotency ledger: (business, client_op_id) is
unique, so a retried, duplicated or replayed operation is applied at most once and
always gets the same acknowledgement back. Conflicts are stored with their original
payload and never discarded; a manager resolves them (retry or dismiss with reason).
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class OfflineDevice(models.Model):
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="offline_devices")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="offline_devices")
    device_id = models.CharField(max_length=64)
    label = models.CharField(max_length=120, blank=True)
    app_version = models.CharField(max_length=40, blank=True)
    first_seen = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    # Last *reported* by the device; HQ cannot know a disconnected device's live state.
    reported_pending = models.PositiveIntegerField(default=0)
    reported_failed = models.PositiveIntegerField(default=0)
    reported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "user", "device_id"], name="offline_device_unique")]
        indexes = [models.Index(fields=["business", "last_seen"])]

    def __str__(self):
        return f"{self.business_id}:{self.user_id}:{self.device_id}"


class SyncOperation(models.Model):
    APPLIED, CONFLICT, REJECTED, DISMISSED = "applied", "conflict", "rejected", "dismissed"
    STATUS_CHOICES = [(APPLIED, "Applied"), (CONFLICT, "Needs attention"), (REJECTED, "Rejected"),
                      (DISMISSED, "Dismissed")]

    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="sync_operations")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                             related_name="sync_operations")
    device = models.ForeignKey(OfflineDevice, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="operations")
    client_op_id = models.CharField(max_length=64)
    op_type = models.CharField(max_length=40)
    payload = models.JSONField(default=dict)
    client_created_at = models.DateTimeField(null=True, blank=True)
    made_offline = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, db_index=True)
    error_code = models.CharField(max_length=40, blank=True)
    message = models.CharField(max_length=500, blank=True)
    server_ref = models.CharField(max_length=80, blank=True)
    result = models.JSONField(default=dict, blank=True)
    attempts = models.PositiveIntegerField(default=1)
    received_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    resolution_note = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "client_op_id"], name="sync_op_unique_per_business")]
        indexes = [models.Index(fields=["business", "status"])]
        ordering = ["-received_at"]

    def ack(self, duplicate: bool = False) -> dict:
        return {"id": self.client_op_id, "status": self.status, "server_ref": self.server_ref,
                "message": self.message, "code": self.error_code, "duplicate": duplicate}
