"""The canonical Emajinet visual asset registry.

Consult this before drawing or adding any icon, logo or illustration:
    from assetlib import registry
    registry.url("airtel-money")            # one Airtel Money logo everywhere
    registry.resolve("Mpamba")              # aliases work
    registry.match_product("Chelsea home jersey M")  # best picture for a product name
    registry.search("solar")

Every entry records its source and licence. Files live under static/; generated
ones (illustrations, business tiles, jerseys, brand monograms) are written by
`python manage.py build_assets` from `svg_sources.py` / `jerseys.py`.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import lru_cache

from django.templatetags.static import static
from django.utils.text import slugify

from . import jerseys
from .svg_sources import BUSINESS_TILES, ILLUSTRATIONS

FALLBACK = "img/no-product-image.svg"
GEN = "img/assets"

ORIGINAL = "Original Emajinet artwork (drawn for Emajinet)"
SIMPLE_ICONS = "Simple Icons, CC0 1.0 (https://simpleicons.org); trademark of its owner"
WIKIMEDIA_LOGO = "Wikimedia Commons; trademark of its owner (see static/img/brands/CREDITS.md)"
FLUENT = "Microsoft Fluent Emoji, MIT licence (static/vendor/fluent-emoji/LICENSE)"
PARTNER = "Partner logo supplied for Emajinet integrations; trademark of its owner"
DRINKS = "Wikimedia Commons photograph, see static/img/drinks/CREDITS.md"
MONOGRAM = "Emajinet monogram (initials only, no official logo reproduced)"

CATEGORY_LABELS = {
    "app": "App icons", "payments": "Payments", "payment_providers": "Payment providers", "banks": "Banks",
    "phone_brands": "Phone & computer brands", "electronics_brands": "Electronics brands",
    "auto_brands": "Vehicle brands", "lubricant_brands": "Oil & lubricant brands", "business": "Business types",
    "furniture": "Furniture", "clothing": "Clothing", "jerseys": "Football jerseys", "electronics": "Electronics", "hardware": "Hardware & building",
    "energy": "Energy", "motor": "Motor & transport", "drinks": "Drinks", "drink_photos": "Drink photos",
    "pharmacy": "Pharmacy & cosmetics", "grocery": "Grocery & food", "produce": "Farm & produce",
    "fitness": "Gym & sport", "services": "Services", "stationery": "Stationery", "vehicles": "Vehicle body types",
}


@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    category: str
    path: str  # static path
    kind: str = "illustration"  # logo | monogram | illustration | icon | photo | jersey
    aliases: tuple = ()
    source: str = ORIGINAL
    meta: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def url(self) -> str:
        return static(self.path)


# ----------------------------------------------------------------- existing files
_PHONE_BRANDS = {
    "samsung": ("Samsung", SIMPLE_ICONS, ("galaxy",)), "apple": ("Apple", SIMPLE_ICONS, ("macbook", "ipad")),
    "iphone": ("iPhone", SIMPLE_ICONS, ()), "xiaomi": ("Xiaomi", SIMPLE_ICONS, ("mi",)),
    "redmi": ("Redmi", SIMPLE_ICONS, ()), "huawei": ("Huawei", SIMPLE_ICONS, ()),
    "google": ("Google", SIMPLE_ICONS, ()), "google-pixel": ("Google Pixel", SIMPLE_ICONS, ("pixel",)),
    "hp": ("HP", SIMPLE_ICONS, ("hewlett packard",)), "dell": ("Dell", SIMPLE_ICONS, ()),
    "lenovo": ("Lenovo", SIMPLE_ICONS, ()), "asus": ("Asus", SIMPLE_ICONS, ()), "acer": ("Acer", SIMPLE_ICONS, ()),
    "oppo": ("Oppo", SIMPLE_ICONS, ()), "vivo": ("Vivo", SIMPLE_ICONS, ()), "nokia": ("Nokia", SIMPLE_ICONS, ()),
    "motorola": ("Motorola", SIMPLE_ICONS, ("moto",)), "tecno": ("Tecno", WIKIMEDIA_LOGO, ("tecno mobile", "camon", "spark")),
    "itel": ("itel", WIKIMEDIA_LOGO, ()), "infinix": ("Infinix", WIKIMEDIA_LOGO, ()),
}
_PROVIDERS = [
    Asset("airtel-money", "Airtel Money", "payment_providers", "img/partners/airtel-logo.svg", "logo",
          ("airtel", "airtel money", "airtel_money", "am"), PARTNER),
    Asset("tnm-mpamba", "TNM Mpamba", "payment_providers", "img/partners/tnm-logo.svg", "logo",
          ("mpamba", "tnm", "tnm mpamba", "tnm_mpamba"), PARTNER),
    Asset("paychangu", "PayChangu", "payment_providers", "img/partners/paychangu-logo.svg", "logo",
          ("pay changu",), PARTNER),
]
_FLUENT = {
    "banana": "Banana", "beans": "Beans", "carrot": "Carrot", "chicken": "Chicken", "cow": "Cow", "duck": "Duck",
    "ear_of_corn": "Maize", "egg": "Egg", "ewe": "Sheep", "fish": "Fish", "goat": "Goat", "herb": "Herbs",
    "honeybee": "Honey", "hot_pepper": "Chilli", "leafy_green": "Leafy greens", "onion": "Onion", "ox": "Ox",
    "peanuts": "Groundnuts", "pig": "Pig", "potato": "Potato", "rabbit": "Rabbit", "rooster": "Rooster",
    "seedling": "Seedlings", "sheaf_of_rice": "Rice", "sunflower": "Sunflower", "tomato": "Tomato",
    "tractor": "Tractor", "hatching_chick": "Chicks", "water_buffalo": "Buffalo", "potable_water": "Water",
}
_FLUENT_ALIASES = {"ear_of_corn": ("maize", "chimanga", "corn"), "peanuts": ("groundnuts", "mtedza"),
                   "hot_pepper": ("chilli", "pepper"), "ewe": ("sheep",), "honeybee": ("honey", "bee"),
                   "leafy_green": ("greens", "rape", "mpiru", "vegetables"), "sheaf_of_rice": ("rice", "mpunga"),
                   "hatching_chick": ("chicks", "day old chicks"), "chicken": ("broiler", "nkhuku", "poultry")}
_DRINK_PHOTOS = {"carlsberg": "Carlsberg", "coca-cola": "Coca-Cola", "jack-daniels": "Jack Daniel's",
                 "savanna-dry": "Savanna Dry", "smirnoff": "Smirnoff"}

# ----------------------------------------------------------- brands without a logo file
MONOGRAM_BRANDS = {
    "electronics_brands": ["LG", "Sony", "Hisense", "TCL", "JBL", "Oraimo", "Anker", "Philips", "Panasonic", "Sharp",
                           "Defy", "Skyworth", "Sinotec", "Bruhm", "Canon", "Epson", "Itel Solar", "Victron",
                           "Felicity Solar", "Jinko Solar"],
    "auto_brands": ["Toyota", "Ford", "Mazda", "Nissan", "Honda", "Mitsubishi", "Isuzu", "Volkswagen",
                    "Mercedes-Benz", "BMW", "Hyundai", "Kia", "Subaru", "Suzuki", "Land Rover", "Bajaj", "TVS", "Yamaha"],
    "lubricant_brands": ["TotalEnergies", "Shell", "Castrol", "Engen", "Puma Energy", "Mobil", "Valvoline"],
    "banks": ["National Bank of Malawi", "Standard Bank", "FDH Bank", "NBS Bank", "First Capital Bank",
              "CDH Investment Bank", "Ecobank", "Centenary Bank"],
}
_BRAND_ALIASES = {"national-bank-of-malawi": ("nbm", "national bank"), "mercedes-benz": ("mercedes", "benz"),
                  "volkswagen": ("vw",), "land-rover": ("range rover",), "fdh-bank": ("fdh",), "nbs-bank": ("nbs",),
                  "cdh-investment-bank": ("cdh",), "first-capital-bank": ("first capital",),
                  "totalenergies": ("total", "total oil", "total quartz"), "shell": ("shell oil", "shell helix"),
                  "mobil": ("mobil 1",)}
_MONO_COLOURS = ("#1e3a8a", "#0f766e", "#7c2d12", "#4338ca", "#be123c", "#334155", "#a16207", "#15803d")


def initials(name: str) -> str:
    words = [w for w in re.split(r"[\s\-]+", name) if w and w.lower() not in ("of", "and", "the")]
    if len(words) == 1:
        return words[0][:3].upper() if len(words[0]) <= 3 else words[0][:2].upper()
    return "".join(w[0] for w in words[:3]).upper()


def monogram_svg(name: str) -> str:
    from xml.sax.saxutils import escape
    colour = _MONO_COLOURS[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(_MONO_COLOURS)]
    text = escape(initials(name))
    size = 22 if len(text) <= 2 else 17
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img">'
            f"<title>{escape(name)}</title>"
            f'<rect x="2" y="2" width="60" height="60" rx="14" fill="#ffffff" stroke="{colour}" stroke-width="3"/>'
            f'<text x="32" y="{32 + size * 0.36:.1f}" text-anchor="middle" font-family="system-ui,-apple-system,Segoe UI,Roboto,sans-serif" '
            f'font-weight="700" font-size="{size}" fill="{colour}">{text}</text></svg>\n')


# ------------------------------------------------------------------ build the index
def _build() -> list[Asset]:
    out: list[Asset] = []
    for slug, (name, src, aliases) in _PHONE_BRANDS.items():
        out.append(Asset(slug, name, "phone_brands", f"img/brands/{slug}.svg", "logo", (name.lower(),) + aliases, src))
    out.extend(_PROVIDERS)
    for cat, names in MONOGRAM_BRANDS.items():
        for name in names:
            slug = slugify(name)
            out.append(Asset(slug, name, cat, f"{GEN}/brands/{slug}.svg", "monogram",
                             (name.lower(),) + _BRAND_ALIASES.get(slug, ()), MONOGRAM))
    for slug, (name, cat, aliases, _inner) in ILLUSTRATIONS.items():
        kind = "icon" if cat == "app" else "illustration"
        out.append(Asset(slug, name, cat, f"{GEN}/{cat}/{slug}.svg", kind, (name.lower(),) + tuple(aliases)))
    for kind_code, (label, colour, glyph) in BUSINESS_TILES.items():
        out.append(Asset(f"business-{kind_code.replace('_', '-')}", label, "business", f"{GEN}/business/{kind_code}.svg",
                         "illustration", (kind_code, label.lower()), meta={"colour": colour, "business_kind": kind_code}))
    for t in jerseys.TEAMS:
        out.append(Asset(f"jersey-{t.slug}", f"{t.name} jersey", "jerseys", f"{GEN}/jerseys/{t.slug}.svg", "jersey",
                         (t.name.lower(), t.slug.replace("-", " ")) + tuple(t.aliases),
                         meta={"team": t.slug, "group": t.group, "colours_verified": t.colours_verified}))
    out.append(Asset("jersey", "Football jersey", "jerseys", f"{GEN}/jerseys/_blank.svg", "jersey",
                     ("jersey", "football shirt", "soccer jersey", "kit")))
    for stem, name in _FLUENT.items():
        cat = "produce"
        out.append(Asset(f"food-{stem.replace('_', '-')}", name, cat, f"vendor/fluent-emoji/{stem}_flat.svg",
                         "illustration", (name.lower(),) + _FLUENT_ALIASES.get(stem, ()), FLUENT))
    for slug, name in _DRINK_PHOTOS.items():
        out.append(Asset(f"photo-{slug}", name, "drink_photos", f"img/drinks/{slug}.jpg", "photo",
                         (name.lower(),), DRINKS))
    return out


ASSETS: list[Asset] = _build()
BY_ID: dict[str, Asset] = {a.id: a for a in ASSETS}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@lru_cache(maxsize=1)
def _alias_index() -> dict[str, str]:
    idx: dict[str, str] = {}
    # Priority: earlier categories win a shared alias (brands/providers before illustrations).
    for a in ASSETS:
        for key in (a.id, a.name, *a.aliases):
            idx.setdefault(_norm(key), a.id)
    return idx


def resolve(key: str) -> Asset | None:
    """Find an asset by id, name or alias (case/spacing/punctuation insensitive)."""
    if not key:
        return None
    if key in BY_ID:
        return BY_ID[key]
    aid = _alias_index().get(_norm(key))
    return BY_ID.get(aid) if aid else None


def url(key: str, fallback: str = FALLBACK) -> str:
    a = resolve(key)
    return a.url if a else static(fallback)


def search(query: str = "", category: str | None = None, limit: int = 200) -> list[Asset]:
    q = _norm(query)
    hits = []
    for a in ASSETS:
        if category and a.category != category:
            continue
        if q:
            hay = " ".join(_norm(x) for x in (a.id, a.name, *a.aliases))
            if q not in hay:
                continue
        hits.append(a)
    return hits[:limit]


def categories() -> list[tuple[str, str, int]]:
    counts: dict[str, int] = {}
    for a in ASSETS:
        counts[a.category] = counts.get(a.category, 0) + 1
    return [(c, CATEGORY_LABELS.get(c, c.title()), n) for c, n in counts.items()]


# Categories that describe what a product *is*, in the order a product name is tried.
_MATCH_ORDER = ("jerseys", "drink_photos", "phone_brands", "electronics_brands", "auto_brands", "lubricant_brands",
                "stationery", "clothing", "furniture", "electronics", "hardware", "energy", "motor", "drinks", "pharmacy", "grocery", "produce",
                "fitness")


@lru_cache(maxsize=1)
def _phrases() -> list[tuple[str, str, int]]:
    out = []
    for rank, cat in enumerate(_MATCH_ORDER):
        for a in ASSETS:
            if a.category != cat or a.id == "jersey":
                continue
            for p in {_norm(x) for x in (a.name, *a.aliases)}:
                if len(p) >= 3:
                    out.append((p, a.id, rank))
    # longest phrase first, then category order
    out.sort(key=lambda t: (-len(t[0]), t[2]))
    return out


def match_product(name: str, brand: str = "", category_hint: str = "") -> Asset | None:
    """Best existing picture for a product, or None. Jerseys need the word jersey/kit/shirt.

    Matching is on whole words, so "Mi" doesn't match "Mighty"."""
    text = f" {_norm(name)} {_norm(brand)} {_norm(category_hint)} "
    strong = any(w in text for w in (" jersey ", " jerseys ", " kit ", " kits "))
    wants_jersey = strong or " shirt " in text
    team_hit = None
    for phrase, aid, _rank in _phrases():
        if f" {phrase} " not in text:
            continue
        a = BY_ID[aid]
        if a.category == "jerseys":
            if wants_jersey and team_hit is None:
                team_hit = a
            continue
        if team_hit is None:
            if a.category == "clothing" and strong:
                continue
            return a
    if team_hit:
        return team_hit
    return BY_ID["jersey"] if strong else None


def matched_product_url(name: str, brand: str = "") -> str:
    """An actual match or no illustration. Never display a generic shop on a product."""
    picture = match_product(name, brand)
    return picture.url if picture else ""


def product_image_url(name: str, brand: str = "") -> str:
    """Decorative shelf and cart artwork, with a neutral store fallback for custom products."""
    return matched_product_url(name, brand) or url("store-awning")


def business_tile(business_kind: str) -> Asset | None:
    return BY_ID.get(f"business-{(business_kind or '').replace('_', '-')}")
