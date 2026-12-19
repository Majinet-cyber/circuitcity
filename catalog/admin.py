"""HQ catalog administration (Django admin): add / edit / archive entries, manage aliases,
attach pictures (assetlib ids), review merchant suggestions, export JSON.
Import with `manage.py catalog_import file.json`; export with `manage.py catalog_export`."""
import json

from django.contrib import admin, messages
from django.http import HttpResponse

from .models import Brand, BusinessCatalogFocus, CatalogContribution, Category, Template, TemplateUse


def _archive(modeladmin, request, qs):
    n = qs.update(status="archived")
    messages.success(request, f"Archived {n}. Merchants' own products are unaffected.")


def _restore(modeladmin, request, qs):
    qs.update(status="active")


def _mark_reviewed(modeladmin, request, qs):
    qs.update(review="reviewed")


def _export(modeladmin, request, qs):
    from .export import template_rows

    resp = HttpResponse(json.dumps(template_rows(qs), indent=1, ensure_ascii=False), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="catalog-templates.json"'
    return resp


_archive.short_description = "Archive (hide from merchants, keep history)"
_restore.short_description = "Restore to active"
_mark_reviewed.short_description = "Mark as reviewed by HQ (seed updates will no longer overwrite)"
_export.short_description = "Export selected as JSON"


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "parent", "department", "asset_id", "status")
    list_filter = ("department", "status")
    search_fields = ("name", "slug")
    actions = [_archive, _restore]


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "status")
    list_filter = ("status",)
    search_fields = ("name", "slug")
    actions = [_archive, _restore]


@admin.register(Template)
class TemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "brand", "kind", "default_unit", "review", "status")
    list_filter = ("department", "kind", "review", "status")
    search_fields = ("name", "slug", "search_text")
    raw_id_fields = ("category", "brand")
    readonly_fields = ("search_text", "updated_at", "seed_version")
    actions = [_archive, _restore, _mark_reviewed, _export]


@admin.register(CatalogContribution)
class ContributionAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "department", "business", "status", "created_at")
    list_filter = ("status", "kind")
    search_fields = ("name",)
    raw_id_fields = ("business", "submitted_by", "created_template")
    actions = ["approve", "reject"]

    @admin.action(description="Approve (then add the template / brand / model in the catalog)")
    def approve(self, request, qs):
        qs.update(status="approved")

    @admin.action(description="Reject")
    def reject(self, request, qs):
        qs.update(status="rejected")


admin.site.register(BusinessCatalogFocus)
admin.site.register(TemplateUse)
