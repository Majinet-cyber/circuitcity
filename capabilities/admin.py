from django.contrib import admin

from .models import BusinessProfile


@admin.register(BusinessProfile)
class BusinessProfileAdmin(admin.ModelAdmin):
    list_display = ("business", "updated_at", "updated_by")
    search_fields = ("business__name",)
    readonly_fields = ("created_at", "updated_at")
