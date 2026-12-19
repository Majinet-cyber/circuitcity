"""Merchant-uploaded pictures (their own logo, product photos, kit designs).

Additive table. Files are cleaned by assetlib.sanitize before they are stored.
"""
from django.conf import settings
from django.db import models


def _upload_to(instance, filename):
    return f"merchant_assets/{instance.business_id}/{filename}"


class MerchantAsset(models.Model):
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="merchant_assets")
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=40, default="product", blank=True)
    file = models.FileField(upload_to=_upload_to, max_length=255)
    content_type = models.CharField(max_length=40, default="image/webp")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["business", "is_active"], name="assetlib_biz_active_idx")]

    def __str__(self):
        return self.name
