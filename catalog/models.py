"""Emajinet universal catalog: shared, global knowledge of what businesses trade.

Global (not tenant-scoped) reference data:
    Department -> Category (tree) -> Template (a product or service a merchant can pick)
    Brand (with aliases, linked to departments)
Vehicles reuse the existing global inventory.CarMake / CarModel tables.

Per-business data, all optional and additive:
    BusinessCatalogFocus  what this merchant deals in (departments, categories, brands, vehicle makes)
    TemplateUse           which templates this merchant actually uses (frequent / recent first)
    CatalogContribution   a missing product, brand or vehicle suggested by a merchant, reviewed at HQ

Templates never carry stock, prices or barcodes (constitution #16). The merchant's own
products, quantities and prices stay in their existing tables; a template only fills
in name, attributes, unit and picture.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.text import slugify

STATUS_CHOICES = (("active", "Active"), ("archived", "Archived"))
REVIEW_CHOICES = (("seed", "Seeded, not yet reviewed"), ("reviewed", "Reviewed by HQ"), ("merchant", "From a merchant"))


def _search_text(*parts) -> str:
    out = []
    for p in parts:
        if isinstance(p, (list, tuple)):
            out.extend(str(x) for x in p)
        elif p:
            out.append(str(p))
    return " ".join(out).lower()[:2000]


class Category(models.Model):
    """A node in the catalog tree. Top-level nodes (parent=None) are departments."""

    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    department = models.SlugField(max_length=80, db_index=True, help_text="Top-level department slug (denormalised)")
    aliases = models.JSONField(default=list, blank=True)
    asset_id = models.CharField(max_length=80, blank=True, default="", help_text="assetlib registry id")
    sort_order = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active", db_index=True)
    source = models.CharField(max_length=200, blank=True, default="")
    seed_version = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("sort_order", "name")
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name

    @property
    def is_department(self) -> bool:
        return self.parent_id is None


class Brand(models.Model):
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    aliases = models.JSONField(default=list, blank=True)
    departments = models.JSONField(default=list, blank=True, help_text="Department slugs this brand appears in")
    asset_id = models.CharField(max_length=80, blank=True, default="")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active", db_index=True)
    source = models.CharField(max_length=200, blank=True, default="")
    seed_version = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


class Template(models.Model):
    """A product or service template. Attributes and units are suggestions the merchant can change."""

    KIND_CHOICES = (("product", "Product"), ("service", "Service"))
    TRACKING_CHOICES = (("quantity", "Counted"), ("serial", "One by one (serial / IMEI / VIN)"),
                        ("measured", "Measured (litres, kg, metres)"), ("none", "Not stocked (service)"))

    slug = models.SlugField(max_length=160, unique=True)
    name = models.CharField(max_length=200)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="templates")
    department = models.SlugField(max_length=80, db_index=True)
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.PROTECT, related_name="templates")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="product", db_index=True)
    tracking = models.CharField(max_length=10, choices=TRACKING_CHOICES, default="quantity")
    aliases = models.JSONField(default=list, blank=True)
    attributes = models.JSONField(default=dict, blank=True,
                                  help_text='{"size": {"label": "Paper size", "options": ["A4", "A3"]}}')
    units = models.JSONField(default=list, blank=True,
                             help_text='[{"code": "ream", "label": "Ream", "contains": 500, "of": "sheet"}]')
    default_unit = models.CharField(max_length=20, default="piece")
    asset_id = models.CharField(max_length=80, blank=True, default="")
    review = models.CharField(max_length=10, choices=REVIEW_CHOICES, default="seed")
    source = models.CharField(max_length=200, blank=True, default="")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active", db_index=True)
    sort_order = models.PositiveIntegerField(default=0)
    seed_version = models.PositiveIntegerField(default=0)
    search_text = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "name")
        indexes = [models.Index(fields=["department", "status"], name="catalog_tpl_dept_idx"),
                   models.Index(fields=["category", "status"], name="catalog_tpl_cat_idx")]

    def __str__(self):
        return self.name

    def refresh_search_text(self):
        self.search_text = _search_text(self.name, self.aliases, self.category.name if self.category_id else "",
                                         self.brand.name if self.brand_id else "",
                                         [o for a in (self.attributes or {}).values() for o in a.get("options", [])][:60])

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:160]
        if self.category_id and not self.department:
            self.department = self.category.department
        self.refresh_search_text()
        super().save(*args, **kwargs)


class BusinessCatalogFocus(models.Model):
    """What a merchant deals in. Empty lists mean "no preference" (everything stays available)."""

    business = models.OneToOneField("tenants.Business", on_delete=models.CASCADE, related_name="catalog_focus")
    departments = models.JSONField(default=list, blank=True)
    categories = models.JSONField(default=list, blank=True)
    brands = models.JSONField(default=list, blank=True)
    vehicle_makes = models.JSONField(default=list, blank=True, help_text="CarMake slugs")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Catalog focus for {self.business_id}"


class TemplateUse(models.Model):
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="+")
    template = models.ForeignKey(Template, on_delete=models.CASCADE, related_name="uses")
    count = models.PositiveIntegerField(default=0)
    last_used = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "template"], name="catalog_use_uniq")]
        indexes = [models.Index(fields=["business", "-last_used"], name="catalog_use_recent_idx")]


class CatalogContribution(models.Model):
    """A merchant's missing product / brand / vehicle model, for HQ review. Never auto-published."""

    KIND_CHOICES = (("product", "Product"), ("service", "Service"), ("brand", "Brand"), ("vehicle", "Vehicle model"))
    STATUS = (("pending", "Pending"), ("approved", "Approved"), ("rejected", "Rejected"))

    business = models.ForeignKey("tenants.Business", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="product")
    name = models.CharField(max_length=200)
    department = models.SlugField(max_length=80, blank=True, default="")
    details = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="pending", db_index=True)
    review_note = models.CharField(max_length=300, blank=True, default="")
    created_template = models.ForeignKey(Template, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.kind}: {self.name}"
