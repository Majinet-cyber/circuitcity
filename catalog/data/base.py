"""Helpers and shared presets for catalog seed data.

Rules for anyone adding data:
- Templates are suggestions: never prices, stock levels or barcodes.
- Only attach an exact grade / spec / pack size to a *branded* template when it is
  a well-known product line; otherwise make a generic template and let the brand,
  grade and size be attributes the merchant picks.
- Use attributes and units instead of one template per combination.
"""
from __future__ import annotations

from django.utils.text import slugify


def U(code: str, label: str | None = None, contains=None, of: str | None = None) -> dict:
    """A selling unit. contains=None with `of` set means the merchant says how many (e.g. pens per box)."""
    d = {"code": code, "label": label or code.replace("_", " ").title()}
    if of:
        d["of"] = of
        d["contains"] = contains  # None -> merchant sets the pack size
    return d


def A(label: str, options=(), free: bool = True) -> dict:
    """An attribute: options are suggestions; free=True lets the merchant type another value."""
    return {"label": label, "options": list(options), "free": free}


def dept(slug, name, asset="", aliases=()):
    return {"slug": slug, "name": name, "asset": asset, "aliases": list(aliases)}


def cat(slug, name, parent=None, asset="", aliases=()):
    return {"slug": slug, "name": name, "parent": parent, "asset": asset, "aliases": list(aliases)}


def brand(name, depts=(), aliases=(), asset="", slug=None):
    return {"slug": slug or slugify(name), "name": name, "departments": list(depts), "aliases": list(aliases),
            "asset": asset}


def tpl(name, category, *, attrs=None, units=None, unit=None, asset="", aliases=(), kind="product",
        tracking=None, brand=None, slug=None, source=""):
    units = units or [U(unit or "piece")]
    return {
        "slug": slug or slugify(f"{category}-{name}")[:160], "name": name, "category": category,
        "attributes": attrs or {}, "units": units, "default_unit": unit or units[0]["code"], "asset": asset,
        "aliases": list(aliases), "kind": kind,
        "tracking": tracking or ("none" if kind == "service" else "quantity"), "brand": brand, "source": source,
    }


def svc(name, category, *, unit="job", attrs=None, asset="", aliases=()):
    return tpl(name, category, attrs=attrs, units=[U(unit)], asset=asset, aliases=aliases, kind="service")


# ------------------------------------------------------------------ shared units
PIECE = U("piece")
PAIR = U("pair")
SET = U("set")
DOZEN = U("dozen", contains=12, of="piece")
PACKET = U("packet", of="piece")
BOX = U("box", of="piece")
CARTON = U("carton", of="piece")
BAG = U("bag")
BOTTLE = U("bottle")
LITRE = U("litre")
KG = U("kg", "Kilogram")
METRE = U("metre")
ROLL = U("roll")
TIN = U("tin")
HOUR = U("hour")
JOB = U("job")
SESSION = U("session")
MONTH = U("month")
PAGE = U("page")
EACH_PACK_BOX = [PIECE, PACKET, BOX]

# ------------------------------------------------------------------ shared attributes
COLOUR = A("Colour", ["Black", "White", "Blue", "Red", "Green", "Yellow", "Grey", "Brown", "Silver", "Gold", "Pink",
                      "Orange", "Purple", "Assorted"])
CONDITION = A("Condition", ["New", "Used", "Refurbished", "Ex-Japan", "Ex-UK"], free=False)
WARRANTY = A("Warranty", ["None", "1 month", "3 months", "6 months", "12 months", "24 months"])
CAPACITY_ML = A("Pack size", ["250 ml", "500 ml", "1 litre", "2 litres", "4 litres", "5 litres", "20 litres",
                              "25 litres", "208 litres (drum)"])
WEIGHT_PACK = A("Pack size", ["250 g", "500 g", "1 kg", "2 kg", "5 kg", "10 kg", "25 kg", "50 kg"])
APPAREL_SIZE = A("Size", ["XS", "S", "M", "L", "XL", "XXL", "XXXL"])
KIDS_SIZE = A("Kids size", ["2-3 y", "4-5 y", "6-7 y", "8-9 y", "10-11 y", "12-13 y", "14-15 y"])
SHOE_SIZE = A("Shoe size (EU)", [str(s) for s in range(20, 48)])
MATERIAL = A("Material", ["Cotton", "Polyester", "Denim", "Leather", "Wool", "Linen", "Nylon", "Synthetic"])
VOLTAGE = A("Voltage", ["12V", "24V", "48V", "220-240V"])
WATTAGE = A("Power", ["5W", "10W", "20W", "50W", "100W", "200W", "300W", "400W", "450W", "550W"])
