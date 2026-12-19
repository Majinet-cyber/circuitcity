"""
BusinessProfile: what a merchant has told us about their business, plus the
capabilities they switched on or off.

Optional by design. A business without a profile is described entirely by its
legacy ``business_kind`` and section flags (see resolver.derived_activities), so
every business that existed before 2.0 keeps working with no data migration.

The profile never stores stock, prices or money. Changing it never changes
records; it only changes which tools are offered.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models


class BusinessProfile(models.Model):
    business = models.OneToOneField(
        "tenants.Business",
        on_delete=models.CASCADE,
        related_name="emj_profile",
    )
    description = models.TextField(
        blank=True, default="",
        help_text="The merchant's own words for what the business does.",
    )
    # Activity keys from capabilities.registry.ACTIVITIES, primary first.
    activities = models.JSONField(default=list, blank=True)
    # Free-text offerings for things the registry doesn't know ("Other").
    custom_offerings = models.JSONField(default=list, blank=True)
    revenue_models = models.JSONField(default=list, blank=True)
    # {capability_key: bool}. Only explicit merchant choices are stored, so
    # improving the defaults later still reaches merchants who never touched a switch.
    capability_overrides = models.JSONField(default=dict, blank=True)
    # {"product": "Item", "customer": "Client", ...}; empty = defaults.
    terminology = models.JSONField(default=dict, blank=True)
    registry_version = models.PositiveSmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        verbose_name = "business profile"

    def __str__(self) -> str:
        return f"Profile for business {self.business_id}"
