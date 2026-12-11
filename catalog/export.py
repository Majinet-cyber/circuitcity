def template_rows(qs):
    return [{
        "slug": t.slug, "name": t.name, "category": t.category.slug, "brand": t.brand.slug if t.brand_id else None,
        "kind": t.kind, "tracking": t.tracking, "aliases": t.aliases, "attributes": t.attributes, "units": t.units,
        "default_unit": t.default_unit, "asset": t.asset_id, "source": t.source, "status": t.status,
    } for t in qs.select_related("category", "brand")]
