"""Catalog lookups for every workflow (stock-in, product creation, sales, quotes, marketplace).

What a merchant sees first, in order:
  1. templates they have used before (most frequent / recent),
  2. templates in their focus (chosen departments / categories / brands, or derived
     from their business type and Make It Yours activities),
  3. everything else, only when they search or open "Browse all".
Pages request small pages of results; the full catalog is never sent to the browser.
"""
from __future__ import annotations

from django.db.models import Case, IntegerField, Q, Value, When

from .models import Brand, BusinessCatalogFocus, Category, Template, TemplateUse

KIND_DEPARTMENTS = {
    "phones": ["electronics"], "liquor": ["drinks"], "grocery": ["groceries"], "pharmacy": ["beauty"],
    "clothing": ["clothing"], "gym": ["fitness"], "hardware": ["hardware", "auto-parts", "lubricants", "welding"],
    "cement": ["hardware"], "farm": ["farming"], "welding": ["welding", "hardware"], "car_hire": ["services"],
    "car_dealer": ["auto-parts", "lubricants"], "energy": ["energy"], "mobile_money": ["electronics"],
    "mixed_retail": ["groceries", "stationery", "electronics", "clothing", "hardware"],
    "consultancy": ["services"], "butchery": ["butchery", "groceries"],
}
ACTIVITY_FOCUS = {  # activity -> (departments, categories)
    "liquor": (["drinks"], []), "phones_electronics": (["electronics"], []), "clothing": (["clothing"], []),
    "jerseys": ([], ["football-jerseys", "footwear", "fashion-accessories"]), "shoes": ([], ["footwear"]),
    "groceries": (["groceries"], []), "pharmacy": (["beauty"], []), "beauty_products": (["beauty"], []),
    "hardware": (["hardware"], []), "building_materials": (["hardware"], []), "electrical": (["energy"], []),
    "motor_oils": (["lubricants"], []), "auto_spares": (["auto-parts"], []),
    "moto_spares": ([], ["motorcycle-parts"]), "furniture": (["furniture"], []), "stationery": (["stationery"], []),
    "bakery": (["food-service"], []), "butchery": (["butchery"], []), "hair_beauty": (["beauty"], []),
    "consultancy": (["services"], []), "repairs": (["services"], ["electronics-services"]),
    "energy": (["energy"], []), "welding": (["welding"], []), "car_dealer": (["auto-parts"], []),
    "car_hire": (["services"], []), "gym": (["fitness"], []), "farm": (["farming"], []),
    "general_retail": (["groceries"], []),
}


def effective_focus(business) -> dict:
    """{'departments': [...], 'categories': [...], 'brands': [...], 'vehicle_makes': [...], 'explicit': bool}."""
    f = None
    if business is not None and getattr(business, "pk", None):
        f = BusinessCatalogFocus.objects.filter(business=business).first()
    if f and (f.departments or f.categories or f.brands or f.vehicle_makes):
        return {"departments": f.departments, "categories": f.categories, "brands": f.brands,
                "vehicle_makes": f.vehicle_makes, "explicit": True}
    depts, cats = list(KIND_DEPARTMENTS.get(getattr(business, "business_kind", "") or "", [])), []
    try:
        profile = business.emj_profile
        acts = list(profile.activities or [])
    except Exception:
        acts = []
    if acts:
        depts, cats = [], []
        for a in acts:
            d, c = ACTIVITY_FOCUS.get(a, ([], []))
            depts += [x for x in d if x not in depts]
            cats += [x for x in c if x not in cats]
    return {"departments": depts, "categories": cats, "brands": [], "vehicle_makes": [], "explicit": False}


def _focus_q(focus):
    """Q for templates in focus, or None when the business has no focus."""
    parts = []
    if focus["departments"]:
        parts.append(Q(department__in=focus["departments"]))
    if focus["categories"]:
        parts.append(Q(category__slug__in=focus["categories"]) | Q(category__parent__slug__in=focus["categories"]))
    if focus["brands"]:
        parts.append(Q(brand__slug__in=focus["brands"]))
    q = None
    for p in parts:
        q = p if q is None else (q | p)
    return q


def search(business=None, q: str = "", *, department: str = "", category: str = "", scope: str = "mine",
           kind: str = "", limit: int = 30, offset: int = 0):
    """Return (templates, has_more). scope='mine' stays within focus unless a search finds nothing there."""
    limit = max(1, min(int(limit or 30), 60))
    qs = Template.objects.filter(status="active").select_related("category", "brand")
    if department:
        qs = qs.filter(department=department)
    if category:
        qs = qs.filter(Q(category__slug=category) | Q(category__parent__slug=category))
    if kind in ("product", "service"):
        qs = qs.filter(kind=kind)
    words = [w for w in (q or "").lower().split() if w][:6]
    for w in words:
        qs = qs.filter(search_text__contains=w)
    focus = effective_focus(business)
    fq = _focus_q(focus)
    used_ids = []
    if business is not None and getattr(business, "pk", None):
        used_ids = list(TemplateUse.objects.filter(business=business).order_by("-count", "-last_used")
                        .values_list("template_id", flat=True)[:200])
    mine_q = fq
    if used_ids:
        mine_q = Q(pk__in=used_ids) if mine_q is None else (mine_q | Q(pk__in=used_ids))
    if scope == "mine" and not department and not category and mine_q is not None:
        mine = qs.filter(mine_q)
        if not words or mine.exists():
            qs = mine
    whens = []
    if used_ids:
        whens.append(When(pk__in=used_ids, then=Value(0)))
    if fq is not None:
        whens.append(When(fq, then=Value(1)))
    qs = qs.annotate(_rank=Case(*whens, default=Value(2), output_field=IntegerField()) if whens
                     else Value(2, output_field=IntegerField()))
    if words:
        qs = qs.annotate(_exact=Case(When(name__istartswith=words[0], then=Value(0)), default=Value(1),
                                     output_field=IntegerField())).order_by("_rank", "_exact", "name")
    else:
        qs = qs.order_by("_rank", "department", "category__sort_order", "sort_order", "name")
    rows = list(qs[offset:offset + limit + 1])
    return rows[:limit], len(rows) > limit


def record_use(business, template) -> None:
    if business is None or template is None:
        return
    from django.db.models import F

    obj, created = TemplateUse.objects.get_or_create(business=business, template=template, defaults={"count": 1})
    if not created:
        TemplateUse.objects.filter(pk=obj.pk).update(count=F("count") + 1)
        obj.save(update_fields=["last_used"])


def payload(t: Template) -> dict:
    from assetlib import registry

    asset = registry.resolve(t.asset_id) if t.asset_id else None
    if asset is None:
        asset = registry.match_product(t.name)
    path = [t.category.parent.name, t.category.name] if t.category.parent_id else [t.category.name]
    return {
        "id": t.pk, "slug": t.slug, "name": t.name, "kind": t.kind, "tracking": t.tracking,
        "department": t.department, "category": t.category.slug, "path": path,
        "brand": t.brand.name if t.brand_id else "", "attributes": t.attributes, "units": t.units,
        "default_unit": t.default_unit, "picture": asset.url if asset else registry.url(""),
        "review": t.review,
    }


def departments():
    return list(Category.objects.filter(parent__isnull=True, status="active").order_by("sort_order"))


def brands_for(department: str = "", q: str = "", limit: int = 50):
    qs = Brand.objects.filter(status="active")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(slug__icontains=q))
    rows = [b for b in qs.order_by("name")[:500] if not department or department in (b.departments or [])]
    return rows[:limit]


# ------------------------------------------------------------------ vehicles (shared library)
def vehicle_makes(business=None, q: str = ""):
    from inventory.models_car_dealer import CarMake

    focus = effective_focus(business) if business is not None else {"vehicle_makes": []}
    qs = CarMake.objects.all()
    if q:
        qs = qs.filter(name__icontains=q)
    chosen = set(focus.get("vehicle_makes") or [])
    rows = list(qs.order_by("-is_popular", "sort_order", "name"))
    return sorted(rows, key=lambda m: (m.slug not in chosen,))


def vehicle_models(make_id: int, q: str = ""):
    from inventory.models_car_dealer import CarModel

    rows = list(CarModel.objects.filter(make_id=make_id).order_by("sort_order", "name"))
    if q:
        ql = q.lower()
        rows = [m for m in rows if ql in m.name.lower() or any(ql in a.lower() for a in (m.aliases or []))]
    return rows


def find_vehicle(text: str):
    """'Honda Jazz 2012' -> (CarMake, CarModel) using names and aliases, or (None, None)."""
    from inventory.models_car_dealer import CarMake, CarModel

    t = f" {(text or '').lower()} "
    for make in CarMake.objects.all():
        if f" {make.name.lower()} " not in t and f" {make.slug} " not in t:
            continue
        best = None
        for m in CarModel.objects.filter(make=make):
            for key in [m.name, *(m.aliases or [])]:
                k = key.lower()
                if f" {k} " in t and (best is None or len(k) > best[1]):
                    best = (m, len(k))
        return make, best[0] if best else None
    return None, None
