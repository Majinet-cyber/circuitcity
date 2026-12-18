"""Idempotent, versioned catalog seeding.

Rules (constitution #16, #18):
- Only global reference tables are written (catalog_*, inventory_carmake/carmodel).
  No merchant products, stock, prices or sales are touched.
- New entries are created. Existing *seed* entries from an older SEED_VERSION are
  refreshed. Entries reviewed at HQ, added by merchants, or archived are never changed.
- Nothing is ever deleted. Retire data by archiving it.
- Vehicle models are matched on name and aliases so regional names don't duplicate
  a model already in the table; missing aliases and blank body types are filled in.

Works with historical models (data migrations) via `get_model`.
"""
from __future__ import annotations

from django.utils.text import slugify

SEED_VERSION = 1


def _packs():
    from .data import autoparts, lubricants, retail, stationery, trade

    out = []
    for mod in (stationery, lubricants, autoparts):
        out.append({k: getattr(mod, k) for k in ("DEPARTMENT", "CATEGORIES", "BRANDS", "TEMPLATES")})
    out.extend(retail.PACKS)
    out.extend(trade.PACKS)
    # Generic additions merged into their departments (copies; module data is never mutated).
    from .data import expansion

    merged = []
    for p in out:
        slug = p["DEPARTMENT"]["slug"]
        merged.append(dict(p, CATEGORIES=list(p["CATEGORIES"]) + expansion.EXTRA_CATEGORIES.get(slug, []),
                           TEMPLATES=list(p["TEMPLATES"]) + expansion.EXTRA_TEMPLATES.get(slug, [])))
    return merged


def validate(packs=None) -> list[str]:
    """Return problems in the seed data (duplicate slugs, unknown parents/brands/categories)."""
    packs = packs or _packs()
    problems, cats, tpls, brands = [], set(), set(), set()
    for p in packs:
        d = p["DEPARTMENT"]["slug"]
        if d in cats:
            problems.append(f"duplicate department {d}")
        cats.add(d)
    for p in packs:
        for c in p["CATEGORIES"]:
            if c["slug"] in cats:
                problems.append(f"duplicate category {c['slug']}")
            cats.add(c["slug"])
        for b in p["BRANDS"]:
            brands.add(b["slug"])
    for p in packs:
        for c in p["CATEGORIES"]:
            if c["parent"] not in cats:
                problems.append(f"category {c['slug']}: unknown parent {c['parent']}")
        for t in p["TEMPLATES"]:
            if t["slug"] in tpls:
                problems.append(f"duplicate template {t['slug']}")
            tpls.add(t["slug"])
            if t["category"] not in cats:
                problems.append(f"template {t['slug']}: unknown category {t['category']}")
            if t["brand"] and t["brand"] not in brands:
                problems.append(f"template {t['slug']}: unknown brand {t['brand']}")
    return problems


def _search_text(t: dict, cat_name: str, brand_name: str) -> str:
    opts = [o for a in t["attributes"].values() for o in a.get("options", [])][:60]
    return " ".join([t["name"], *t["aliases"], cat_name, brand_name, *map(str, opts)]).lower()[:2000]


def seed_catalog(get_model=None, version: int = SEED_VERSION) -> dict:
    if get_model is None:
        from django.apps import apps

        get_model = apps.get_model
    Category = get_model("catalog", "Category")
    Brand = get_model("catalog", "Brand")
    Template = get_model("catalog", "Template")
    packs = _packs()
    problems = validate(packs)
    if problems:
        raise ValueError("Catalog seed data problems: " + "; ".join(problems[:10]))

    stats = {"categories": 0, "brands": 0, "templates_created": 0, "templates_updated": 0,
             "templates_skipped": 0, "templates_protected": 0}

    def refreshable(obj):
        return obj.status == "active" and getattr(obj, "review", "seed") == "seed" and obj.seed_version < version

    # categories (departments first, then children in listed order: parents always come earlier)
    cat_objs = {c.slug: c for c in Category.objects.all()}
    order = 0
    for p in packs:
        d = p["DEPARTMENT"]
        rows = [dict(d, parent=None)] + p["CATEGORIES"]
        for c in rows:
            order += 1
            obj = cat_objs.get(c["slug"])
            fields = {"name": c["name"], "department": d["slug"], "aliases": c["aliases"],
                      "asset_id": c.get("asset", ""), "sort_order": order}
            parent = cat_objs.get(c["parent"]) if c["parent"] else None
            if obj is None:
                obj = Category.objects.create(slug=c["slug"], parent=parent, seed_version=version,
                                              source="Emajinet seed", **fields)
                stats["categories"] += 1
            elif obj.status == "active" and obj.seed_version < version:
                for k, v in fields.items():
                    setattr(obj, k, v)
                obj.seed_version = version
                obj.save()
            cat_objs[c["slug"]] = obj

    # brands (one row per slug; departments merged)
    brand_rows: dict[str, dict] = {}
    for p in packs:
        for b in p["BRANDS"]:
            row = brand_rows.setdefault(b["slug"], dict(b, departments=[], aliases=[]))
            row["departments"] = sorted(set(row["departments"]) | set(b["departments"]))
            row["aliases"] = sorted(set(row["aliases"]) | set(b["aliases"]))
    brand_objs = {b.slug: b for b in Brand.objects.all()}
    for slug, b in brand_rows.items():
        obj = brand_objs.get(slug)
        if obj is None:
            brand_objs[slug] = Brand.objects.create(slug=slug, name=b["name"], aliases=b["aliases"],
                                                    departments=b["departments"], asset_id=b.get("asset") or slug,
                                                    seed_version=version, source="Emajinet seed")
            stats["brands"] += 1
        elif obj.status == "active":
            merged = sorted(set(obj.departments or []) | set(b["departments"]))
            aliases = sorted(set(obj.aliases or []) | set(b["aliases"]))
            if merged != (obj.departments or []) or aliases != (obj.aliases or []):
                obj.departments, obj.aliases = merged, aliases
                obj.save()

    # templates
    existing = {t.slug: t for t in Template.objects.all()}
    for p in packs:
        for i, t in enumerate(p["TEMPLATES"]):
            c = cat_objs[t["category"]]
            b = brand_objs.get(t["brand"]) if t["brand"] else None
            fields = {
                "name": t["name"], "category": c, "department": c.department, "brand": b, "kind": t["kind"],
                "tracking": t["tracking"], "aliases": t["aliases"], "attributes": t["attributes"],
                "units": t["units"], "default_unit": t["default_unit"], "asset_id": t["asset"],
                "source": t["source"] or "Emajinet seed", "sort_order": i,
                "search_text": _search_text(t, c.name, b.name if b else ""),
            }
            obj = existing.get(t["slug"])
            if obj is None:
                Template.objects.create(slug=t["slug"], review="seed", seed_version=version, **fields)
                stats["templates_created"] += 1
            elif refreshable(obj):
                for k, v in fields.items():
                    setattr(obj, k, v)
                obj.seed_version = version
                obj.save()
                stats["templates_updated"] += 1
            elif obj.status != "active" or getattr(obj, "review", "seed") != "seed":
                # Reviewed at HQ, merchant-contributed or archived: never overwritten.
                stats["templates_protected"] += 1
            else:
                stats["templates_skipped"] += 1
    return stats


def seed_vehicles(get_model=None) -> dict:
    if get_model is None:
        from django.apps import apps

        get_model = apps.get_model
    CarMake = get_model("inventory", "CarMake")
    CarModel = get_model("inventory", "CarModel")
    from .data.vehicles import VEHICLES

    stats = {"makes": 0, "models": 0, "aliases_added": 0}
    makes = {m.name.lower(): m for m in CarMake.objects.all()}
    for idx, (make_name, (popular, models)) in enumerate(VEHICLES.items()):
        make = makes.get(make_name.lower())
        if make is None:
            make = CarMake.objects.create(name=make_name, slug=slugify(make_name), is_popular=popular,
                                          sort_order=100 + idx)
            makes[make_name.lower()] = make
            stats["makes"] += 1
        current = list(CarModel.objects.filter(make=make))
        for order, (name, body, aliases) in enumerate(models):
            keys = {name.lower(), *(a.lower() for a in aliases)}
            match = next((m for m in current if m.name.lower() in keys
                          or keys & {a.lower() for a in (m.aliases or [])}), None)
            if match is None:
                m = CarModel.objects.create(make=make, name=name, slug=slugify(name), body_type=body,
                                            aliases=list(aliases), sort_order=100 + order)
                current.append(m)
                stats["models"] += 1
                continue
            wanted = sorted(({name, *aliases} - {match.name}) | set(match.aliases or []), key=str.lower)
            changed = False
            if wanted != sorted(match.aliases or [], key=str.lower):
                stats["aliases_added"] += len(set(wanted) - set(match.aliases or []))
                match.aliases = wanted
                changed = True
            if not match.body_type and body:
                match.body_type = body
                changed = True
            if changed:
                match.save()
    return stats
