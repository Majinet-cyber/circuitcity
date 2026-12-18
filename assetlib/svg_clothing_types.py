"""Clothing styles for the step-by-step clothing stock-in (owner request 2026-12-18).

Original Emajinet drawings, same 64x64 flat style as svg_sources.py and merged into
ILLUSTRATIONS there. Each style is drawn from its real silhouette (leg width and flare
for jeans, neckline and sleeves for tops, hem length for dresses) so the merchant can
tell them apart at a glance, not a letter in a circle.
"""

DENIM = ("#1d4ed8", "#1e3a8a", "#93c5fd")  # fill, waistband, stitching


def _jeans(outer: float, inner: float, colour=DENIM, knee=None, rips=False) -> str:
    """Two legs from a 28-wide waist (x 18..46). `outer`/`inner` are the left leg's hem edges;
    the right leg mirrors them. `knee` (outer, inner) adds a knee point for flared cuts."""
    fill, band, stitch = colour
    r = lambda x: 64 - x  # noqa: E731
    if knee:
        ko, ki = knee
        d = (f"M18 11L{ko} 40L{outer} 58L{inner} 58L{ki} 40L32 24L{r(ki)} 40L{r(inner)} 58"
             f"L{r(outer)} 58L{r(ko)} 40L46 11Z")
    else:
        d = f"M18 11L{outer} 58L{inner} 58L32 24L{r(inner)} 58L{r(outer)} 58L46 11Z"
    art = (f'<path d="{d}" fill="{fill}"/><rect x="18" y="6" width="28" height="5" rx="1" fill="{band}"/>'
           f'<path d="M32 11v13M21 13c3 4 7 4 9 1M43 13c-3 4-7 4-9 1" fill="none" stroke="{stitch}" stroke-width="1.2"/>'
           f'<rect x="30.5" y="7" width="3" height="3" rx=".6" fill="#facc15"/>')
    if rips:
        art += (f'<path d="M{outer + 3} 36h5M{outer + 4} 39h4M{r(outer) - 8} 44h5" stroke="#e0f2fe" '
                'stroke-width="1.6" stroke-linecap="round"/>')
    return art


TOP = "M20 8 8 15l5 11 6-3v33h26V23l6 3 5-11-12-7c-2 4-6 6-12 6s-10-2-12-6z"
LONG_SLEEVE = "M20 8 7 13 3 50h7l4-25v33h36V25l4 25h7l-4-37-13-5c-2 4-6 6-12 6s-10-2-12-6z"
TANK = "M22 7h5c0 6 2 9 5 9s5-3 5-9h5l1 13-3 4v34H23V24l-3-4z"


def _dress(hem: int, flare: int, fill: str, band: str, extra: str = "") -> str:
    """A dress with its hem at y=`hem` and `flare` px of skirt width each side beyond 16."""
    left, right = 16 - flare, 48 + flare
    return (f'<path d="M26 6h12l-1 6 3 8-4 2 {right - 36} {hem - 22}H{left}l{28 - left} {22 - hem}-4-2 3-8z" '
            f'fill="{fill}"/><rect x="24" y="20" width="16" height="3" fill="{band}"/>{extra}')


CLOTHING_TYPES = {
    # ------------------------------------------------------------ jeans
    "jeans": ("Jeans", "clothing", ["denim", "denim jeans"], _jeans(18, 30)),
    "jeans-skinny": ("Skinny jeans", "clothing", ["skinny jeans", "skinny"], _jeans(22, 29.5)),
    "jeans-slim": ("Slim fit jeans", "clothing", ["slim fit jeans", "slim jeans"], _jeans(20, 29.5)),
    "jeans-regular": ("Regular fit jeans", "clothing", ["regular fit jeans", "regular jeans"],
                      _jeans(18, 30, ("#2563eb", "#1e40af", "#bfdbfe"))),
    "jeans-straight": ("Straight leg jeans", "clothing", ["straight leg jeans", "straight jeans"],
                       _jeans(17.5, 30.5, ("#1e40af", "#172554", "#93c5fd"))),
    "jeans-bootcut": ("Bootcut jeans", "clothing", ["bootcut jeans", "flared jeans", "bootcut"],
                      _jeans(13, 30.5, knee=(20, 30))),
    "jeans-relaxed": ("Relaxed fit jeans", "clothing", ["relaxed fit jeans", "baggy jeans", "loose jeans"],
                      _jeans(13.5, 31, ("#3b82f6", "#1d4ed8", "#dbeafe"))),
    "jeans-ripped": ("Ripped jeans", "clothing", ["ripped jeans", "distressed jeans"],
                     _jeans(20, 29.5, ("#60a5fa", "#2563eb", "#eff6ff"), rips=True)),
    # ------------------------------------------------------------ tops
    "shirt": ("Shirt", "clothing", ["formal shirt", "button shirt", "dress shirt", "casual shirt"],
              f'<path d="{LONG_SLEEVE}" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.5"/>'
              '<path d="M25 8l7 8 7-8" fill="#e2e8f0" stroke="#94a3b8" stroke-width="1.5"/>'
              '<path d="M32 16v40" stroke="#94a3b8" stroke-width="1.2"/>'
              '<g fill="#64748b"><circle cx="32" cy="24" r="1"/><circle cx="32" cy="32" r="1"/>'
              '<circle cx="32" cy="40" r="1"/><circle cx="32" cy="48" r="1"/></g>'),
    "tshirt-vneck": ("V-neck T-shirt", "clothing", ["v-neck", "v neck"],
                     f'<path d="{TOP}" fill="#14b8a6"/><path d="M26 8l6 11 6-11" fill="#0f766e"/>'),
    "tshirt-henley": ("Henley", "clothing", ["henley shirt"],
                      f'<path d="{TOP}" fill="#a16207"/><path d="M26 9c2 3 4 4 6 4s4-1 6-4" fill="none" stroke="#713f12" stroke-width="2"/>'
                      '<path d="M32 13v12" stroke="#713f12" stroke-width="2"/>'
                      '<g fill="#fef3c7"><circle cx="32" cy="16" r="1"/><circle cx="32" cy="21" r="1"/></g>'),
    "tank-top": ("Tank top", "clothing", ["vest", "singlet", "sleeveless"],
                 f'<path d="{TANK}" fill="#f43f5e"/>'),
    "tshirt-long": ("Long sleeve T-shirt", "clothing", ["long sleeve tee", "long sleeve t-shirt"],
                    f'<path d="{LONG_SLEEVE}" fill="#6366f1"/>'
                    '<path d="M26 9c2 3 4 4 6 4s4-1 6-4" fill="none" stroke="#3730a3" stroke-width="2"/>'),
    # ------------------------------------------------------------ dresses (by hem length)
    "dress-mini": ("Mini dress", "clothing", ["mini dress"], _dress(40, 2, "#ec4899", "#9d174d")),
    "dress-midi": ("Midi dress", "clothing", ["midi dress"], _dress(50, 4, "#a855f7", "#6b21a8")),
    "dress-maxi": ("Maxi dress", "clothing", ["maxi dress", "long dress"], _dress(60, 6, "#0ea5e9", "#075985")),
    "dress-evening": ("Evening dress", "clothing", ["evening gown", "ball gown"],
                      _dress(60, 8, "#7f1d1d", "#450a0a",
                             '<g fill="#fde68a"><circle cx="27" cy="34" r="1"/><circle cx="36" cy="40" r="1"/>'
                             '<circle cx="24" cy="48" r="1"/><circle cx="40" cy="52" r="1"/></g>')),
    "dress-office": ("Office dress", "clothing", ["work dress", "sheath dress"],
                     '<path d="M26 6h12l-1 6 3 8-2 2 2 30H24l2-30-2-2 3-8z" fill="#334155"/>'
                     '<rect x="25" y="20" width="14" height="3" fill="#0f172a"/>'),
    "dress-casual": ("Casual dress", "clothing", ["sundress", "day dress"],
                     _dress(48, 5, "#f59e0b", "#b45309",
                            '<g fill="#fff7ed"><circle cx="28" cy="32" r="1.5"/><circle cx="36" cy="38" r="1.5"/>'
                            '<circle cx="26" cy="42" r="1.5"/><circle cx="38" cy="45" r="1.5"/></g>')),
    "dress-traditional": ("Traditional dress", "clothing", ["chitenje dress", "kitenge dress", "african print dress"],
                          _dress(58, 6, "#ea580c", "#7c2d12",
                                 '<path d="M14 40h36M12 48h40M11 55h42" stroke="#fde047" stroke-width="2.5"/>'
                                 '<g fill="#7c2d12"><circle cx="24" cy="44" r="1.5"/><circle cx="40" cy="44" r="1.5"/>'
                                 '<circle cx="32" cy="51" r="1.5"/></g>')),
    # ------------------------------------------------------------ fallback for any garment
    "hanger": ("Clothing item", "clothing", ["garment", "clothes"],
               '<path d="M32 18c0-6 8-6 8-1 0 3-3 4-6 6L8 40c-3 2-2 6 2 6h44c4 0 5-4 2-6L32 23" '
               'fill="none" stroke="#334155" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'),
}

# Which drawing each clothing style uses (keys are inventory.clothing_config subtypes).
SUBTYPE_ART = {
    "jeans": {"Skinny Jeans": "jeans-skinny", "Slim Fit": "jeans-slim", "Regular Fit": "jeans-regular",
              "Bootcut": "jeans-bootcut", "Straight Leg": "jeans-straight", "Relaxed Fit": "jeans-relaxed",
              "Ripped": "jeans-ripped"},
    "t-shirt": {"Crew Neck": "tshirt", "V-Neck": "tshirt-vneck", "Polo Shirt": "polo", "Henley": "tshirt-henley",
                "Tank Top": "tank-top", "Long Sleeve Tee": "tshirt-long"},
    "dress": {"Evening Dress": "dress-evening", "Casual Dress": "dress-casual", "Office Dress": "dress-office",
              "Traditional Dress": "dress-traditional", "Maxi Dress": "dress-maxi", "Mini Dress": "dress-mini",
              "Midi Dress": "dress-midi"},
    "shirt": {"Formal Shirt": "shirt", "Casual Shirt": "shirt", "Button-Up": "shirt", "Denim Shirt": "shirt",
              "Flannel": "shirt"},
}

# Item tiles (keys are inventory.clothing_config categories) -> drawing.
CATEGORY_ART = {
    "shirt": "shirt", "t-shirt": "tshirt", "blouse": "shirt", "trouser": "trousers", "jeans": "jeans",
    "shorts": "shorts", "skirt": "skirt", "leggings": "trousers", "dress": "dress", "suit": "suit",
    "jumpsuit": "dress", "jacket": "suit", "hoodie": "hoodie", "coat": "suit", "jersey": "tshirt",
    "underwear": "shorts", "sneaker": "sneaker", "boot": "shoe", "office-shoe": "shoe", "sports-shoe": "sneaker",
    "sandal": "sandal", "slides": "sandal", "heels": "shoe", "belt": "belt", "bag": "handbag", "handbag": "handbag",
    "schoolbag": "handbag", "cap": "cap", "socks": "socks", "watch": "watch", "luxury-watch": "watch",
    "tie": "shirt", "wallet": "handbag", "scarf": "hanger", "perfume": "hanger", "deodorant": "hanger",
    "bedsheet": "hanger", "pillowcase": "hanger", "duvet": "hanger", "towel": "hanger", "curtain": "hanger",
    "other": "hanger",
}
