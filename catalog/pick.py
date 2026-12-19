"""Add product: "Pick item -> Set prices -> Done" for the General Store.

This module answers three questions for the Add product screen:
  * which items should a department show first (`items_for`),
  * what a picked item is called once options are chosen (`compose_name`),
  * whether the business already has that exact item (`exact_match`).

Everything here reads shared reference data (catalog templates, the jersey team
library, the phone model list and the department's legacy suggestions). Browsing
creates nothing: no merchant products, prices, stock, barcodes or sales. A product
is written only by the save view, after the merchant presses Save.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db.models import Q

from inventory.retail_suggestions import devices

# --------------------------------------------------------------------------- sources
# General Store department slug -> catalog sources, as (catalog department, categories).
# `None` for categories means the whole catalog department. Explicit, one row per
# retail department, so two retail departments can share catalog sources
# (clothing-fashion and sports-fitness both reach football-jerseys).
RETAIL_SOURCES: dict[str, list[tuple[str, list[str] | None]]] = {
    "electronics": [("electronics", ["phones", "phone-accessories", "computers", "tv-audio"])],
    "clothing-fashion": [("clothing", ["tops", "bottoms", "dresses-suits", "outerwear", "traditional-fabric",
                                       "school-uniforms", "underwear-baby", "footwear"])],
    "shoes": [("clothing", ["footwear"])],
    "general-goods": [("groceries", None), ("drinks", None), ("cleaning", ["cleaning-chemicals", "cleaning-tools"])],
    "furniture": [("furniture", ["home-furniture", "office-furniture"])],
    "home-appliances": [("electronics", ["home-appliances"])],
    "hardware-tools": [("hardware", ["tools", "fasteners", "plumbing", "doors-locks", "paint", "safety-gear"]),
                       ("welding", ["welding-supplies"])],
    "building-materials": [("hardware", ["cement-blocks", "roofing", "steel-timber", "tiles-sanitary", "fasteners"])],
    "beauty-cosmetics": [("beauty", ["skin-care", "hair-products", "makeup-fragrance"])],
    "pharmacy-personal-care": [("beauty", ["skin-care"])],
    "bags-accessories": [("clothing", ["fashion-accessories"])],
    "office-stationery": [("stationery", ["printing-paper", "paper", "books-pads", "business-books", "envelopes",
                                          "writing", "desk", "school-maths", "printer-supplies"])],
    "kitchenware": [],
    "auto-accessories": [("auto-parts", ["body-accessories", "electrical-auto"])],
    "services-non-stock": [("services", None), ("electronics", ["electronics-services"]),
                           ("stationery", ["stationery-services"]), ("energy", ["energy-services"])],
    "baby-kids": [("clothing", ["underwear-baby"])],
    "agriculture-inputs": [("farming", ["seed", "fertiliser", "agrochemicals", "animal-feed-vet", "farm-tools",
                                        "irrigation"])],
    "sports-fitness": [("fitness", ["gym-equipment", "supplements"]), ("clothing", ["football-jerseys"])],
    "mobile-money-services": [],
    "motor-oils-lubricants": [("lubricants", None)],
    "vehicle-motorcycle-parts": [("auto-parts", ["filters", "brakes", "engine-parts", "cooling", "electrical-auto",
                                                 "suspension", "transmission-parts", "belts-hoses", "tyres-wheels",
                                                 "motorcycle-parts"])],
    "electrical-solar": [("energy", ["solar", "batteries-inverters", "lighting", "electrical-supplies",
                                     "generators-gas"])],
    "other-custom": [],
}

# Retail departments whose first screen leads with football jerseys.
JERSEY_DEPARTMENTS = ("clothing-fashion", "sports-fitness")
# Retail departments whose first screen leads with phone models.
PHONE_DEPARTMENTS = ("electronics",)
# Legacy suggestions that are not goods (mobile money is not a sale).
LEGACY_EXCLUDE = {"cash in", "cash out", "transaction fee", "agent float adjustment", "custom item", "jersey"}

# Lead items per department, in order: (catalog template name, preset options).
# The preset becomes part of the product's identity ("Sugar · 2 kg").
FEATURED: dict[str, list[tuple[str, dict]]] = {
    "office-stationery": [("A4 printing paper 80gsm", {"gsm": "80"}), ("Ballpoint pen", {"ink": "Blue"}),
                          ("Exercise book", {}), ("Pencil", {}), ("Ruler", {}), ("Envelope", {})],
    "general-goods": [("Sugar", {"pack": "1 kg"}), ("Sugar", {"pack": "2 kg"}), ("Rice", {"pack": "5 kg"}),
                      ("Cooking oil", {"pack": "2 litres"}), ("Maize flour", {}), ("Salt", {}),
                      ("Bread", {}), ("Bar soap", {})],
    "electronics": [("Phone charger", {"port": "Type-C"}), ("USB cable", {"type": "Type-C"}), ("Earphones", {}),
                    ("Power bank", {})],
    "shoes": [("Sneakers", {}), ("School shoes", {}), ("Sandals", {}), ("Formal shoes", {})],
    "clothing-fashion": [("Jeans", {}), ("Chitenje", {}), ("T-shirt", {}), ("Dress", {}),
                         ("School jersey / sweater", {})],
    "motor-oils-lubricants": [("Petrol engine oil", {"grade": "5W-30"}), ("Petrol engine oil", {"grade": "10W-40"}),
                              ("Diesel engine oil", {"grade": "20W-50"}), ("Brake fluid", {}), ("Coolant", {})],
    "vehicle-motorcycle-parts": [("Oil filter", {}), ("Brake pads", {}), ("Spark plug", {}),
                                 ("Motorcycle spark plug", {}), ("Air filter", {})],
    "hardware-tools": [("Hammer", {}), ("Wire nails", {}), ("Padlock", {}), ("Screwdriver", {})],
    "building-materials": [("Cement", {"size": "50 kg"}), ("Wire nails", {}), ("Roofing sheet", {}),
                           ("Cement blocks", {})],
    "electrical-solar": [("Solar panel", {}), ("Deep-cycle battery", {}), ("Inverter", {}), ("LED bulb", {}),
                         ("Solar charge controller", {})],
    "services-non-stock": [("Phone repair", {}), ("Printing", {}), ("Installation", {})],
    "sports-fitness": [("Football", {}), ("Football boots", {})],
}

# Football jersey teams that lead the team grid.
JERSEY_LEAD = ("malawi", "nyasa-big-bullets", "mighty-wanderers", "silver-strikers", "arsenal",
               "manchester-united", "liverpool", "chelsea")
JERSEY_GROUPS = {"malawi": ("malawi",), "international": ("europe_club", "africa_club"), "national": ("national",)}
JERSEY_GROUP_LABELS = [("malawi", "Malawi clubs"), ("international", "International clubs"),
                       ("national", "National teams")]
TEAM_DISPLAY = {"Malawi (Flames)": "Malawi Flames"}

# Options asked on the price screen, in priority order; up to two are shown as chips.
QUICK_KEYS = ("kit", "size", "pack", "grade", "storage", "capacity", "power", "gsm", "ink", "waist", "colour")
# Options without a fixed list that are still worth offering under "More options".
FREE_MORE_KEYS = ("season", "fits", "model", "design", "school")
SKIP_KEYS = {"warranty", "condition", "part_no", "oem", "engine", "spec", "team"}

# Catalog unit code -> RetailProduct.unit code.
UNIT_MAP = {"piece": "pcs", "kg": "kg", "litre": "litre", "metre": "m", "packet": "pack", "box": "box", "bag": "bag",
            "bottle": "bottle", "dozen": "dozen", "pair": "pair", "set": "set", "ream": "ream", "roll": "roll",
            "tin": "tin", "carton": "carton", "sheet": "sheet", "container": "container", "drum": "drum",
            "g": "g", "ml": "ml"}
SERVICE_UNITS = {"job", "hour", "session", "month", "page", "plate", "service", "day", "trip", "visit"}


def retail_unit(code: str, *, service: bool = False) -> str:
    if service or (code or "") in SERVICE_UNITS:
        return "service"
    return UNIT_MAP.get(code or "", "pcs")


@dataclass
class Item:
    key: str
    name: str
    picture: str
    kind: str = "template"  # template | team | phone | legacy | collection
    template_id: int | None = None
    preset: dict = field(default_factory=dict)
    group: str = ""
    aliases: tuple = ()
    recent: bool = False
    detail: str = ""

    def as_dict(self) -> dict:
        return {"key": self.key, "name": self.name, "picture": self.picture, "kind": self.kind,
                "template_id": self.template_id, "preset": self.preset, "group": self.group, "recent": self.recent, "detail": self.detail}


# --------------------------------------------------------------------------- helpers
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _clean_legacy(name: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*$", "", name or "").strip()


def _registry():
    from assetlib import registry

    return registry


def _picture_for_template(t) -> str:
    reg = _registry()
    if t.department == "furniture":
        return reg.matched_product_url(t.name)
    asset = reg.resolve(t.asset_id) if t.asset_id else None
    if asset is None:
        asset = reg.match_product(t.name)
    return asset.url if asset else ""


def _picture_for_name(name: str) -> str:
    reg = _registry()
    asset = reg.match_product(name)
    return asset.url if asset else ""


def source_q(retail_slug: str) -> Q | None:
    parts = None
    for dept, cats in RETAIL_SOURCES.get(retail_slug, []):
        q = Q(department=dept)
        if cats:
            q &= Q(category__slug__in=cats) | Q(category__parent__slug__in=cats)
        parts = q if parts is None else (parts | q)
    return parts


def jersey_template():
    from .models import Template

    return (Template.objects.filter(status="active", category__slug="football-jerseys", name="Football jersey")
            .select_related("category").first())


def smartphone_template():
    from .models import Template

    return (Template.objects.filter(status="active", department="electronics", name="Smartphone")
            .select_related("category").order_by("pk").first())


def team_display(name: str) -> str:
    return TEAM_DISPLAY.get(name, name)


def jersey_teams(group: str = "", q: str = "") -> list[Item]:
    from assetlib import jerseys

    t = jersey_template()
    reg = _registry()
    order = {slug: i for i, slug in enumerate(JERSEY_LEAD)}
    groups = JERSEY_GROUPS.get(group)
    words = _norm(q).split()
    out = []
    for team in sorted(jerseys.TEAMS, key=lambda x: (order.get(x.slug, 99), list(jerseys.GROUP_LABELS).index(x.group)
                                                     if x.group in jerseys.GROUP_LABELS else 9, x.name)):
        if groups and team.group not in groups:
            continue
        name = team_display(team.name)
        hay = _norm(" ".join([name, team.name, team.slug, *team.aliases]))
        if words and not all(w in hay for w in words):
            continue
        asset = reg.resolve(f"jersey-{team.slug}")
        out.append(Item(key=f"team:{team.slug}", name=name, picture=asset.url if asset else reg.url("jersey"),
                        kind="team", template_id=t.pk if t else None, preset={"team": name}, group=team.group,
                        aliases=team.aliases))
    return out


def device_models(kind: str, q: str = "", group: str = "") -> list[Item]:
    """Search every stock configuration, without collapsing storage or RAM variants."""
    from .models import Template

    t = (smartphone_template() if kind == "phone" else
         Template.objects.filter(department="electronics", status="active", name="Laptop").first())
    if not t:
        return []
    words = _norm(q).split()
    by_brand = {}
    for d in devices().values():
        if d.kind != kind or (group and d.brand != group):
            continue
        haystack = _norm(f"{kind} {t.name} {d.name} {d.ram} RAM")
        if not all(w in haystack for w in words):
            continue
        picture = _registry().match_product(d.brand)
        if not picture or picture.kind == "monogram":
            picture = _registry().resolve("smartphone" if kind == "phone" else "laptop")
        by_brand.setdefault(d.brand, []).append(Item(
            key=f"{kind}:{d.name.casefold()}", name=d.label, picture=picture.url if picture else "",
            kind=kind, template_id=t.pk, preset=d.preset, group=d.brand,
            detail=" · ".join(v for v in (d.ram and d.ram + " RAM", d.storage, d.cpu) if v),
        ))
    # Interleave brands so the first screen stays useful on small screens.
    brands = sorted(by_brand, key=lambda b: {"TECNO": 0, "itel": 1, "Samsung": 2}.get(b, 3))
    return [by_brand[b][i] for i in range(max(map(len, by_brand.values()), default=0))
            for b in brands if i < len(by_brand[b])]


def phone_models(q: str = "") -> list[Item]:
    return device_models("phone", q)


def jersey_first(business, retail_slug: str) -> bool:
    """Open the team grid straight away when the merchant chose jerseys."""
    if retail_slug not in JERSEY_DEPARTMENTS:
        return False
    try:
        acts = list(business.emj_profile.activities or [])
    except Exception:
        acts = []
    if "jerseys" in acts:
        return True
    from .models import BusinessCatalogFocus

    f = BusinessCatalogFocus.objects.filter(business=business).first()
    return bool(f and "football-jerseys" in (f.categories or []))


# --------------------------------------------------------------------------- items
def items_for(business, retail_dept, *, q: str = "", collection: str = "", group: str = "",
              offset: int = 0, limit: int = 8) -> tuple[list[dict], bool]:
    """Items for one department page. `collection` is "jerseys" or "phones" for a sub-grid."""
    from inventory.models_mixed_retail import RetailProduct, RetailProductTemplate

    from .models import Template

    limit = max(1, min(int(limit or 8), 48))
    slug = getattr(retail_dept, "slug", "") or ""
    if collection == "jerseys" and slug in JERSEY_DEPARTMENTS:
        rows = jersey_teams(group, q)
        return [r.as_dict() for r in rows[offset:offset + limit]], len(rows) > offset + limit
    if collection in ("phones", "laptops") and slug in PHONE_DEPARTMENTS:
        rows = device_models(collection[:-1], q, group)
        return [r.as_dict() for r in rows[offset:offset + limit]], len(rows) > offset + limit

    if collection:
        return [], False

    words = _norm(q).split()
    items: list[Item] = []
    seen_keys: set[str] = set()
    seen_names: set[str] = set()
    seen_presets = set()

    def add(item: Item):
        ident = (item.template_id, tuple(sorted(item.preset.items())))
        if item.template_id and ident in seen_presets:
            return  # e.g. the merchant's own "Sugar · 2 kg" replaces the lead tile
        if item.key not in seen_keys:
            seen_keys.add(item.key)
            seen_names.add(_norm(item.name))
            seen_presets.add(ident)
            items.append(item)

    # 1) This business's own products in this department (most recent first).
    if business is not None and retail_dept is not None:
        recent = (RetailProduct.objects.filter(business=business, department=retail_dept, is_active=True,
                                               catalog_template__isnull=False)
                  .select_related("catalog_template").order_by("-created_at")[:40])
        for p in recent:
            t = p.catalog_template
            preset = dict(p.variant or {})
            if words and not all(w in _norm(p.name) for w in words):
                continue
            pic = _picture_for_template(t)
            if preset.get("team"):
                pic = jersey_picture(preset["team"]) or pic
            add(Item(key=f"mine:{p.pk}", name=p.name, picture=pic, kind="template", template_id=t.pk,
                     preset=preset, recent=True))

    sq = source_q(slug)
    base = Template.objects.filter(status="active").select_related("category")
    base = base.filter(sq) if sq is not None else base.none()

    # 2) Collections that lead specific departments.
    if not words:
        if slug in JERSEY_DEPARTMENTS and jersey_template():
            add(Item(key="collection:jerseys", name="Football jerseys", picture=_registry().url("jersey"),
                     kind="collection", preset={"collection": "jerseys"}))
        if slug in PHONE_DEPARTMENTS:
            for p in phone_models()[:3]:
                add(p)
            add(Item(key="collection:phones", name="All phone models", picture=_picture_for_name("smartphone"),
                     kind="collection", preset={"collection": "phones"}))
            add(Item(key="collection:laptops", name="All laptop models", picture=_registry().url("laptop"),
                     kind="collection", preset={"collection": "laptops"}))
    else:
        if slug in JERSEY_DEPARTMENTS:
            for team in jersey_teams("", q)[:6]:
                add(team)
        if slug in PHONE_DEPARTMENTS:
            for kind in ("phone", "laptop"):
                for device in device_models(kind, q):
                    add(device)

    # 3) Featured lead items (exact template names; misses are skipped).
    if not words:
        for name, preset in FEATURED.get(slug, []):
            # Curated lead items may sit in a neighbouring catalog category (School shoes).
            t = Template.objects.filter(status="active", name__iexact=name).select_related("category").order_by("pk").first()
            if t is None:
                continue
            label = compose_name(t, preset, {})
            add(Item(key=f"tpl:{t.pk}:{_norm(' '.join(preset.values())).replace(' ', '-')}", name=label,
                     picture=_picture_for_template(t), template_id=t.pk, preset=dict(preset)))

    # 4) The rest of the department's catalog.
    qs = base
    for w in words[:6]:
        qs = qs.filter(search_text__contains=w)
    for t in qs.order_by("category__sort_order", "sort_order", "name")[:400]:
        if t.category.slug == "football-jerseys" and t.name == "Football jersey":
            continue  # reached through the team grid
        if _norm(t.name) not in seen_names:
            add(Item(key=f"tpl:{t.pk}", name=t.name, picture=_picture_for_template(t), template_id=t.pk))

    # 5) Department suggestions with no catalog equivalent (kitchenware, pharmacy...).
    if retail_dept is not None:
        known = seen_names | {_norm(n) for n in base.values_list("name", flat=True)[:600]}
        for lt in RetailProductTemplate.objects.filter(department=retail_dept, is_active=True).order_by("sort_order"):
            if slug in PHONE_DEPARTMENTS and lt.name in devices():
                continue  # Device tiles above carry serial tracking and exact specifications.
            name = _clean_legacy(lt.name)
            if not name or _norm(name) in known or name.lower() in LEGACY_EXCLUDE:
                continue
            if words and not all(w in _norm(name) for w in words):
                continue
            add(Item(key=f"legacy:{lt.pk}", name=name, picture=_picture_for_name(name), kind="legacy",
                     preset={"unit": lt.suggested_unit or "pcs"}))

    return [i.as_dict() for i in items[offset:offset + limit]], len(items) > offset + limit


def jersey_picture(team_name: str) -> str:
    from assetlib import jerseys

    reg = _registry()
    for t in jerseys.TEAMS:
        if team_display(t.name) == team_name or t.name == team_name:
            a = reg.resolve(f"jersey-{t.slug}")
            return a.url if a else ""
    return ""


# --------------------------------------------------------------------------- options + names
def options_for(t, preset: dict) -> dict:
    """{'quick': [...], 'more': [...], 'units': [...], 'default_unit': code, 'service': bool, 'serial': bool}."""
    attrs = dict(t.attributes or {}) if t is not None else {}
    preset = preset or {}
    quick, more = [], []
    for key in QUICK_KEYS:
        a = attrs.get(key)
        if not a or key in preset or key in SKIP_KEYS:
            continue
        opts = list(a.get("options") or [])
        if opts and len(opts) <= 24 and len(quick) < 2:
            quick.append({"key": key, "label": a.get("label") or key.title(), "options": opts})
    picked = {q["key"] for q in quick}
    for key, a in attrs.items():
        if key in picked or key in preset or key in SKIP_KEYS:
            continue
        opts = list(a.get("options") or [])
        if opts and len(opts) <= 40:
            more.append({"key": key, "label": a.get("label") or key.title(), "options": opts})
        elif not opts and key in FREE_MORE_KEYS:
            more.append({"key": key, "label": a.get("label") or key.title(), "options": []})
    service = bool(t is not None and t.kind == "service")
    units = []
    for u in (t.units if t is not None else []) or []:
        code = retail_unit(u.get("code", ""), service=service)
        if code not in [x["code"] for x in units]:
            units.append({"code": code, "label": u.get("label") or u.get("code", "").title()})
    default_unit = retail_unit(t.default_unit if t is not None else "piece", service=service)
    if "pack" in preset and default_unit in ("kg", "g", "litre", "ml"):
        # A pre-packed size ("Sugar · 2 kg") is sold per pack, not per kg.
        default_unit = "pack" if any(u["code"] == "pack" for u in units) else "pcs"
    return {"quick": quick, "more": more, "units": units if len(units) > 1 else [], "default_unit": default_unit,
            "service": service, "serial": bool(t is not None and t.tracking == "serial")}


NAME_SKIP = ("team", "brand", "model", "unit", "collection")


def compose_name(t, preset: dict, attrs: dict, *, custom: str = "") -> str:
    """'Arsenal · Home jersey · L', 'Arsenal jersey', 'Sugar · 2 kg', 'TECNO SPARK 40 · 128GB'.

    Values come from the preset (the tile) and the quick options, in QUICK_KEYS order.
    A value already written in the base name ("80" in "A4 printing paper 80gsm") is
    not repeated. "More options" (season, print...) stay out of the name.
    """
    preset = dict(preset or {})
    values = {k: str(v).strip() for k, v in {**preset, **(attrs or {})}.items() if v not in (None, "")}
    if custom:
        base = custom.strip()
    elif values.get("team"):
        kit = values.pop("kit", "")
        base = f"{values['team']} · {kit} jersey" if kit else f"{values['team']} jersey"
    elif values.get("model"):
        base = f"{values.get('brand', '')} {values['model']}".strip()
    else:
        base = t.name if t is not None else ""
    parts = [base]
    named = [k for k in QUICK_KEYS if k in values] + sorted(k for k in values if k not in QUICK_KEYS)
    for k in named:
        if k in NAME_SKIP or k not in values:
            continue
        v = values[k]
        have = _norm(" ".join(parts)).split()
        want = _norm(v).split()
        if want and all(w in have or (w.isdigit() and any(h.startswith(w) for h in have)) for w in want):
            continue  # already in the name, e.g. "80" in "80gsm" (but "L" is not in "Liverpool")
        parts.append(v)
    return " · ".join(p for p in parts if p)[:255]


def variant_of(preset: dict, attrs: dict) -> dict:
    v = {k: str(val).strip() for k, val in {**(preset or {}), **(attrs or {})}.items()
         if val not in (None, "") and k not in ("collection", "unit")}
    return dict(sorted(v.items()))


def exact_match(business, template_id, variant: dict, name: str = ""):
    """The business's existing product for this exact item and options, if any."""
    from inventory.models_mixed_retail import RetailProduct

    qs = RetailProduct.objects.filter(business=business, is_active=True)
    if template_id:
        for p in qs.filter(catalog_template_id=template_id):
            if (p.variant or {}) == variant:
                return p
        return None
    if name:
        return qs.filter(catalog_template__isnull=True, name__iexact=name.strip()).first()
    return None
