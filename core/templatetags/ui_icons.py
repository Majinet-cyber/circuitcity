"""Product icons for templates: ``{% load ui_icons %}`` then ``{% icon "cow" %}``.

Farm and energy screens used emoji as icons, which look different on every
phone and read as toy-like. This tag gives one consistent line-icon set:

* farm-specific shapes (livestock, crops, tractor, egg) are small inline SVGs
  drawn on a 24px grid with ``currentColor`` strokes, so they take the text
  colour of whatever they sit in;
* everything else maps to the vendored Bootstrap Icons font (``bi-*``).

Unknown names fall back to a neutral dot instead of raising, so a typo never
breaks a page.
"""
from __future__ import annotations

import re

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

_STROKE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{size}" height="{size}" '
    'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" '
    'stroke-linejoin="round" class="ui-icon {cls}" aria-hidden="true" focusable="false">{body}</svg>'
)

SVG_PATHS = {
    "cow": (
        '<path d="M3 9.5h11.5V16a1.5 1.5 0 0 1-1.5 1.5H4.5A1.5 1.5 0 0 1 3 16z"/>'
        '<path d="M14.5 10l2-2h3l1.5 2v3.5a2 2 0 0 1-2 2h-2.5"/>'
        '<path d="M16.5 8l-1-2M19.5 8l1-2"/>'
        '<path d="M5 17.5V21M8 17.5V21M11 17.5V21M14 17.5V20"/>'
        '<path d="M3 10l-1.5 4"/><path d="M7 9.5c0 2 1.5 3 3 3"/>'
        '<circle cx="18.6" cy="10.8" r=".6" fill="currentColor"/>'
    ),
    "pig": (
        '<path d="M4 12.5C4 9 7.5 7 12 7s8 2 8 5.5-3.5 5.5-8 5.5-8-2-8-5.5z"/>'
        '<path d="M20 11.2h1.5v3H20"/>'
        '<path d="M7 17.3V20M10 18v2M14 18v2M17 17.3V20"/>'
        '<path d="M8 7.6L7 5l3 1.7"/>'
        '<path d="M4.1 11.6c-1 0-1.8-.6-2-1.6"/>'
        '<circle cx="16.6" cy="10.8" r=".6" fill="currentColor"/>'
    ),
    "goat": (
        '<path d="M3 10h10v5.5a1.5 1.5 0 0 1-1.5 1.5h-7A1.5 1.5 0 0 1 3 15.5z"/>'
        '<path d="M13 11l2.5-4H18l1.5 2.5-1 2h-2l-1.5 1.5"/>'
        '<path d="M16 7c-.4-2 .6-3.6 2.6-4"/><path d="M18.2 11.5l.4 2.5"/>'
        '<path d="M5 17v4M8 17v4M10.5 17v4M12.5 17v3"/><path d="M3 10.5L2 8.5"/>'
    ),
    "chicken": (
        '<path d="M5 11c0 3.9 3.1 6 7 6s6.5-2.5 6.5-6.5c0-1.8-.7-3-1.8-4L18.5 5l-2.7.4A4.5 4.5 0 0 0 9.5 7C6.9 7.2 5 8.6 5 11z"/>'
        '<path d="M18.4 8.6l2.6.9-2.4.9"/>'
        '<path d="M8 12c1.5 1.4 4 1.4 5.5 0"/>'
        '<path d="M10 17v3.5M14 17v3.5M8.5 20.5h3M12.5 20.5h3"/>'
        '<circle cx="15.6" cy="7.9" r=".6" fill="currentColor"/>'
    ),
    "fish": (
        '<path d="M5 12c2.5-4 7-5.5 11-3.5 2 1 3.5 2.2 5 3.5-1.5 1.3-3 2.5-5 3.5-4 2-8.5.5-11-3.5z"/>'
        '<path d="M5 12L2 9v6z"/><path d="M11 9.3c.8 1.7.8 3.7 0 5.4"/>'
        '<circle cx="17" cy="11.2" r=".6" fill="currentColor"/>'
    ),
    "paw": (
        '<path d="M8 15.5c0-2.2 1.8-4 4-4s4 1.8 4 4c0 1.7-1.3 3-3 3h-2c-1.7 0-3-1.3-3-3z"/>'
        '<circle cx="6" cy="10" r="1.6"/><circle cx="9.5" cy="6.5" r="1.6"/>'
        '<circle cx="14.5" cy="6.5" r="1.6"/><circle cx="18" cy="10" r="1.6"/>'
    ),
    "egg": '<path d="M12 3C8.5 3 5.5 8.2 5.5 12.5a6.5 6.5 0 0 0 13 0C18.5 8.2 15.5 3 12 3z"/>',
    "sprout": (
        '<path d="M12 21v-9"/><path d="M12 12C12 8 9 6 5 6c0 4 3 6 7 6z"/>'
        '<path d="M12 10c0-3.5 2.5-6 6.5-6 0 3.5-2.5 6-6.5 6z"/><path d="M8 21h8"/>'
    ),
    "maize": (
        '<path d="M12 22V10"/>'
        '<path d="M12 10c-2.2 0-3.5-2.4-3.5-5S10 1.5 12 1.5 15.5 2.5 15.5 5 14.2 10 12 10z"/>'
        '<path d="M10 4.5h4M9.6 7h4.8"/>'
        '<path d="M12 16c-2-2.2-4.5-2.8-6.5-2.5.2 2.6 2.6 4.6 6.5 4.6"/>'
        '<path d="M12 16c2-2.2 4.5-2.8 6.5-2.5-.2 2.6-2.6 4.6-6.5 4.6"/>'
    ),
    "grain": (
        '<path d="M12 22V8"/>'
        '<path d="M12 8c-1.6-1-2.2-2.8-1.5-4.6 1.7.6 2.4 2.6 1.5 4.6z"/>'
        '<path d="M12 8c1.6-1 2.2-2.8 1.5-4.6-1.7.6-2.4 2.6-1.5 4.6z"/>'
        '<path d="M12 13c-2.2-.2-3.8-1.6-4.2-3.6 2-.2 3.7 1.2 4.2 3.6z"/>'
        '<path d="M12 13c2.2-.2 3.8-1.6 4.2-3.6-2-.2-3.7 1.2-4.2 3.6z"/>'
        '<path d="M12 18c-2.2-.2-3.8-1.6-4.2-3.6 2-.2 3.7 1.2 4.2 3.6z"/>'
        '<path d="M12 18c2.2-.2 3.8-1.6 4.2-3.6-2-.2-3.7 1.2-4.2 3.6z"/>'
    ),
    "bean": (
        '<path d="M9 3.5c3 0 4.5 2.6 4.5 4.5S15.6 11 18 11c2 0 3 1.5 3 3.5 0 3.6-3.6 6-8.5 6S3 17 3 11.5C3 6.6 5.5 3.5 9 3.5z"/>'
        '<path d="M8 8c-1 1.5-1 3.5 0 5"/>'
    ),
    "tractor": (
        '<circle cx="7" cy="16" r="4"/><circle cx="7" cy="16" r="1"/><circle cx="18" cy="17.5" r="2.5"/>'
        '<path d="M3.5 12.5V6h7l2 6h6.5a2 2 0 0 1 2 2v2"/>'
        '<path d="M10.5 6v6h2M15.5 12V8.5M11 17h4.5"/>'
    ),
}

DOT_COLOURS = {
    "red": "#dc2626", "amber": "#d97706", "orange": "#ea580c",
    "green": "#16a34a", "blue": "#2563eb", "grey": "#94a3b8",
}

# Friendly aliases used by the vertical code (animal and crop types).
ALIASES = {
    "pigs": "pig", "cattle": "cow", "cows": "cow", "goats": "goat", "sheep": "goat",
    "chickens": "chicken", "ducks": "chicken", "poultry": "chicken", "layers": "chicken",
    "broilers": "chicken", "rabbits": "paw", "fish": "fish", "livestock": "cow",
    "soya": "bean", "beans": "bean", "groundnuts": "bean", "pigeon_peas": "bean",
    "rice": "grain", "wheat": "grain", "sorghum": "grain", "millet": "grain",
    "tobacco": "sprout", "cotton": "sprout", "cassava": "sprout", "sweet_potato": "sprout",
    "potato": "sprout", "vegetables": "basket", "crops": "sprout", "crop": "sprout",
}

# Emoji that older screens and stored records (e.g. FarmCrop.emoji) still carry.
EMOJI_TO_ICON = {
 "⚡": "lightning-charge", "⚠": "exclamation-triangle", "✅": "check-circle", "\U0001f4a1": "lightbulb",
 "\U0001f50b": "battery-half", "☀": "sun", "\U0001f33e": "grain", "\U0001f331": "sprout", "\U0001f534": "dot-red",
 "\U0001f527": "wrench", "\U0001f4ca": "bar-chart", "\U0001f4e6": "box-seam", "\U0001f50c": "plug", "\U0001f404": "cow",
 "❌": "x-circle", "\U0001f4a7": "droplet", "\U0001f33d": "maize", "\U0001fad8": "bean", "\U0001f4cb": "clipboard",
 "✓": "check2", "\U0001f4b0": "cash-coin", "\U0001f7e1": "dot-amber", "\U0001f3e1": "house", "\U0001f416": "pig",
 "\U0001f414": "chicken", "\U0001f410": "goat", "\U0001f4d0": "rulers", "\U0001f95a": "egg", "\U0001f3ed": "buildings",
 "\U0001f916": "cpu", "\U0001f6d2": "cart", "\U0001f95c": "bean", "\U0001f4c8": "graph-up-arrow", "\U0001f3e0": "house",
 "⛽": "fuel-pump", "\U0001f7e0": "dot-orange", "\U0001f69c": "tractor", "\U0001f954": "sprout", "\U0001f96c": "basket",
 "\U0001f4cd": "geo-alt", "\U0001f3d7": "buildings", "\U0001f3c6": "trophy", "\U0001f3e5": "hospital", "\U0001f35a": "grain",
 "\U0001f4dd": "pencil-square", "\U0001f7e2": "dot-green", "\U0001f4e1": "broadcast", "\U0001f392": "backpack",
 "\U0001f3da": "house", "\U0001f342": "sprout", "\U0001f360": "sprout", "\U0001f33f": "sprout", "\U0001f4b5": "cash",
 "\U0001f525": "fire", "\U0001f477": "person-gear", "\U0001f6e1": "shield-check", "\U0001f402": "cow", "\U0001faa3": "bucket",
 "☁": "cloud", "⏰": "alarm", "\U0001f4c9": "graph-down-arrow", "\U0001f49a": "heart", "\U0001f4d2": "journal",
 "\U0001f3af": "bullseye", "\U0001f4c5": "calendar", "\U0001f489": "capsule", "\U0001f9ea": "eyedropper", "\U0001f4f1": "phone",
 "\U0001f3e6": "bank", "\U0001f91d": "people", "\U0001f411": "goat", "\U0001f986": "chicken", "\U0001f41f": "fish",
 "\U0001f43e": "paw", "\U0001f514": "bell", "\U0001f529": "nut", "\U0001f4bb": "laptop", "✕": "x-lg", "\U0001f9ca": "snow",
 "⭐": "star-fill", "\U0001f32c": "wind", "⛏": "hammer", "\U0001f52a": "scissors", "\U0001f9f9": "brush",
 "\U0001f6bf": "droplet", "\U0001f6e2": "fuel-pump", "\U0001f6a7": "cone-striped", "\U0001f3de": "image", "\U0001fadb": "bean",
 "\U0001f31f": "star-fill", "\U0001f4b8": "cash-stack", "\U0001f69a": "truck", "\U0001f437": "pig", "\U0001f969": "basket",
 "\U0001f430": "paw", "⚙": "gear", "\U0001f9e0": "cpu", "\U0001f4fa": "tv", "\U0001f506": "brightness-high",
 "\U0001f3ac": "film", "⛔": "slash-circle", "\U0001f536": "diamond-fill", "❄": "snow", "\U0001f319": "moon",
 "⛅": "cloud-sun", "\U0001faab": "battery", "\U0001f6e0": "tools", "\U0001f30d": "globe-europe-africa",
 "\U0001f33b": "flower1", "\U0001f345": "basket", "\U0001f9c5": "basket", "\U0001f383": "basket", "⚖": "speedometer",
 "\U0001f69b": "truck", "\U0001f5c2": "folder", "\U0001f48a": "capsule", "\U0001f9eb": "eyedropper", "\U0001f96b": "box",
 "⚗": "eyedropper", "\U0001f4a9": "recycle", "\U0001f330": "bean", "\U0001f37d": "basket", "✏": "pencil",
 "\U0001f43d": "pig", "\U0001f417": "pig", "\U0001f357": "chicken", "\U0001f423": "chicken", "\U0001f425": "chicken",
 "\U0001f413": "chicken", "\U0001f42e": "cow", "\U0001f95b": "cup", "\U0001f4cf": "rulers", "★": "star-fill",
 "\U0001f680": "rocket", "\U0001f49c": "heart", "\U0001f5a5": "display", "\U0001f9fe": "receipt", "\U0001f512": "lock",
 "\U0001f9fa": "basket", "\U0001f455": "bag", "\U0001f5d3": "calendar3", "\U0001f3ad": "people", "\U0001f4ed": "inbox",
 "\U0001f5bc": "image", "\U0001f4a8": "wind", "\U0001f3d8": "houses", "\U0001f30a": "water", "✗": "x-lg",
 "\U0001f535": "dot-blue", "\U0001f3eb": "building", "\U0001f3ea": "shop", "\U0001f501": "arrow-repeat", "\U0001f31e": "sun",
 "\U0001f306": "building", "⏸": "pause-circle", "\U0001f300": "tornado", "☕": "cup-hot", "\U0001f454": "briefcase",
 "\U0001f3f7": "tag", "\U0001f4f7": "camera", "\U0001f50d": "search", "\U0001f407": "paw", "\U0001f9f6": "flower2",
 "\U0001f4e3": "megaphone", "\U0001f389": "stars", "\U0001f44d": "hand-thumbs-up", "\U0001f4b3": "credit-card",
 "\U0001f465": "people", "\U0001f464": "person", "\U0001f4de": "telephone", "\U0001f4e7": "envelope", "✨": "stars",
 "\U0001f4a4": "moon", "\U0001f6a8": "exclamation-octagon", "ℹ": "info-circle", "\U0001f4cc": "pin", "\U0001f4e4": "upload",
 "\U0001f4e5": "download", "\U0001f504": "arrow-repeat", "\U0001f449": "arrow-right", "\U0001f4c4": "file-earmark",
 "\U0001f4c1": "folder", "\U0001f4b9": "graph-up-arrow", "\U0001f3ea": "shop", "\U0001f9ee": "calculator",
 "\U0001f4b2": "currency-dollar", "⏳": "hourglass-split", "⌛": "hourglass", "\U0001f6ab": "slash-circle",
 "\U0001f441": "eye", "\U0001f4e2": "megaphone", "\U0001f381": "gift", "\U0001f4aa": "lightning", "\U0001f9d1": "person",
 "\U0001f468": "person", "\U0001f469": "person", "\U0001f6d1": "stop-circle", "\U0001f3c1": "flag", "➕": "plus-lg",
 "➖": "dash-lg", "\U0001f53c": "caret-up", "\U0001f53d": "caret-down", "\U0001f4f6": "reception-4", "\U0001f321": "thermometer",
}

_EMOJI_RE = re.compile("[🌀-🫿☀-➿⭐⏩-⏺ℹ]")

_NAME_RE = re.compile(r"^[a-z0-9-]+$")


def render_icon(name: str, size: int = 18, cls: str = "") -> str:
    raw = (name or "").strip()
    emoji = _EMOJI_RE.search(raw)
    if emoji:
        raw = EMOJI_TO_ICON.get(emoji.group(0), "dot")
    key = raw.lower()
    if key.startswith("bi-"):
        key = key[3:]
    key = ALIASES.get(key.replace(" ", "_"), key)
    if key in SVG_PATHS:
        return mark_safe(_STROKE.format(size=int(size), cls=_clean_cls(cls), body=SVG_PATHS[key]))
    if key.startswith("dot-"):
        colour = DOT_COLOURS.get(key[4:], DOT_COLOURS["grey"])
        return format_html(
            '<svg viewBox="0 0 10 10" width="10" height="10" class="ui-icon ui-dot {}" aria-hidden="true">'
            '<circle cx="5" cy="5" r="4.5" fill="{}"/></svg>', _clean_cls(cls), colour,
        )
    if not _NAME_RE.match(key):
        key = "dot"
    return format_html('<i class="bi bi-{} ui-icon {}" aria-hidden="true"></i>', key, _clean_cls(cls))


def _clean_cls(cls: str) -> str:
    return " ".join(p for p in (cls or "").split() if re.match(r"^[A-Za-z0-9_-]+$", p))


@register.simple_tag
def icon(name, size=18, cls=""):
    """Render an icon by name (``cow``, ``maize``, ``dot-red`` or any Bootstrap icon)."""
    return render_icon(str(name or ""), size=size, cls=cls)


# ---------------------------------------------------------------------------
# Full-colour artwork for farm things: ``{% art "maize" 40 %}``.
# Files are Microsoft Fluent Emoji (Flat), MIT licence, vendored unchanged in
# static/vendor/fluent-emoji (see LICENSE there). Served as <img>, so they are
# cached and never run as markup inside the page.
# ---------------------------------------------------------------------------
ART_FILES = {
    "cow", "ox", "water_buffalo", "pig", "goat", "ewe", "chicken", "rooster", "duck", "rabbit", "fish",
    "egg", "hatching_chick", "honeybee", "ear_of_corn", "sheaf_of_rice", "peanuts", "beans", "potato",
    "tomato", "leafy_green", "seedling", "herb", "sunflower", "banana", "onion", "carrot", "hot_pepper",
    "tractor", "pickup_truck", "delivery_truck", "fuel_pump", "droplet", "potable_water", "hut",
    "house_with_garden", "package", "hammer_and_wrench", "toolbox", "sun",
}
ART_ALIASES = {
    # livestock (FarmLivestockBatch.animal_type and friendly names)
    "pigs": "pig", "cattle": "cow", "cows": "cow", "dairy": "cow", "beef": "ox", "oxen": "ox",
    "goats": "goat", "sheep": "ewe", "chickens": "chicken", "poultry": "chicken", "layers": "chicken",
    "broilers": "chicken", "chicks": "hatching_chick", "turkeys": "rooster", "guinea_fowl": "rooster",
    "ducks": "duck", "rabbits": "rabbit", "bees": "honeybee", "beekeeping": "honeybee", "livestock": "cow",
    "paw": "cow",
    # crops (FarmCrop.crop_type)
    "maize": "ear_of_corn", "corn": "ear_of_corn", "rice": "sheaf_of_rice", "wheat": "sheaf_of_rice",
    "sorghum": "sheaf_of_rice", "millet": "sheaf_of_rice", "grain": "sheaf_of_rice",
    "groundnuts": "peanuts", "groundnut": "peanuts", "soya": "beans", "soybeans": "beans", "bean": "beans",
    "pigeon_peas": "beans", "cowpeas": "beans", "potatoes": "potato", "irish_potato": "potato",
    "sweet_potato": "potato", "cassava": "potato", "tomatoes": "tomato", "vegetables": "leafy_green",
    "cabbage": "leafy_green", "basket": "leafy_green", "tobacco": "herb", "tea": "herb", "cotton": "seedling",
    "sunflowers": "sunflower", "bananas": "banana", "onions": "onion", "carrots": "carrot",
    "pepper": "hot_pepper", "chilli": "hot_pepper", "paprika": "hot_pepper", "sprout": "seedling",
    "crop": "seedling", "crops": "seedling", "maize_field": "ear_of_corn",
    # equipment and land (FarmAsset.asset_type)
    "truck": "pickup_truck", "vehicle": "pickup_truck", "lorry": "delivery_truck", "pump": "potable_water",
    "irrigation": "potable_water", "borehole": "potable_water", "water": "droplet", "generator": "fuel_pump",
    "barn": "hut", "storage": "hut", "greenhouse": "house_with_garden", "house": "house_with_garden",
    "land": "seedling", "fencing": "hammer_and_wrench", "hoe": "hammer_and_wrench", "panga": "hammer_and_wrench",
    "rake": "hammer_and_wrench", "tools": "hammer_and_wrench", "sprayer": "toolbox", "wheelbarrow": "toolbox",
    "sacks": "package", "feed": "package", "seed": "seedling", "seeds": "seedling", "fertiliser": "package",
    "fertilizer": "package", "chemicals": "toolbox", "transport": "pickup_truck", "fuel": "fuel_pump",
    "repairs": "hammer_and_wrench", "maintenance": "hammer_and_wrench",
}
# Things with no artwork: a matching line icon instead of a blank.
ART_ICON_FALLBACK = {
    "labour": "people", "labor": "people", "wages": "people", "vet": "capsule", "veterinary": "capsule",
    "medicine": "capsule", "vaccines": "capsule", "utilities": "lightning-charge", "electricity": "lightning-charge",
    "rent": "house", "land_rent": "house", "other": "three-dots", "misc": "three-dots",
}


def art_name(name: str) -> str | None:
    raw = (name or "").strip()
    emoji = _EMOJI_RE.search(raw)
    if emoji:
        raw = EMOJI_TO_ICON.get(emoji.group(0), "")
    key = raw.lower().replace(" ", "_").replace("-", "_")
    if key.startswith("bi_"):
        key = key[3:]
    key = ART_ALIASES.get(key, key)
    if key in ART_FILES:
        return key
    # Display labels such as "Soya Beans" or "Irish Potatoes": try each word.
    for word in key.split("_"):
        word = ART_ALIASES.get(word, word)
        if word in ART_FILES:
            return word
        if word.endswith("s") and ART_ALIASES.get(word[:-1], word[:-1]) in ART_FILES:
            return ART_ALIASES.get(word[:-1], word[:-1])
    return None


@register.simple_tag
def art(name, size=40, cls=""):
    """Colour artwork for a crop, animal or piece of equipment; falls back to the line icon."""
    from django.templatetags.static import static

    key = art_name(str(name or ""))
    if key is None:
        raw = str(name or "").strip().lower().replace(" ", "_")
        return render_icon(ART_ICON_FALLBACK.get(raw, raw or "dot"), size=int(int(size) * 0.6), cls=cls)
    return format_html(
        '<img src="{}" width="{}" height="{}" alt="" class="ui-art {}" loading="lazy" decoding="async">',
        static(f"vendor/fluent-emoji/{key}_flat.svg"), int(size), int(size), _clean_cls(cls),
    )
