"""
Real product photos for liquor / drinks shops (static/img/drinks, see CREDITS.md).

A picture is shown only when the product name clearly names that product; a
look-alike is never used for a different brand (Kuche Kuche does not get the
Carlsberg bottle). Only photos on a plain background are kept; everything else keeps the
drawn bottle shape.
"""
from __future__ import annotations

import re

from django.templatetags.static import static

# (pattern on "name brand", pattern that must NOT match, image slug). First match wins.
_RULES = [
    (r"jack\s*daniel", None, "jack-daniels"),
    (r"smirnoff", r"spin|ice|storm|guarana", "smirnoff"),
    (r"c[a]?rlsberg|calsberg", r"special|elephant|brew|export", "carlsberg"),
    (r"savanna.*dry|dry.*savanna", None, "savanna-dry"),
    (r"coca[\s-]*cola|\bcoke\b", r"\bcan\b", "coca-cola"),
]
_COMPILED = [(re.compile(p, re.I), re.compile(n, re.I) if n else None, slug) for p, n, slug in _RULES]


def image_slug(name: str, brand: str = "") -> str:
    text = f"{name or ''} {brand or ''}"
    for pat, neg, slug in _COMPILED:
        if pat.search(text) and not (neg and neg.search(text)):
            return slug
    return ""


def product_image(name: str, brand: str = "") -> str:
    slug = image_slug(name, brand)
    return static(f"img/drinks/{slug}.jpg") if slug else ""
