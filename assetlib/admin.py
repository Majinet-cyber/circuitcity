from django.contrib import admin

from .models import MerchantAsset


@admin.register(MerchantAsset)
class MerchantAssetAdmin(admin.ModelAdmin):
    list_display = ("name", "business", "category", "content_type", "created_at", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("name",)
    raw_id_fields = ("business", "uploaded_by")
