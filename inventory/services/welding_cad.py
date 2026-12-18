"""Welding design engine: real frames from real dimensions (owner, 2026-12-18).

"Most welders use guesswork." This builds the actual members of a bed, window grille or gate
from the dimensions the welder types, then derives everything from that geometry:

- a drawing of the real piece (3D view for beds, front elevation for grilles and gates),
- a cut list (profile, length, how many),
- a stock plan: which pieces come out of which 5.8 m / 6 m length (first-fit decreasing,
  3 mm saw kerf), with offcuts,
- weld joints, cuts, electrodes, cutting/flap discs, primer, paint, thinner, sheets, hinges,
- labour hours from the work content,
- a price from the workshop's own material costs (suggested prices are flagged; a missing
  price is unknown, never zero).

Every rule of thumb is listed in `ASSUMPTIONS` and shown to the welder.
All lengths are millimetres.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from html import escape

KERF = 3  # saw blade width per cut (mm)
CENT = Decimal("0.01")

ASSUMPTIONS = [
    "Saw cut (kerf) 3 mm; square/round tubes come in 5.8 m lengths, flat bar and angle in 6 m.",
    "Every piece is welded at both ends (2 joints per piece).",
    "Electrodes per joint: 1 for 25 mm and smaller, 2 up to 50 mm, 3 above. "
    "A 5 kg packet holds about 300 rods (2.5 mm) or 190 rods (3.2 mm).",
    "One 4-inch cutting disc per 25 cuts; one flap disc per 40 joints.",
    "Red-oxide primer one coat at 8 m² per litre; gloss two coats at 10 m² per litre; thinner 10% of paint.",
    "Labour: 30 min set-up, 4 min per cut, 8 min per joint (weld + grind), 10 min per m² painted.",
]

PROFILES = {
    # code: (label, kind, size mm, stock length mm)
    "TUBE_20x20": ("Square tube 20×20", "square", 20, 5800),
    "TUBE_25x25": ("Square tube 25×25", "square", 25, 5800),
    "TUBE_30x30": ("Square tube 30×30", "square", 30, 5800),
    "TUBE_40x40": ("Square tube 40×40", "square", 40, 5800),
    "TUBE_50x50": ("Square tube 50×50", "square", 50, 5800),
    "TUBE_60x60": ("Square tube 60×60", "square", 60, 5800),
    "TUBE_ROUND_20": ("Round tube 20", "round", 20, 5800),
    "TUBE_ROUND_25": ("Round tube 25", "round", 25, 5800),
    "TUBE_ROUND_32": ("Round tube 32", "round", 32, 5800),
    "FLAT_25x3": ("Flat bar 25×3", "flat", 25, 6000),
    "FLAT_40x3": ("Flat bar 40×3", "flat", 40, 6000),
    "ANGLE_25x25": ("Angle iron 25×25", "angle", 25, 6000),
    "ANGLE_30x30": ("Angle iron 30×30", "angle", 30, 6000),
    "ANGLE_40x40": ("Angle iron 40×40", "angle", 40, 6000),
    "RECT_40x20": ("Rectangular tube 40×20", "rect", 40, 5800),
    "RECT_50x25": ("Rectangular tube 50×25", "rect", 50, 5800),
    "RECT_60x40": ("Rectangular tube 60×40", "rect", 60, 5800),
    "TEE_25x25": ("T-section 25×25 (window)", "tee", 25, 6000),
    "FLAT_20x3": ("Flat bar 20×3", "flat", 20, 6000),
    "FLAT_50x5": ("Flat bar 50×5", "flat", 50, 6000),
}
PROFILE_COLOURS = ["#0f766e", "#2563eb", "#c2410c", "#7c3aed", "#be123c", "#4d7c0f"]

# Finish of the painted steel (drawing colour + which paint line). The technical drawing keeps
# its own dark dimension lines whatever the finish.
FINISHES = {
    "matte_black": ("Matte black", "#1f2937"),
    "charcoal": ("Charcoal", "#374151"),
    "white": ("White", "#e5e7eb"),
    "bronze": ("Bronze", "#7c5a3a"),
    "grey": ("Grey", "#6b7280"),
    "natural": ("Natural steel (clear lacquer)", "#8b9aa8"),
    "galvanised": ("Galvanised", "#a8b3bd"),
}
GLASS = {"clear": ("Clear glass", "#bfe3f5", 0.45), "frosted": ("Frosted glass", "#e2e8f0", 0.85),
         "none": ("No glass", "#ffffff", 0)}
TOPS = {"wood": ("Wood top", "#b07a46"), "glass": ("Glass top", "#bfe3f5"), "steel": ("Steel sheet top", "#94a3b8"),
        "none": ("No top", "#ffffff")}
UNITS = {"mm": 1, "cm": 10, "m": 1000}
FACT_LABELS = {"panes": "Glass panes", "opening": "Opening", "pane_size": "Each glass", "glass_m2": "Glass",
               "legs": "Legs", "top": "Top", "levels": "Shelves", "decks": "Decks", "rungs": "Ladder rungs",
               "top_deck": "Top deck", "doors": "Doors", "seat_h": "Seat height", "kind": "Type", "gate_len": "Gate length",
               "type": "Type", "leaves": "Leaves", "infill": "Infill", "posts": "Posts", "rail_len": "Rail length",
               "panels": "Panels", "panel_w": "Panel width", "load": "Load", "platform": "Platform",
               "pressure": "Water pressure", "tilt": "Tilt", "array": "Array", "slope": "Roof fall", "roof_m2": "Roof (m²)"}
# Designs that carry weight overhead or people: our numbers are a first estimate, never a verified design.
STRUCTURAL_NOTE = ("Preliminary estimate only. This piece carries people or weight overhead: sizes and "
                   "profiles must be checked by a qualified engineer before it is built.")


def _perimeter_m(code: str) -> float:
    _, kind, size, _ = PROFILES[code]
    s = size / 1000
    return {"square": 4 * s, "round": math.pi * s, "flat": 2 * s + 0.006, "angle": 4 * s,
            "rect": 3 * s, "tee": 4 * s}[kind]


# ------------------------------------------------------------------ parameters
@dataclass
class Param:
    key: str
    label: str
    default: object
    kind: str = "mm"  # mm | count | profile | choice | pct
    lo: float = 0
    hi: float = 0
    choices: tuple = ()
    hint: str = ""


DESIGNS = {
    "bed": {
        "name": "Bed frame", "icon": "bi-hospital",
        "params": [
            Param("length", "Mattress length", 1900, "mm", 1500, 2400, hint="Single/double 1900, queen/king 2000"),
            Param("width", "Mattress width", 1370, "mm", 750, 2000, hint="Single 900 · double 1370 · queen 1520 · king 1830"),
            Param("leg_height", "Frame height (to slats)", 350, "mm", 150, 700),
            Param("head_height", "Headboard height (from floor)", 1100, "mm", 0, 1800, hint="0 for no headboard"),
            Param("foot_height", "Footboard height (from floor)", 500, "mm", 0, 1200, hint="0 for no footboard"),
            Param("slats", "Slats", 10, "count", 4, 30),
            Param("head_bars", "Headboard bars", 5, "count", 0, 30),
            Param("frame", "Frame profile", "TUBE_40x40", "profile"),
            Param("slat_profile", "Slat profile", "TUBE_25x25", "profile"),
            Param("bar_profile", "Bar profile", "TUBE_20x20", "profile"),
        ],
    },
    "window": {
        "name": "Window grille / burglar bars", "icon": "bi-grid-3x3",
        "params": [
            Param("width", "Opening width", 1200, "mm", 300, 4000),
            Param("height", "Opening height", 1200, "mm", 300, 3000),
            Param("spacing", "Gap between bars", 120, "mm", 60, 250, hint="120 mm keeps hands and heads out"),
            Param("rails", "Cross rails", 2, "count", 0, 6),
            Param("lugs", "Fixing lugs", 6, "count", 0, 20),
            Param("frame", "Frame profile", "TUBE_25x25", "profile"),
            Param("bar_profile", "Bar profile", "TUBE_20x20", "profile"),
        ],
    },
    "gate": {
        "name": "Swing gate", "icon": "bi-door-open",
        "params": [
            Param("width", "Opening width", 3000, "mm", 800, 8000),
            Param("height", "Gate height", 1800, "mm", 900, 3000),
            Param("leaves", "Leaves", 2, "choice", choices=(1, 2)),
            Param("spacing", "Gap between bars", 120, "mm", 60, 300),
            Param("sheet_height", "Sheet cladding at the bottom", 900, "mm", 0, 3000, hint="0 for bars only"),
            Param("frame", "Frame profile", "TUBE_50x50", "profile"),
            Param("bar_profile", "Bar profile", "TUBE_25x25", "profile"),
        ],
    },
    "steel_window": {
        "name": "Steel window (glazed)", "icon": "bi-window",
        "params": [
            Param("width", "Width", 1200, "mm", 300, 6000),
            Param("height", "Height", 1200, "mm", 300, 4000, hint="Overall, including any arch"),
            Param("cols", "Panes across", 2, "count", 1, 12),
            Param("rows", "Panes down", 1, "count", 1, 12),
            Param("opening", "Opening type", "casement", "option",
                  choices=("fixed", "casement", "sliding", "awning")),
            Param("openers", "Opening sections", 2, "count", 0, 48, hint="How many panes open (0 = all fixed)"),
            Param("arched", "Arched top", "no", "option", choices=("no", "yes")),
            Param("glass", "Glass", "clear", "option", choices=("clear", "frosted", "none")),
            Param("glass_mm", "Glass thickness", 4, "count", 3, 12),
            Param("frame", "Frame profile", "TUBE_25x25", "profile"),
            Param("divider", "Mullion / transom profile", "TEE_25x25", "profile"),
            Param("sash", "Opening sash profile", "ANGLE_25x25", "profile"),
        ],
    },
    "table": {
        "name": "Table / desk / bench", "icon": "bi-table",
        "params": [
            Param("length", "Length", 1200, "mm", 300, 4000),
            Param("width", "Depth", 600, "mm", 250, 1500),
            Param("height", "Height", 750, "mm", 250, 1200, hint="Coffee 450 · dining 750 · console 800 · bar 1050"),
            Param("top", "Top", "wood", "option", choices=("wood", "glass", "steel", "none")),
            Param("top_mm", "Top thickness", 25, "count", 4, 60, hint="Wood 18–40 · glass 8–12"),
            Param("shelf", "Lower shelf", "no", "option", choices=("no", "yes")),
            Param("legs", "Legs", 4, "count", 4, 8),
            Param("frame", "Leg & rail profile", "TUBE_40x40", "profile"),
        ],
    },
    "shelf": {
        "name": "Shelving / rack / TV stand", "icon": "bi-bookshelf",
        "params": [
            Param("width", "Width", 900, "mm", 300, 3000),
            Param("depth", "Depth", 350, "mm", 200, 900),
            Param("height", "Height", 1800, "mm", 300, 2700),
            Param("shelves", "Shelves", 5, "count", 1, 12),
            Param("top", "Shelf boards", "wood", "option", choices=("wood", "glass", "steel", "none")),
            Param("top_mm", "Board thickness", 18, "count", 4, 40),
            Param("brace", "Back cross-brace", "yes", "option", choices=("no", "yes")),
            Param("frame", "Upright profile", "TUBE_25x25", "profile"),
            Param("rail", "Shelf rail profile", "ANGLE_25x25", "profile"),
        ],
    },
    "bunk_bed": {
        "name": "Bunk bed", "icon": "bi-layers", "structural": True,
        "params": [
            Param("length", "Mattress length", 1900, "mm", 1500, 2200),
            Param("width", "Mattress width", 900, "mm", 750, 1370, hint="Single 900 · three-quarter 1070"),
            Param("bottom_h", "Bottom deck height", 300, "mm", 150, 600),
            Param("deck_gap", "Deck to deck", 1000, "mm", 800, 1400, hint="Room to sit up on the lower bed: 900 or more"),
            Param("guard_h", "Top guard rail height", 400, "mm", 250, 600, hint="At least 160 mm above the mattress"),
            Param("slats", "Slats per deck", 10, "count", 4, 24),
            Param("rung_gap", "Ladder rung spacing", 280, "mm", 200, 350),
            Param("frame", "Post & rail profile", "TUBE_40x40", "profile"),
            Param("slat_profile", "Slat profile", "TUBE_25x25", "profile"),
            Param("rung_profile", "Ladder rung profile", "TUBE_ROUND_25", "profile"),
        ],
    },
    "wardrobe": {
        "name": "Wardrobe / cabinet / locker", "icon": "bi-door-closed",
        "params": [
            Param("width", "Width", 1200, "mm", 400, 3000),
            Param("depth", "Depth", 550, "mm", 300, 800),
            Param("height", "Height", 2000, "mm", 600, 2600),
            Param("doors", "Doors", 2, "count", 0, 6),
            Param("shelves", "Shelves", 4, "count", 0, 10),
            Param("hanging", "Hanging rail", "yes", "option", choices=("no", "yes")),
            Param("cladding", "Steel sheet sides, back & top", "yes", "option", choices=("no", "yes")),
            Param("top", "Shelf boards", "wood", "option", choices=("wood", "steel", "glass")),
            Param("top_mm", "Shelf thickness", 18, "count", 4, 40),
            Param("frame", "Frame profile", "TUBE_25x25", "profile"),
            Param("door_profile", "Door frame profile", "TUBE_20x20", "profile"),
        ],
    },
    "chair": {
        "name": "Chair / stool / bar stool", "icon": "bi-person-workspace",
        "params": [
            Param("seat_w", "Seat width", 450, "mm", 300, 700),
            Param("seat_d", "Seat depth", 450, "mm", 300, 650),
            Param("seat_h", "Seat height", 450, "mm", 300, 850, hint="Dining 450 · counter 650 · bar 750"),
            Param("back_h", "Back height (from floor)", 850, "mm", 0, 1300, hint="0 for a stool"),
            Param("footrest", "Footrest ring", "no", "option", choices=("no", "yes")),
            Param("top", "Seat", "wood", "option", choices=("wood", "steel")),
            Param("top_mm", "Seat thickness", 18, "count", 3, 40),
            Param("frame", "Frame profile", "TUBE_25x25", "profile"),
        ],
    },
    "sliding_gate": {
        "name": "Sliding gate", "icon": "bi-arrow-left-right",
        "params": [
            Param("width", "Opening width", 4000, "mm", 1500, 10000),
            Param("height", "Gate height", 1800, "mm", 1000, 3000),
            Param("kind", "Type", "track", "option", choices=("track", "cantilever"),
                  hint="Track: wheels on a ground rail. Cantilever: no rail across the opening, longer gate"),
            Param("spacing", "Gap between bars", 120, "mm", 60, 300),
            Param("sheet_height", "Sheet cladding at the bottom", 900, "mm", 0, 3000, hint="0 for bars only"),
            Param("motor", "Ready for a motor (gear rack)", "no", "option", choices=("no", "yes")),
            Param("frame", "Frame profile", "TUBE_50x50", "profile"),
            Param("bar_profile", "Bar profile", "TUBE_25x25", "profile"),
        ],
    },
    "door": {
        "name": "Security / French / double door", "icon": "bi-door-open",
        "params": [
            Param("width", "Opening width", 900, "mm", 600, 3000),
            Param("height", "Opening height", 2100, "mm", 1800, 3000),
            Param("leaves", "Leaves", 1, "choice", choices=(1, 2)),
            Param("style", "Infill", "bars", "option", choices=("bars", "sheet", "glass", "half"),
                  hint="half = sheet below the lock rail, bars above"),
            Param("spacing", "Gap between bars", 110, "mm", 60, 200),
            Param("glass_mm", "Glass thickness", 6, "count", 4, 12),
            Param("frame", "Door frame profile", "ANGLE_40x40", "profile"),
            Param("leaf_profile", "Door leaf profile", "TUBE_40x40", "profile"),
            Param("bar_profile", "Bar profile", "TUBE_20x20", "profile"),
        ],
    },
    "railing": {
        "name": "Stair / balcony railing", "icon": "bi-distribute-horizontal", "structural": True,
        "params": [
            Param("length", "Run length (along the floor)", 3000, "mm", 500, 20000),
            Param("height", "Railing height", 1000, "mm", 700, 1300, hint="Balconies 1000–1100 mm"),
            Param("kind", "Where", "balcony", "option", choices=("balcony", "stair")),
            Param("pitch", "Stair angle (degrees)", 35, "count", 20, 45),
            Param("spacing", "Gap between bars", 100, "mm", 60, 200, hint="100 mm or less where children are"),
            Param("post_every", "Post every", 1200, "mm", 600, 2000),
            Param("handrail", "Handrail profile", "TUBE_ROUND_32", "profile"),
            Param("frame", "Post & bottom rail profile", "TUBE_40x40", "profile"),
            Param("bar_profile", "Bar profile", "TUBE_20x20", "profile"),
        ],
    },
    "fence": {
        "name": "Fencing panels", "icon": "bi-bricks",
        "params": [
            Param("length", "Fence length", 10000, "mm", 1000, 200000),
            Param("height", "Height above ground", 1800, "mm", 600, 3000),
            Param("panel_w", "Panel width (post to post)", 2400, "mm", 1200, 3000),
            Param("infill", "Infill", "bars", "option", choices=("bars", "mesh", "palisade")),
            Param("spacing", "Gap between bars / pales", 110, "mm", 50, 250),
            Param("rails", "Rails per panel", 2, "count", 2, 4),
            Param("bury", "Post depth in the ground", 600, "mm", 300, 1000),
            Param("frame", "Post profile", "TUBE_60x60", "profile"),
            Param("rail", "Rail profile", "RECT_40x20", "profile"),
            Param("bar_profile", "Bar / pale profile", "TUBE_20x20", "profile"),
        ],
    },
    "tank_stand": {
        "name": "Water-tank stand", "icon": "bi-droplet", "structural": True,
        "params": [
            Param("tank", "Tank size (litres)", "2500", "option", choices=("1000", "2000", "2500", "5000", "10000")),
            Param("height", "Stand height", 3000, "mm", 1000, 9000, hint="Each 1 m of height adds about 0.1 bar of pressure"),
            Param("brace_every", "Bracing level every", 1000, "mm", 600, 2000),
            Param("deck", "Platform deck", "steel", "option", choices=("steel", "wood")),
            Param("frame", "Leg profile", "TUBE_60x60", "profile"),
            Param("beam", "Platform beam profile", "RECT_60x40", "profile"),
            Param("brace", "Bracing profile", "ANGLE_40x40", "profile"),
        ],
    },
    "solar_mount": {
        "name": "Solar panel mounting frame", "icon": "bi-sun", "structural": True,
        "params": [
            Param("panels", "Panels", 6, "count", 1, 60),
            Param("rows", "Rows (panels up the slope)", 1, "count", 1, 3),
            Param("tilt", "Tilt (degrees)", 15, "count", 5, 45, hint="About the latitude: 12–17° in Malawi, facing north"),
            Param("panel_l", "Panel length", 1722, "mm", 1000, 2400),
            Param("panel_w", "Panel width", 1134, "mm", 600, 1400),
            Param("front_h", "Front edge height", 500, "mm", 150, 2500),
            Param("rail", "Panel rail profile", "ANGLE_40x40", "profile"),
            Param("frame", "Leg & rafter profile", "TUBE_40x40", "profile"),
        ],
    },
    "shelter": {
        "name": "Carport / canopy / pergola", "icon": "bi-house", "structural": True,
        "params": [
            Param("kind", "Type", "carport", "option", choices=("carport", "canopy", "pergola"),
                  hint="Canopy: fixed to a wall at the back, posts at the front only"),
            Param("width", "Width", 5500, "mm", 1500, 15000, hint="One car about 3000, two cars 5500"),
            Param("depth", "Depth", 5500, "mm", 1000, 10000),
            Param("height", "Height (low side)", 2400, "mm", 2000, 4000),
            Param("fall", "Roof fall (high side higher by)", 600, "mm", 0, 1500, hint="Rain runs off: at least 5°"),
            Param("post_every", "Post every", 3000, "mm", 1500, 5000),
            Param("purlin_every", "Purlin / slat every", 900, "mm", 150, 1200, hint="Roof sheets 900–1200 · pergola slats 300"),
            Param("gutter", "Gutter", "yes", "option", choices=("no", "yes")),
            Param("frame", "Post profile", "TUBE_60x60", "profile"),
            Param("beam", "Beam & rafter profile", "RECT_60x40", "profile"),
            Param("purlin", "Purlin / slat profile", "RECT_50x25", "profile"),
        ],
    },
}
# Every design can be painted in a finish.
for _spec in DESIGNS.values():
    _spec["params"].append(Param("finish", "Finish", "matte_black", "option", choices=tuple(FINISHES)))


def clean_params(design: str, data) -> tuple[dict, list[str]]:
    """Read and clamp inputs; returns (values, notes about anything adjusted)."""
    spec = DESIGNS[design]
    values, notes = {}, []
    unit = (data.get("units") if data is not None else None) or "mm"
    scale = UNITS.get(unit, 1)
    values["units"] = unit if unit in UNITS else "mm"
    for p in spec["params"]:
        raw = (data.get(p.key) if data is not None else None)
        if p.kind == "profile":
            values[p.key] = raw if raw in PROFILES else p.default
            continue
        if p.kind == "option":
            values[p.key] = raw if raw in p.choices else p.default
            continue
        if p.kind == "mm" and scale != 1 and raw not in (None, ""):
            # typed in cm or m: everything inside stays millimetres
            try:
                raw = float(str(raw).replace(",", "")) * scale
            except ValueError:
                pass
        if p.kind == "choice":
            try:
                v = int(raw)
            except (TypeError, ValueError):
                v = p.default
            values[p.key] = v if v in p.choices else p.default
            continue
        try:
            v = float(str(raw).replace(",", "")) if raw not in (None, "") else float(p.default)
        except ValueError:
            v = float(p.default)
            notes.append(f"{p.label}: not a number, used {p.default}.")
        if not math.isfinite(v):
            v = float(p.default)
        if v < p.lo or v > p.hi:
            nv = min(max(v, p.lo), p.hi)
            notes.append(f"{p.label}: kept within {p.lo:g}–{p.hi:g} ({nv:g}).")
            v = nv
        values[p.key] = int(round(v))
    return values, notes


# ------------------------------------------------------------------ geometry
@dataclass
class Member:
    name: str
    code: str
    length: int
    segs: list = field(default_factory=list)  # [((x,y,z),(x,y,z)), ...] one per piece
    path: list | None = None  # drawn as this polyline instead (rolled / curved pieces)

    @property
    def qty(self) -> int:
        return len(self.segs)


def _bars(span: int, spacing: int, size: int) -> list[float]:
    """Centre positions of bars across `span` so no clear gap exceeds `spacing`."""
    n = max(0, math.ceil((span + 0) / (spacing + size)) - 1)
    return [span * (i + 1) / (n + 1) for i in range(n)]


def build_bed(v: dict) -> tuple[list[Member], list[dict], dict]:
    L, W, h, H, F = v["length"], v["width"], v["leg_height"], v["head_height"], v["foot_height"]
    fr = v["frame"]
    a = PROFILES[fr][2]
    m = []
    m.append(Member("Side rail", fr, L, [((0, 0, h), (L, 0, h)), ((0, W, h), (L, W, h))]))
    m.append(Member("End rail", fr, W - 2 * a, [((0, 0, h), (0, W, h)), ((L, 0, h), (L, W, h))]))
    head_post = max(H, h)
    foot_post = max(F, h)
    m.append(Member("Head post" if H > h else "Leg", fr, head_post, [((0, 0, 0), (0, 0, head_post)), ((0, W, 0), (0, W, head_post))]))
    m.append(Member("Foot post" if F > h else "Leg", fr, foot_post, [((L, 0, 0), (L, 0, foot_post)), ((L, W, 0), (L, W, foot_post))]))
    if W >= 1200:  # wide beds sag without a centre rail and leg
        m.append(Member("Centre rail", fr, L - 2 * a, [((0, W / 2, h), (L, W / 2, h))]))
        m.append(Member("Centre leg", fr, h - a, [((L / 2, W / 2, 0), (L / 2, W / 2, h))]))
    xs = [L * (i + 1) / (v["slats"] + 1) for i in range(v["slats"])]
    m.append(Member("Slat", v["slat_profile"], W - 2 * a, [((x, 0, h), (x, W, h)) for x in xs]))
    if H > h + 100:
        m.append(Member("Headboard top rail", fr, W - 2 * a, [((0, 0, H), (0, W, H))]))
        if v["head_bars"] and H - h - a >= 200:
            ys = [W * (i + 1) / (v["head_bars"] + 1) for i in range(v["head_bars"])]
            m.append(Member("Headboard bar", v["bar_profile"], H - h - a, [((0, y, h), (0, y, H)) for y in ys]))
    if F > h + 100:
        m.append(Member("Footboard top rail", fr, W - 2 * a, [((L, 0, F), (L, W, F))]))
        nb = max(0, round(v["head_bars"] * 0.6)) if F - h - a >= 200 else 0  # no stubby bars on a low footboard
        if nb:
            ys = [W * (i + 1) / (nb + 1) for i in range(nb)]
            m.append(Member("Footboard bar", v["bar_profile"], F - h - a, [((L, y, h), (L, y, F)) for y in ys]))
    dims = [{"label": f"{L} mm", "a": (0, -1, 0), "b": (L, -1, 0)}, {"label": f"{W} mm", "a": (L + 1, 0, 0), "b": (L + 1, W, 0)},
            {"label": f"{head_post} mm", "a": (0, -1, 0), "b": (0, -1, head_post)}]
    return [x for x in m if x.qty and x.length > 0], [], {"view": "iso", "dims": dims, "box": (L, W, max(head_post, foot_post))}


def build_window(v: dict) -> tuple[list[Member], list[dict], dict]:
    W, H = v["width"], v["height"]
    fr, bp = v["frame"], v["bar_profile"]
    a = PROFILES[fr][2]
    b = PROFILES[bp][2]
    m = [Member("Frame top/bottom", fr, W, [((0, 0, 0), (W, 0, 0)), ((0, H, 0), (W, H, 0))]),
         Member("Frame side", fr, H - 2 * a, [((0, 0, 0), (0, H, 0)), ((W, 0, 0), (W, H, 0))])]
    xs = _bars(W - 2 * a, v["spacing"], b)
    m.append(Member("Vertical bar", bp, H - 2 * a, [((a + x, 0, 0), (a + x, H, 0)) for x in xs]))
    ys = [H * (i + 1) / (v["rails"] + 1) for i in range(v["rails"])]
    m.append(Member("Cross rail", bp, W - 2 * a, [((0, y, 0), (W, y, 0)) for y in ys]))
    lugs = []
    if v["lugs"]:
        m.append(Member("Fixing lug", "FLAT_25x3", 100, [((0, 0, 0), (0, 0, 0))] * v["lugs"]))
    dims = [{"label": f"{W} mm", "a": (0, -1, 0), "b": (W, -1, 0)}, {"label": f"{H} mm", "a": (-1, 0, 0), "b": (-1, H, 0)}]
    return [x for x in m if x.qty and x.length > 0], lugs, {"view": "front", "dims": dims, "box": (W, H, 0)}


def build_gate(v: dict) -> tuple[list[Member], list[dict], dict]:
    W, H, n = v["width"], v["height"], v["leaves"]
    fr, bp = v["frame"], v["bar_profile"]
    a = PROFILES[fr][2]
    b = PROFILES[bp][2]
    gap = 10
    lw = (W - gap * (n + 1)) / n
    S = min(v["sheet_height"], H - 2 * a - 100) if v["sheet_height"] else 0
    tops, sides, mids, bars = [], [], [], []
    for i in range(n):
        x0 = gap + i * (lw + gap)
        x1 = x0 + lw
        tops += [((x0, 0, 0), (x1, 0, 0)), ((x0, H, 0), (x1, H, 0))]
        sides += [((x0, 0, 0), (x0, H, 0)), ((x1, 0, 0), (x1, H, 0))]
        mid_y = S if S else H / 2
        mids.append(((x0, mid_y, 0), (x1, mid_y, 0)))
        for x in _bars(lw - 2 * a, v["spacing"], b):
            bars.append(((x0 + a + x, mid_y if S else 0, 0), (x0 + a + x, H, 0)))
    m = [Member("Frame top/bottom", fr, round(lw), tops), Member("Frame stile", fr, H - 2 * a, sides),
         Member("Mid rail", fr, round(lw - 2 * a), mids),
         Member("Vertical bar", bp, round((H - a - S) if S else H - 2 * a), bars)]
    sheets = []
    if S:
        sheets.append({"name": "Sheet cladding", "w": lw - 2 * a, "h": S - a, "qty": n})
    dims = [{"label": f"{W} mm", "a": (0, -1, 0), "b": (W, -1, 0)}, {"label": f"{H} mm", "a": (-1, 0, 0), "b": (-1, H, 0)}]
    return [x for x in m if x.qty and x.length > 0], sheets, {"view": "front", "dims": dims, "box": (W, H, 0), "sheet_h": S,
                                                               "leaves": [(gap + i * (lw + gap), lw) for i in range(n)]}


def _rect(x0, y0, x1, y1, z=0):
    return [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]


def build_steel_window(v: dict) -> tuple[list[Member], list[dict], dict]:
    """Glazed steel window: outer frame, mullions and transoms make rows x columns of glass panes;
    some panes open (casement / awning / sliding sashes). Glass panes are glass, not security bars."""
    W, H, cols, rows = v["width"], v["height"], v["cols"], v["rows"]
    fr, dv, sp = v["frame"], v["divider"], v["sash"]
    a, d, s = PROFILES[fr][2], PROFILES[dv][2], PROFILES[sp][2]
    notes = []
    arched = v["arched"] == "yes"
    rise = W / 2 if arched else 0
    if arched and H - rise < 300:
        notes.append("Too low for a full arch at this width: drawn without the arch.")
        arched, rise = False, 0
    Hr = H - rise  # height of the rectangular part
    pw = ((W - 2 * a) - (cols - 1) * d) / cols  # clear pane width
    ph = ((Hr - 2 * a) - (rows - 1) * d) / rows  # clear pane height
    if pw < 120 or ph < 120:
        raise ValueError("Panes would be smaller than 120 mm. Use fewer panes or a bigger window.")
    m = [Member("Frame bottom" if arched else "Frame top/bottom", fr, W,
                [((0, 0, 0), (W, 0, 0))] + ([] if arched else [((0, Hr, 0), (W, Hr, 0))])),
         Member("Frame side", fr, round(Hr - (a if arched else 2 * a)), [((0, 0, 0), (0, Hr, 0)), ((W, 0, 0), (W, Hr, 0))])]
    if arched:
        r = W / 2
        pts = [(r - r * math.cos(math.pi * i / 24), Hr + r * math.sin(math.pi * i / 24), 0) for i in range(25)]
        m.append(Member("Arch (rolled to radius)", fr, round(math.pi * (r - a / 2)), [(pts[0], pts[-1])], path=pts))
        m.append(Member("Arch springing bar", dv, round(W - 2 * a), [((0, Hr, 0), (W, Hr, 0))]))
    xs = [a + (i + 1) * pw + i * d + d / 2 for i in range(cols - 1)]
    ys = [a + (j + 1) * ph + j * d + d / 2 for j in range(rows - 1)]
    m.append(Member("Mullion (upright divider)", dv, round(Hr - 2 * a), [((x, a, 0), (x, Hr - a, 0)) for x in xs]))
    tsegs = []
    for y in ys:
        for i in range(cols):
            x0 = a + i * (pw + d)
            tsegs.append(((x0, y, 0), (x0 + pw, y, 0)))
    m.append(Member("Transom (cross divider)", dv, round(pw), tsegs))

    panes = [(a + i * (pw + d), a + j * (ph + d)) for j in range(rows) for i in range(cols)]
    opening = v["opening"]
    n_open = 0 if opening == "fixed" else min(v["openers"], len(panes))
    if opening != "fixed" and v["openers"] > len(panes):
        notes.append(f"Only {len(panes)} panes: {len(panes)} can open.")
    # openers: bottom row first, from the outside in (how welders usually lay them out)
    order = sorted(range(len(panes)), key=lambda k: (k // cols, abs((k % cols) - (cols - 1) / 2)))
    open_idx = set(order[:n_open])
    sash_w, sash_h = round(pw - 6), round(ph - 6)  # 3 mm gap all round
    sash_long, sash_short, marks = [], [], []
    for k in sorted(open_idx):
        x0, y0 = panes[k]
        x0 += 3
        y0 += 3
        sash_long += [((x0, y0, 0), (x0 + sash_w, y0, 0)), ((x0, y0 + sash_h, 0), (x0 + sash_w, y0 + sash_h, 0))]
        sash_short += [((x0, y0, 0), (x0, y0 + sash_h, 0)), ((x0 + sash_w, y0, 0), (x0 + sash_w, y0 + sash_h, 0))]
        if opening == "casement":  # architectural mark: lines meet at the hinge side
            marks.append([(x0 + sash_w, y0, 0), (x0, y0 + sash_h / 2, 0), (x0 + sash_w, y0 + sash_h, 0)])
        elif opening == "awning":  # hinged at the top
            marks.append([(x0, y0, 0), (x0 + sash_w / 2, y0 + sash_h, 0), (x0 + sash_w, y0, 0)])
        else:  # sliding: arrow
            marks.append([(x0 + sash_w * 0.25, y0 + sash_h / 2, 0), (x0 + sash_w * 0.75, y0 + sash_h / 2, 0)])
    if open_idx:
        m.append(Member("Sash rail", sp, sash_w, sash_long))
        m.append(Member("Sash stile", sp, sash_h, sash_short))

    glass, panels, extras = v["glass"], [], []
    gw, gh = round(pw - 4), round(ph - 4)  # glass sits 2 mm clear of the steel each side
    area = len(panes) * gw * gh / 1e6
    edge = len(panes) * 2 * (gw + gh) / 1000
    for x0, y0 in panes:
        panels.append({"poly": _rect(x0, y0, x0 + pw, y0 + ph), "kind": "glass_" + glass})
    if arched:
        r = W / 2
        fan = [(r - (r - a) * math.cos(math.pi * i / 24), Hr + (r - a) * math.sin(math.pi * i / 24), 0) for i in range(25)]
        panels.append({"poly": fan, "kind": "glass_" + glass})
        area += math.pi * (r - a) ** 2 / 2 / 1e6
        edge += (math.pi * (r - a) + 2 * (r - a)) / 1000
    if glass != "none":
        t = v["glass_mm"]
        extras.append(("GLASS_%dMM_M2" % t, f"{GLASS[glass][0]} {t} mm", round(area, 2), "m²",
                       f"{len(panes)} pane(s) of {gw}×{gh} mm" + (" + arched fanlight (cut to template)" if arched else "")))
        extras.append(("SILICONE_TUBE", "Glazing silicone", round(edge / 8, 3), "tube", "about 8 m of glass edge per tube"))
    if n_open:
        if opening == "casement":
            extras += [("HINGE_WINDOW", "Window hinge (pair)", n_open, "pair", "one pair per opening sash"),
                       ("WINDOW_HANDLE", "Window handle / stay", n_open, "piece", "")]
        elif opening == "awning":
            extras += [("HINGE_WINDOW", "Window hinge (pair)", n_open, "pair", "top-hung"),
                       ("WINDOW_STAY", "Awning stay arm", n_open, "piece", "")]
        else:
            extras += [("SLIDING_ROLLER", "Sliding roller", 2 * n_open, "piece", "two per sash"),
                       ("WINDOW_LOCK", "Sliding window lock", n_open, "piece", "")]
            m.append(Member("Sliding track", "FLAT_20x3", round(W - 2 * a), [((a, a / 2, 0), (W - a, a / 2, 0)),
                                                                            ((a, Hr - a / 2, 0), (W - a, Hr - a / 2, 0))]))
    lugs = 2 * (math.ceil(W / 600) + math.ceil(Hr / 600))
    m.append(Member("Fixing lug", "FLAT_25x3", 100, [((0, 0, 0), (0, 0, 0))] * lugs))
    dims = [{"label": f"{W} mm", "a": (0, -1, 0), "b": (W, -1, 0)}, {"label": f"{H} mm", "a": (-1, 0, 0), "b": (-1, H, 0)}]
    if cols > 1 or rows > 1:
        dims.append({"label": f"pane {round(pw)}×{round(ph)}", "a": (a, Hr + rise + 1, 0), "b": (a + pw, Hr + rise + 1, 0)})
    view = {"view": "front", "dims": dims, "box": (W, H, 0), "panels": panels, "marks": marks, "extras": extras,
            "notes": notes, "facts": {"panes": len(panes), "opening": n_open, "pane_size": f"{gw}×{gh} mm",
                                      "glass_m2": round(area, 2)}}
    return [x for x in m if x.qty and x.length > 0], [], view


def build_table(v: dict) -> tuple[list[Member], list[dict], dict]:
    """Table, desk, console, bench: legs, top rails (apron), optional lower shelf, top board."""
    L, D, H = v["length"], v["width"], v["height"]
    fr = v["frame"]
    a = PROFILES[fr][2]
    t = v["top_mm"] if v["top"] != "none" else 0
    h = H - t  # legs stop under the top
    legs = max(4, v["legs"] - v["legs"] % 2)
    per_side = legs // 2
    xs = [L * i / (per_side - 1) for i in range(per_side)] if per_side > 1 else [0]
    xs = [min(max(x, 0), L) for x in xs]
    m = [Member("Leg", fr, round(h - a), [((x, y, 0), (x, y, h - a)) for x in xs for y in (0, D)]),
         Member("Long top rail", fr, L, [((0, 0, h - a / 2), (L, 0, h - a / 2)), ((0, D, h - a / 2), (L, D, h - a / 2))]),
         Member("Short top rail", fr, round(D - 2 * a), [((x, 0, h - a / 2), (x, D, h - a / 2)) for x in xs])]
    panels, extras, sheets = [], [], []
    if v["shelf"] == "yes":
        z = min(200, h / 3)
        m.append(Member("Shelf rail (long)", fr, round(L - 2 * a), [((0, 0, z), (L, 0, z)), ((0, D, z), (L, D, z))]))
        m.append(Member("Shelf rail (short)", fr, round(D - 2 * a), [((0, 0, z), (0, D, z)), ((L, 0, z), (L, D, z))]))
        panels.append({"poly": _rect(0, 0, L, D, z), "kind": "top_" + (v["top"] if v["top"] != "none" else "steel")})
        _top_lines(extras, sheets, v["top"] if v["top"] != "none" else "steel", L - 2 * a, D - 2 * a, v["top_mm"], "shelf")
    if v["top"] != "none":
        panels.append({"poly": _rect(-10, -10, L + 10, D + 10, h), "kind": "top_" + v["top"]})
        _top_lines(extras, sheets, v["top"], L + 20, D + 20, v["top_mm"], "top")
    extras.append(("LEG_CAP", "Leg cap / foot", legs, "piece", "protects the floor"))
    dims = [{"label": f"{L} mm", "a": (0, -1, 0), "b": (L, -1, 0)}, {"label": f"{D} mm", "a": (L + 1, 0, 0), "b": (L + 1, D, 0)},
            {"label": f"{H} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return [x for x in m if x.qty and x.length > 0], sheets, {
        "view": "iso", "dims": dims, "box": (L, D, H), "panels": panels, "extras": extras,
        "facts": {"legs": legs, "top": TOPS[v["top"]][0]}}


def _top_lines(extras, sheets, kind, w, d, thick, where):
    area = round(w * d / 1e6, 4)  # rounded once on the total, not per board
    if kind == "wood":
        extras.append(("TIMBER_BOARD_M2", f"Wood board {thick} mm", area, "m²", f"{where} {round(w)}×{round(d)} mm"))
        extras.append(("SCREW_BOX", "Wood screws (box)", 1, "box", "fix the board from below"))
    elif kind == "glass":
        extras.append(("GLASS_%dMM_M2" % thick, f"Toughened glass {thick} mm", area, "m²",
                       f"{where} {round(w)}×{round(d)} mm, edges polished"))
        extras.append(("GLASS_PAD", "Rubber glass pads", 4, "piece", ""))
    elif kind == "steel":
        sheets.append({"name": f"Steel {where}", "w": w, "h": d, "qty": 1, "code": "SHEET_1.5", "label": "Sheet 1.5 mm (2.4×1.2 m)"})


def build_shelf(v: dict) -> tuple[list[Member], list[dict], dict]:
    """Bookshelf, kitchen shelving, shoe rack, TV stand, display rack: 4 uprights + shelf frames."""
    W, D, H, n = v["width"], v["depth"], v["height"], v["shelves"]
    fr, rl = v["frame"], v["rail"]
    a = PROFILES[fr][2]
    zs = [100 + (H - 100) * i / max(n - 1, 1) for i in range(n)] if n > 1 else [H]
    zs[-1] = H - PROFILES[rl][2] / 2
    m = [Member("Upright", fr, H, [((x, y, 0), (x, y, H)) for x in (0, W) for y in (0, D)]),
         Member("Shelf rail (front/back)", rl, round(W - 2 * a), [((0, y, z), (W, y, z)) for z in zs for y in (0, D)]),
         Member("Shelf rail (side)", rl, round(D - 2 * a), [((x, 0, z), (x, D, z)) for z in zs for x in (0, W)])]
    panels, extras, sheets = [], [], []
    if v["top"] == "none":  # open racks (shoe racks): two support bars per level instead of a board
        m.append(Member("Support bar", "TUBE_ROUND_20", round(W - 2 * a),
                        [((0, D * f, z), (W, D * f, z)) for z in zs for f in (0.35, 0.7)]))
    else:
        for z in zs:
            panels.append({"poly": _rect(0, 0, W, D, z), "kind": "top_" + v["top"]})
        for _ in zs:
            _top_lines(extras, sheets, v["top"], W - 2 * a, D - 2 * a, v["top_mm"], "shelf")
        # one line per material, not per shelf
        merged = {}
        for code, name, qty, unit, why in extras:
            k = (code, name, unit)
            merged[k] = merged.get(k, 0) + qty
        extras = [(c, nm, round(q, 2) if u == "m²" else (1 if c == "SCREW_BOX" else q), u,
                   f"{n} shelves of {round(W - 2 * a)}×{round(D - 2 * a)} mm") for (c, nm, u), q in merged.items()]
    if v["brace"] == "yes" and H > 600:
        diag = round(math.hypot(W, H))
        m.append(Member("Back cross-brace", "FLAT_20x3", diag, [((0, D, 0), (W, D, H)), ((W, D, 0), (0, D, H))]))
    extras.append(("LEG_CAP", "Foot cap", 4, "piece", ""))
    dims = [{"label": f"{W} mm", "a": (0, -1, 0), "b": (W, -1, 0)}, {"label": f"{D} mm", "a": (W + 1, 0, 0), "b": (W + 1, D, 0)},
            {"label": f"{H} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return [x for x in m if x.qty and x.length > 0], sheets, {
        "view": "iso", "dims": dims, "box": (W, D, H), "panels": panels, "extras": extras, "facts": {"levels": n}}


def _box_frame(name, code, x0, y0, x1, y1, z, a):
    """Rectangular frame at height z: two long rails (full length) and two short rails between them."""
    return [Member(f"{name} (long)", code, round(x1 - x0), [((x0, y0, z), (x1, y0, z)), ((x0, y1, z), (x1, y1, z))]),
            Member(f"{name} (short)", code, round(y1 - y0 - 2 * a), [((x0, y0, z), (x0, y1, z)), ((x1, y0, z), (x1, y1, z))])]


def _merge(members: list[Member]) -> list[Member]:
    """One cut-list line per (name, profile, length)."""
    out: dict = {}
    for mm in members:
        if mm.qty == 0 or mm.length <= 0:
            continue
        k = (mm.name, mm.code, mm.length, id(mm.path) if mm.path else 0)
        if k in out:
            out[k].segs += mm.segs
        else:
            out[k] = Member(mm.name, mm.code, mm.length, list(mm.segs), mm.path)
    return list(out.values())


def build_bunk_bed(v: dict) -> tuple[list[Member], list[dict], dict]:
    """Two decks on four posts, guard rails round the top deck, ladder at the foot end."""
    L, W, h1, gap, g = v["length"], v["width"], v["bottom_h"], v["deck_gap"], v["guard_h"]
    fr, sl, rg = v["frame"], v["slat_profile"], v["rung_profile"]
    a = PROFILES[fr][2]
    h2 = h1 + gap
    post = h2 + g
    ladder_w = 400
    m = [Member("Post", fr, post, [((x, y, 0), (x, y, post)) for x in (0, L) for y in (0, W)])]
    for z in (h1, h2):
        m += _box_frame("Deck rail", fr, 0, 0, L, W, z, a)
        xs = [L * (i + 1) / (v["slats"] + 1) for i in range(v["slats"])]
        m.append(Member("Slat", sl, round(W - 2 * a), [((x, 0, z), (x, W, z)) for x in xs]))
    gz = post - a / 2
    m.append(Member("Guard rail (wall side)", fr, round(L - 2 * a), [((0, W, gz), (L, W, gz))]))
    m.append(Member("Guard rail (ladder side)", fr, round(L - ladder_w - 2 * a), [((0, 0, gz), (L - ladder_w, 0, gz))]))
    m.append(Member("Head / foot top rail", fr, round(W - 2 * a), [((0, 0, gz), (0, W, gz)), ((L, 0, gz), (L, W, gz))]))
    m.append(Member("Ladder stile", fr, post, [((L - ladder_w, 0, 0), (L - ladder_w, 0, post))]))
    n_r = max(2, int(h2 // v["rung_gap"]))
    zs = [h2 * (i + 1) / (n_r + 1) for i in range(n_r)] + [h2]
    m.append(Member("Ladder rung", rg, round(ladder_w - a), [((L - ladder_w, 0, z), (L, 0, z)) for z in zs]))
    extras = [("LEG_CAP", "Leg cap / foot", 4, "piece", ""),
              ("WALL_BRACKET", "Wall bracket & bolts", 2, "set", "fix the top bunk to the wall")]
    dims = [{"label": f"{L} mm", "a": (0, -1, 0), "b": (L, -1, 0)}, {"label": f"{W} mm", "a": (L + 1, 0, 0), "b": (L + 1, W, 0)},
            {"label": f"{post} mm", "a": (0, -1, 0), "b": (0, -1, post)}]
    notes = []
    if g < 160 + 150:
        notes.append("The guard rail should stand at least 160 mm above the top mattress.")
    return _merge(m), [], {"view": "iso", "dims": dims, "box": (L, W, post), "extras": extras, "notes": notes,
                           "facts": {"decks": 2, "rungs": len(zs), "top_deck": f"{h2} mm"}}


def build_wardrobe(v: dict) -> tuple[list[Member], list[dict], dict]:
    W, D, H = v["width"], v["depth"], v["height"]
    fr, dp = v["frame"], v["door_profile"]
    a = PROFILES[fr][2]
    plinth = 100
    m = [Member("Upright", fr, H, [((x, y, 0), (x, y, H)) for x in (0, W) for y in (0, D)])]
    for z in (plinth, H - a / 2):
        m += _box_frame("Frame rail", fr, 0, 0, W, D, z, a)
    split = W > 900 and v["hanging"] == "yes" and v["shelves"] > 0
    xs_div = [W / 2] if split else []
    if xs_div:
        m.append(Member("Divider upright", fr, round(H - plinth - a), [((W / 2, y, plinth), (W / 2, y, H)) for y in (0, D)]))
    shelf_x1 = W / 2 if split else W
    panels, extras, sheets = [], [], []
    n = v["shelves"]
    if n:
        zs = [plinth + (H - plinth) * (i + 1) / (n + 1) for i in range(n)] if not (v["hanging"] == "yes" and not split) \
            else [plinth + (H * 0.55 - plinth) * (i + 1) / (n + 1) for i in range(n)]
        m.append(Member("Shelf rail (front/back)", "ANGLE_25x25", round(shelf_x1 - 2 * a),
                        [((0, y, z), (shelf_x1, y, z)) for z in zs for y in (0, D)]))
        m.append(Member("Shelf rail (side)", "ANGLE_25x25", round(D - 2 * a),
                        [((x, 0, z), (x, D, z)) for z in zs for x in (0, shelf_x1)]))
        for z in zs:
            panels.append({"poly": _rect(0, 0, shelf_x1, D, z), "kind": "top_" + v["top"]})
            _top_lines(extras, sheets, v["top"], shelf_x1 - 2 * a, D - 2 * a, v["top_mm"], "shelf")
    if v["hanging"] == "yes":
        hx0 = W / 2 if split else 0
        hz = H - 280
        m.append(Member("Hanging rail", "TUBE_ROUND_25", round(W - hx0 - 2 * a), [((hx0, D / 2, hz), (W, D / 2, hz))]))
    nd = v["doors"]
    if nd:
        dw = (W - 4 * (nd + 1)) / nd
        dh = H - plinth - 8
        dx = [4 + i * (dw + 4) for i in range(nd)]
        m.append(Member("Door stile", dp, round(dh), [((x, -5, plinth), (x, -5, plinth + dh)) for x0 in dx for x in (x0, x0 + dw)]))
        m.append(Member("Door rail", dp, round(dw - 2 * PROFILES[dp][2]),
                        [((x0, -5, z), (x0 + dw, -5, z)) for x0 in dx for z in (plinth, plinth + dh)]))
        sheets.append({"name": "Door sheet", "w": dw, "h": dh, "qty": nd})
        panels += [{"poly": [(x0, -6, plinth), (x0 + dw, -6, plinth), (x0 + dw, -6, plinth + dh), (x0, -6, plinth + dh)],
                    "kind": "door"} for x0 in dx]
        extras += [("HINGE_CUPBOARD", "Cupboard hinge", nd * (3 if dh > 1500 else 2), "piece", ""),
                   ("HANDLE_CUPBOARD", "Door handle", nd, "piece", ""),
                   ("CAM_LOCK", "Cam lock", max(1, nd // 2), "piece", "")]
    if v["cladding"] == "yes":
        sheets += [{"name": "Side sheet", "w": D, "h": H - plinth, "qty": 2}, {"name": "Back sheet", "w": W, "h": H - plinth, "qty": 1},
                   {"name": "Top sheet", "w": W, "h": D, "qty": 1}]
    merged = {}
    for code, name, qty, unit, why in extras:
        k = (code, name, unit)
        merged[k] = (merged.get(k, (0, why))[0] + qty, why)
    extras = [(c, nm, round(q, 4) if u == "m²" else (1 if c == "SCREW_BOX" else q), u, why) for (c, nm, u), (q, why) in merged.items()]
    extras.append(("LEG_CAP", "Foot cap", 4, "piece", ""))
    dims = [{"label": f"{W} mm", "a": (0, -1, 0), "b": (W, -1, 0)}, {"label": f"{D} mm", "a": (W + 1, 0, 0), "b": (W + 1, D, 0)},
            {"label": f"{H} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return _merge(m), sheets, {"view": "iso", "dims": dims, "box": (W, D, H), "panels": panels, "extras": extras,
                               "facts": {"doors": nd, "levels": n}}


def build_chair(v: dict) -> tuple[list[Member], list[dict], dict]:
    Wd, Dd, Hs, Hb = v["seat_w"], v["seat_d"], v["seat_h"], v["back_h"]
    fr = v["frame"]
    a = PROFILES[fr][2]
    t = v["top_mm"]
    hs = Hs - t
    back = Hb > Hs + 150
    m = [Member("Front leg", fr, round(hs), [((x, 0, 0), (x, 0, hs)) for x in (0, Wd)]),
         Member("Back leg" if back else "Leg", fr, round(Hb if back else hs), [((x, Dd, 0), (x, Dd, Hb if back else hs)) for x in (0, Wd)])]
    m += _box_frame("Seat rail", fr, 0, 0, Wd, Dd, hs - a / 2, a)
    if back:
        m.append(Member("Back rail", fr, round(Wd - 2 * a), [((0, Dd, z), (Wd, Dd, z)) for z in (Hb - a / 2, Hs + (Hb - Hs) * 0.45)]))
    if v["footrest"] == "yes" or Hs >= 600:
        z = min(300, hs * 0.4)
        m += _box_frame("Footrest", fr, 0, 0, Wd, Dd, z, a)
    panels, extras, sheets = [{"poly": _rect(-5, -5, Wd + 5, Dd + 5, hs), "kind": "top_" + v["top"]}], [], []
    _top_lines(extras, sheets, v["top"], Wd + 10, Dd + 10, t, "seat")
    extras.append(("LEG_CAP", "Leg cap / foot", 4, "piece", ""))
    H = max(Hb if back else Hs, Hs)
    dims = [{"label": f"{Wd} mm", "a": (0, -1, 0), "b": (Wd, -1, 0)}, {"label": f"{Dd} mm", "a": (Wd + 1, 0, 0), "b": (Wd + 1, Dd, 0)},
            {"label": f"{H} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return _merge(m), sheets, {"view": "iso", "dims": dims, "box": (Wd, Dd, H), "panels": panels, "extras": extras,
                               "facts": {"seat_h": f"{Hs} mm", "kind": "Chair" if back else "Stool"}}


def build_sliding_gate(v: dict) -> tuple[list[Member], list[dict], dict]:
    """One leaf that rolls sideways. Track gates are a little wider than the opening and run on
    V-wheels along a ground rail; cantilever gates carry a 40% tail and need no rail across the opening."""
    W, H = v["width"], v["height"]
    fr, bp = v["frame"], v["bar_profile"]
    a, b = PROFILES[fr][2], PROFILES[bp][2]
    cant = v["kind"] == "cantilever"
    lw = round(W * 1.4) if cant else W + 200
    y0 = 80 if not cant else 120  # leaf sits above the wheels / carriage
    S = min(v["sheet_height"], H - 2 * a - 100) if v["sheet_height"] else 0
    top = y0 + H
    infill_w = (W + 100) if cant else lw
    m = [Member("Frame top/bottom", fr, lw, [((0, y0, 0), (lw, y0, 0)), ((0, top, 0), (lw, top, 0))]),
         Member("Frame stile", fr, H - 2 * a, [((x, y0, 0), (x, top, 0)) for x in (0, lw)])]
    mid_y = y0 + (S if S else H / 2)
    m.append(Member("Mid rail", fr, round(lw - 2 * a), [((0, mid_y, 0), (lw, mid_y, 0))]))
    bars = [((a + x, mid_y if S else y0, 0), (a + x, top, 0)) for x in _bars(infill_w - 2 * a, v["spacing"], b)]
    m.append(Member("Vertical bar", bp, round((H - a - S) if S else H - 2 * a), bars))
    if cant:  # tail: triangulated, no infill
        x1 = infill_w
        m.append(Member("Tail stile", fr, H - 2 * a, [((x1, y0, 0), (x1, top, 0))]))
        m.append(Member("Tail brace", fr, round(math.hypot(lw - x1, H)), [((x1, y0, 0), (lw, top, 0))]))
        m.append(Member("Bottom guide beam", "RECT_60x40", lw, [((0, y0 - 60, 0), (lw, y0 - 60, 0))]))
    else:
        m.append(Member("Ground track (inverted angle)", "ANGLE_40x40", 2 * lw, [((0, 0, 0), (2 * lw, 0, 0))]))
    sheets = [{"name": "Sheet cladding", "w": infill_w - 2 * a, "h": S - a, "qty": 1}] if S else []
    extras = ([("CANTILEVER_ROLLER", "Cantilever roller carriage", 2, "piece", "")] if cant else
              [("V_WHEEL", "V-groove wheel", 2, "piece", "under the leaf")])
    extras += [("GUIDE_ROLLER", "Top guide roller set", 1, "set", "keeps the gate upright"),
               ("GATE_STOPPER", "Gate stopper", 2, "piece", "both ends of travel"),
               ("GATE_CATCHER", "Gate catcher", 1, "piece", ""),
               ("LOCK_PADLOCK", "Padlock hasp & staple", 1, "set", "")]
    if v["motor"] == "yes":
        extras.append(("GEAR_RACK_M", "Gear rack (for the motor)", round(lw / 1000, 2), "m", "motor itself not included"))
    dims = [{"label": f"opening {W} mm", "a": (0, -1, 0), "b": (W, -1, 0)},
            {"label": f"{H} mm", "a": (-1, y0, 0), "b": (-1, top, 0)}]
    if lw != W:
        dims.append({"label": f"gate {lw} mm", "a": (0, top + 1, 0), "b": (lw, top + 1, 0)})
    return _merge(m), sheets, {"view": "front", "dims": dims, "box": (2 * lw if not cant else lw, top, 0),
                               "sheet_h": S, "sheet_y0": y0, "leaves": [(a, infill_w - 2 * a)] if S else [],
                               "extras": extras, "facts": {"gate_len": f"{lw} mm", "type": "Cantilever" if cant else "Track"}}


def build_door(v: dict) -> tuple[list[Member], list[dict], dict]:
    W, H, n = v["width"], v["height"], v["leaves"]
    fr, lp, bp = v["frame"], v["leaf_profile"], v["bar_profile"]
    a, l, b = PROFILES[fr][2], PROFILES[lp][2], PROFILES[bp][2]
    gap = 5
    lw = (W - 2 * a - gap * (n + 1)) / n
    lh = H - a - 2 * gap  # no threshold: leaf to just above the floor
    y_lock = 1000
    m = [Member("Door frame head", fr, W, [((0, H, 0), (W, H, 0))]),
         Member("Door frame jamb", fr, H, [((x, 0, 0), (x, H, 0)) for x in (0, W)])]
    stiles, rails, mids, bars, panels, extras, sheets = [], [], [], [], [], [], []
    style = v["style"]
    for i in range(n):
        x0 = a + gap + i * (lw + gap)
        x1 = x0 + lw
        stiles += [((x0, gap, 0), (x0, gap + lh, 0)), ((x1, gap, 0), (x1, gap + lh, 0))]
        rails += [((x0, gap, 0), (x1, gap, 0)), ((x0, gap + lh, 0), (x1, gap + lh, 0))]
        mids.append(((x0, y_lock, 0), (x1, y_lock, 0)))
        if style in ("bars", "half"):
            ylo = y_lock if style == "half" else gap
            for x in _bars(lw - 2 * l, v["spacing"], b):
                bars.append(((x0 + l + x, ylo, 0), (x0 + l + x, gap + lh, 0)))
        if style == "glass":
            for ya, yb in ((gap + l, y_lock - l / 2), (y_lock + l / 2, gap + lh - l)):
                panels.append({"poly": _rect(x0 + l, ya, x1 - l, yb), "kind": "glass_clear"})
    m += [Member("Leaf stile", lp, round(lh), stiles), Member("Leaf rail", lp, round(lw - 2 * l), rails),
          Member("Lock rail", lp, round(lw - 2 * l), mids)]
    if bars:
        bl = (gap + lh - y_lock - l) if style == "half" else (lh - 2 * l)
        m.append(Member("Vertical bar", bp, round(bl), bars))
    if style in ("sheet", "half"):
        sh = (y_lock - gap - l) if style == "half" else (lh - 2 * l)
        sheets.append({"name": "Door sheet", "w": lw - 2 * l, "h": sh, "qty": n})
    if style == "glass":
        gw, gh1, gh2 = round(lw - 2 * l - 4), round(y_lock - gap - 1.5 * l - 4), round(lh - y_lock - 1.5 * l - 4)
        area = n * gw * (gh1 + gh2) / 1e6
        extras += [("GLASS_%dMM_M2" % v["glass_mm"], f"Toughened glass {v['glass_mm']} mm", round(area, 2), "m²",
                    f"{2 * n} pane(s): {gw}×{gh1} and {gw}×{gh2} mm"),
                   ("SILICONE_TUBE", "Glazing silicone", round(n * 2 * 2 * (gw + (gh1 + gh2) / 2) / 1000 / 8, 3), "tube", "")]
        m.append(Member("Glazing bead", "FLAT_20x3", gw, [((0, 0, 0), (0, 0, 0))] * (4 * n)))
    extras += [("HINGE_DOOR", "Heavy door hinge", 3 * n, "piece", "three per leaf"),
               ("LOCK_MORTICE", "Mortice lock with handles", 1, "set", ""),
               ("FRAME_ANCHOR", "Frame anchor (lug & bolt)", 6, "piece", "")]
    if n == 2:
        extras.append(("TOWER_BOLT", "Tower bolt 6 in", 2, "piece", "top and bottom of the fixed leaf"))
    dims = [{"label": f"{W} mm", "a": (0, -1, 0), "b": (W, -1, 0)}, {"label": f"{H} mm", "a": (-1, 0, 0), "b": (-1, H, 0)}]
    return _merge(m), sheets, {"view": "front", "dims": dims, "box": (W, H, 0), "panels": panels, "extras": extras,
                               "sheet_h": (y_lock - gap if style == "half" else lh) if style in ("sheet", "half") else 0,
                               "sheet_y0": gap, "leaves": [(a + gap + i * (lw + gap), lw) for i in range(n)],
                               "facts": {"leaves": n, "infill": {"bars": "Bars", "sheet": "Steel sheet", "glass": "Glass",
                                                                 "half": "Sheet + bars"}[style]}}


def build_railing(v: dict) -> tuple[list[Member], list[dict], dict]:
    L, H = v["length"], v["height"]
    stair = v["kind"] == "stair"
    ang = math.radians(v["pitch"]) if stair else 0
    rise = L * math.tan(ang)
    hr, fr, bp = v["handrail"], v["frame"], v["bar_profile"]
    a, b = PROFILES[fr][2], PROFILES[bp][2]
    slope_len = round(math.hypot(L, rise))
    bot = 100  # clear gap under the bottom rail

    def y(x):
        return rise * x / L if L else 0
    n_bays = max(1, math.ceil(L / v["post_every"]))
    px = [L * i / n_bays for i in range(n_bays + 1)]
    m = [Member("Post", fr, H, [((x, y(x), 0), (x, y(x) + H, 0)) for x in px]),
         Member("Handrail", hr, slope_len, [((0, H, 0), (L, rise + H, 0))]),
         Member("Bottom rail", fr, slope_len, [((0, bot, 0), (L, rise + bot, 0))])]
    bars = []
    horiz_gap = (v["spacing"] + b) / (math.cos(ang) if stair else 1)  # clear gap measured square to the bars
    for i in range(n_bays):
        x0, x1 = px[i] + a / 2, px[i + 1] - a / 2
        for x in _bars(x1 - x0, round(horiz_gap - b), b):
            bars.append(((x0 + x, y(x0 + x) + bot, 0), (x0 + x, y(x0 + x) + H, 0)))
    m.append(Member("Vertical bar", bp, round(H - bot - PROFILES[hr][2] / 2), bars))
    extras = [("BASE_PLATE_150", "Base plate 150×150×6", len(px), "piece", "one per post"),
              ("ANCHOR_BOLT_M12", "Anchor bolt M12", 4 * len(px), "piece", "four per post")]
    notes = []
    if v["spacing"] > 100:
        notes.append("Gaps over 100 mm let a child's head through: use 100 mm or less where children are.")
    dims = [{"label": f"{L} mm", "a": (0, -1, 0), "b": (L, -1, 0)}, {"label": f"{H} mm", "a": (-1, 0, 0), "b": (-1, H, 0)}]
    return _merge(m), [], {"view": "front", "dims": dims, "box": (L, H + rise, 0), "extras": extras, "notes": notes,
                           "facts": {"posts": len(px), "rail_len": f"{slope_len} mm"}}


def build_fence(v: dict) -> tuple[list[Member], list[dict], dict]:
    L, H, pw = v["length"], v["height"], v["panel_w"]
    fr, rl, bp = v["frame"], v["rail"], v["bar_profile"]
    a, r, b = PROFILES[fr][2], PROFILES[rl][2], PROFILES[bp][2]
    n = max(1, math.ceil(L / pw))
    pw = L / n
    px = [i * pw for i in range(n + 1)]
    bury = v["bury"]
    m = [Member("Post", fr, H + bury, [((x, -bury, 0), (x, H, 0)) for x in px])]
    ys = [150 + (H - 300) * j / (v["rails"] - 1) for j in range(v["rails"])]
    m.append(Member("Rail", rl, round(pw - a), [((x + a / 2, yy, 0), (x + pw - a / 2, yy, 0)) for x in px[:-1] for yy in ys]))
    extras = []
    if v["infill"] in ("bars", "palisade"):
        code = bp if v["infill"] == "bars" else "FLAT_50x5"
        sz = PROFILES[code][2]
        bars = []
        top = H if v["infill"] == "bars" else H + 80  # pales stand proud of the top rail
        for x in px[:-1]:
            for xx in _bars(pw - a, v["spacing"], sz):
                bars.append(((x + a / 2 + xx, 50, 0), (x + a / 2 + xx, top, 0)))
        m.append(Member("Pale" if v["infill"] == "palisade" else "Vertical bar", code, round(top - 50), bars))
    else:
        area = round(n * (pw - a) * (H - 100) / 1e6, 2)
        extras.append(("WELDED_MESH_M2", "Welded mesh panel", area, "m²", f"{n} panel(s)"))
        mesh = [{"poly": _rect(x + a / 2, 50, x + pw - a / 2, H - 50), "kind": "mesh"} for x in px[:-1]]
    extras += [("CEMENT_BAG", "Cement 50 kg (post footings)", round(0.5 * (n + 1), 2), "bag", "half a bag per post"),
               ("POST_CAP", "Post cap", n + 1, "piece", "")]
    dims = [{"label": f"{round(L)} mm", "a": (0, -1, 0), "b": (L, -1, 0)}, {"label": f"{H} mm", "a": (-1, 0, 0), "b": (-1, H, 0)}]
    return _merge(m), [], {"view": "front", "dims": dims, "box": (L, H, 0), "extras": extras,
                           "panels": mesh if v["infill"] == "mesh" else [],
                           "facts": {"panels": n, "posts": n + 1, "panel_w": f"{round(pw)} mm"}}


TANK_DIAMETER = {1000: 1100, 2000: 1400, 2500: 1500, 5000: 1900, 10000: 2400}


def build_tank_stand(v: dict) -> tuple[list[Member], list[dict], dict]:
    litres = int(v["tank"])
    side = TANK_DIAMETER[litres] + 150
    H = v["height"]
    fr, bm, br = v["frame"], v["beam"], v["brace"]
    a = PROFILES[fr][2]
    m = [Member("Leg", fr, H, [((x, y, 0), (x, y, H)) for x in (0, side) for y in (0, side)])]
    m += _box_frame("Platform beam", bm, 0, 0, side, side, H, a)
    nj = max(2, math.ceil(side / 350) - 1)
    m.append(Member("Platform joist", bm, round(side - 2 * a), [((side * (i + 1) / (nj + 1), 0, H), (side * (i + 1) / (nj + 1), side, H)) for i in range(nj)]))
    levels = [H * k / math.ceil(H / v["brace_every"]) for k in range(1, math.ceil(H / v["brace_every"]))]
    for z in levels:
        m += _box_frame("Bracing ring", br, 0, 0, side, side, z, a)
    zs = [0] + levels + [H]
    diag = []
    for z0, z1 in zip(zs, zs[1:]):
        for (xa, ya), (xb, yb) in (((0, 0), (side, 0)), ((side, 0), (side, side)), ((side, side), (0, side)), ((0, side), (0, 0))):
            diag += [((xa, ya, z0), (xb, yb, z1)), ((xb, yb, z0), (xa, ya, z1))]
    bay = zs[1] - zs[0]
    m.append(Member("Cross brace", br, round(math.hypot(side, bay)), diag))
    panels = [{"poly": _rect(-20, -20, side + 20, side + 20, H), "kind": "top_" + v["deck"]}]
    sheets, extras = [], []
    _top_lines(extras, sheets, "steel" if v["deck"] == "steel" else "wood", side + 40, side + 40, 25, "platform deck")
    if v["deck"] == "steel":
        sheets = [dict(sheets[0], code="SHEET_3", label="Chequer plate 3 mm (2.4×1.2 m)")] if sheets else []
    extras += [("BASE_PLATE_200", "Base plate 200×200×8", 4, "piece", ""), ("ANCHOR_BOLT_M16", "Anchor bolt M16", 16, "piece", ""),
               ("CEMENT_BAG", "Cement 50 kg (footings)", 4, "bag", "one per leg footing")]
    load = litres + {1000: 30, 2000: 50, 2500: 60, 5000: 110, 10000: 220}[litres]
    dims = [{"label": f"{side} mm", "a": (0, -1, 0), "b": (side, -1, 0)}, {"label": f"{H} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return _merge(m), sheets, {"view": "iso", "dims": dims, "box": (side, side, H), "panels": panels, "extras": extras,
                               "facts": {"load": f"about {load:,} kg full", "platform": f"{side}×{side} mm",
                                         "pressure": f"about {H / 10000:.1f} bar"}}


def build_solar_mount(v: dict) -> tuple[list[Member], list[dict], dict]:
    n, rows, tilt = v["panels"], v["rows"], math.radians(v["tilt"])
    pl, pwid = v["panel_l"], v["panel_w"]
    per_row = math.ceil(n / rows)
    Wd = per_row * (pwid + 20) + 20
    slope = rows * (pl + 20) + 20
    run, rise = slope * math.cos(tilt), slope * math.sin(tilt)
    h0 = v["front_h"]
    fr, rl = v["frame"], v["rail"]
    a = PROFILES[fr][2]
    n_raft = max(2, math.ceil(Wd / 1500) + 1)
    rx = [Wd * i / (n_raft - 1) for i in range(n_raft)]

    def pt(x, s, up=0):  # s = distance up the slope from the front edge
        return (x, s * math.cos(tilt), h0 + s * math.sin(tilt) + up)
    m = [Member("Rafter", fr, round(slope), [(pt(x, 0), pt(x, slope)) for x in rx]),
         Member("Front leg", fr, h0, [((x, 0, 0), pt(x, 0)) for x in rx]),
         Member("Rear leg", fr, round(h0 + rise), [((x, run, 0), pt(x, slope)) for x in rx]),
         Member("Leg brace", fr, round(math.hypot(run, h0 + rise / 2)), [((x, 0, 0), pt(x, slope * 0.75)) for x in rx])]
    rail_s = [r * (pl + 20) + 20 + f * pl for r in range(rows) for f in (0.2, 0.8)]
    m.append(Member("Panel rail", rl, round(Wd), [(pt(0, s, 20), pt(Wd, s, 20)) for s in rail_s]))
    panels = []
    for r in range(rows):
        for c in range(per_row):
            if r * per_row + c >= n:
                continue
            x0, s0 = 20 + c * (pwid + 20), 20 + r * (pl + 20)
            panels.append({"poly": [pt(x0, s0, 45), pt(x0 + pwid, s0, 45), pt(x0 + pwid, s0 + pl, 45), pt(x0, s0 + pl, 45)],
                           "kind": "pv"})
    legs = 2 * n_raft
    extras = [("MID_CLAMP", "Mid clamp", 2 * max(0, per_row - 1) * rows, "piece", "between panels"),
              ("END_CLAMP", "End clamp", 4 * rows, "piece", "ends of each row"),
              ("BASE_PLATE_150", "Base plate 150×150×6", legs, "piece", ""),
              ("ANCHOR_BOLT_M12", "Anchor bolt M12", 2 * legs, "piece", "")]
    dims = [{"label": f"{round(Wd)} mm", "a": (0, -1, 0), "b": (Wd, -1, 0)},
            {"label": f"{round(h0 + rise)} mm", "a": (Wd + 1, run, 0), "b": (Wd + 1, run, h0 + rise)}]
    return _merge(m), [], {"view": "iso", "dims": dims, "box": (Wd, run, h0 + rise + 45), "panels": panels, "extras": extras,
                           "facts": {"panels": n, "tilt": f"{v['tilt']}°", "array": f"{round(Wd)}×{round(slope)} mm"}}


def build_shelter(v: dict) -> tuple[list[Member], list[dict], dict]:
    """Posts, edge beams, rafters front to back with a fall, purlins (or pergola slats) across."""
    kind = v["kind"]
    Wd, D, H, fall = v["width"], v["depth"], v["height"], v["fall"]
    fr, bm, pu = v["frame"], v["beam"], v["purlin"]
    a = PROFILES[fr][2]
    if kind == "pergola":
        fall = 0
    hi = H + fall  # back (high) side; canopy is fixed to the wall there
    n_p = max(2, math.ceil(Wd / v["post_every"]) + 1)
    px = [Wd * i / (n_p - 1) for i in range(n_p)]
    rows = (0,) if kind == "canopy" else (0, D)
    m = [Member("Post (front)", fr, H, [((x, 0, 0), (x, 0, H)) for x in px])]
    if kind != "canopy":
        m.append(Member("Post (back)", fr, hi, [((x, D, 0), (x, D, hi)) for x in px]))
    else:
        m.append(Member("Wall plate", bm, Wd, [((0, D, hi), (Wd, D, hi))]))
    m.append(Member("Edge beam (front)", bm, Wd, [((0, 0, H), (Wd, 0, H))]))
    if kind != "canopy":
        m.append(Member("Edge beam (back)", bm, Wd, [((0, D, hi), (Wd, D, hi))]))
    raft_len = round(math.hypot(D, fall))
    n_r = max(n_p, math.ceil(Wd / 1200) + 1)
    rx = [Wd * i / (n_r - 1) for i in range(n_r)]
    m.append(Member("Rafter", bm, raft_len, [((x, 0, H), (x, D, hi)) for x in rx]))
    n_pu = max(2, math.ceil(raft_len / v["purlin_every"]) + 1)
    m.append(Member("Pergola slat" if kind == "pergola" else "Purlin", pu, round(Wd + (300 if kind == "pergola" else 0)),
                    [((-150 if kind == "pergola" else 0, D * i / (n_pu - 1), H + fall * i / (n_pu - 1) + 50),
                      (Wd + (150 if kind == "pergola" else 0), D * i / (n_pu - 1), H + fall * i / (n_pu - 1) + 50))
                     for i in range(n_pu)]))
    m.append(Member("Knee brace", fr, 600, [((x, y, H - 400), (x, y + (400 if y == 0 else -400), H)) for x in (px[0], px[-1]) for y in rows]))
    panels, extras = [], []
    if kind != "pergola":
        cover_w, cover_d = Wd + 300, raft_len + 300
        panels.append({"poly": [(-150, -150, H + 80), (Wd + 150, -150, H + 80), (Wd + 150, D + 150, hi + 80), (-150, D + 150, hi + 80)],
                       "kind": "roof"})
        area = round(cover_w * cover_d / 1e6, 2)
        extras += [("ROOF_SHEET_M2", "IBR roof sheeting 0.47 mm", area, "m²", f"{cover_w}×{cover_d} mm with 150 mm overhang"),
                   ("ROOFING_SCREW", "Roofing screw with washer", math.ceil(area * 6), "piece", "about 6 per m²")]
        if v["gutter"] == "yes":
            extras.append(("GUTTER_M", "Gutter with brackets", round(cover_w / 1000, 2), "m", "on the low side"))
    posts = n_p * len(rows)
    extras += [("BASE_PLATE_200", "Base plate 200×200×8", posts, "piece", ""), ("ANCHOR_BOLT_M16", "Anchor bolt M16", 4 * posts, "piece", ""),
               ("CEMENT_BAG", "Cement 50 kg (footings)", posts, "bag", "one per post footing")]
    if kind == "canopy":
        extras.append(("WALL_ANCHOR_M12", "Wall anchor M12", 2 * n_r, "piece", "fix the wall plate"))
    slope_deg = round(math.degrees(math.atan2(fall, D)), 1)
    notes = [] if kind == "pergola" or slope_deg >= 5 else [f"The roof falls only {slope_deg}°: 5° or more keeps water off."]
    dims = [{"label": f"{Wd} mm", "a": (0, -1, 0), "b": (Wd, -1, 0)}, {"label": f"{D} mm", "a": (Wd + 1, 0, 0), "b": (Wd + 1, D, 0)},
            {"label": f"{H} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return _merge(m), [], {"view": "iso", "dims": dims, "box": (Wd, D, hi + 80), "panels": panels, "extras": extras, "notes": notes,
                           "facts": {"posts": posts, "slope": f"{slope_deg}°", "roof_m2": extras[0][2] if kind != "pergola" else "open"}}


BUILDERS = {"bed": build_bed, "window": build_window, "gate": build_gate, "steel_window": build_steel_window,
            "table": build_table, "shelf": build_shelf, "bunk_bed": build_bunk_bed, "wardrobe": build_wardrobe,
            "chair": build_chair, "sliding_gate": build_sliding_gate, "door": build_door, "railing": build_railing,
            "fence": build_fence, "tank_stand": build_tank_stand, "solar_mount": build_solar_mount, "shelter": build_shelter}


# ------------------------------------------------------------------ cutting
def stock_plan(members: list[Member]) -> dict:
    """First-fit decreasing per profile. Returns {code: {"stock": mm, "bars": [[pieces...]], "offcuts": [...]}}."""
    plan = {}
    by_code: dict[str, list[tuple[int, str]]] = {}
    for mem in members:
        by_code.setdefault(mem.code, []).extend([(mem.length, mem.name)] * mem.qty)
    for code, pieces in by_code.items():
        stock = PROFILES[code][3]
        bars: list[list[tuple[int, str]]] = []
        free: list[int] = []
        joined = []
        for length, name in sorted(pieces, key=lambda p: -p[0]):
            if length > stock:
                joined.append((length, name))
                full = length // stock
                bars += [[(stock, f"{name} (part)")] for _ in range(full)]
                free += [0] * full
                length -= full * stock
                if not length:
                    continue
            for i, f in enumerate(free):
                if f >= length + KERF:
                    bars[i].append((length, name))
                    free[i] = f - length - KERF
                    break
            else:
                bars.append([(length, name)])
                free.append(stock - length - KERF)
        used = sum(p[0] for bar in bars for p in bar)
        view = [{"pieces": [{"length": ln, "name": nm, "pct": round(ln * 100 / stock, 2)} for ln, nm in bar],
                 "offcut": max(f, 0), "offcut_pct": round(max(f, 0) * 100 / stock, 2)} for bar, f in zip(bars, free)]
        plan[code] = {"label": PROFILES[code][0], "view": view,"stock": stock, "bars": bars, "offcuts": free, "count": len(bars),
                      "used_mm": used, "waste_pct": round(100 - used * 100 / (len(bars) * stock), 1) if bars else 0,
                      "joined": joined}
    return plan


def sheets_needed(w: float, h: float, qty: int, sheet=(2400, 1200)) -> int:
    """Whole 2.4 x 1.2 m sheets for `qty` panels of w x h, either way round; big panels are pieced."""
    sw, sh = sheet
    per = max((sw // w) * (sh // h), (sw // h) * (sh // w)) if w > 0 and h > 0 else 0
    if per >= 1:
        return math.ceil(qty / per)
    return qty * math.ceil(w * h / (sw * sh) * 1.1)  # panel bigger than a sheet: joined, +10% for overlaps


# ------------------------------------------------------------------ the whole estimate
def _d(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def _parse_rate(labour_rate):
    if labour_rate in (None, ""):
        return None
    try:
        rate = Decimal(str(labour_rate).replace(",", ""))
        return rate if rate.is_finite() and rate >= 0 else None
    except Exception:
        return None


def _parse_margin(margin_pct):
    try:
        margin = Decimal(str(margin_pct))
        return margin if margin.is_finite() and 0 <= margin <= 300 else Decimal("25")
    except Exception:
        return Decimal("25")


def build(design: str, data) -> dict:
    """Geometry of one design from its inputs: members, sheets, view, values, notes (or error)."""
    if design not in DESIGNS:
        design = "bed"
    values, notes = clean_params(design, data)
    out = {"design": design, "design_name": DESIGNS[design]["name"], "values": values}
    try:
        members, sheets, view = BUILDERS[design](values)
    except ValueError as exc:  # geometry that cannot be built (e.g. panes too small)
        out.update(error=str(exc), notes=notes)
        return out
    extras = list(view.get("extras", []))
    if design == "gate":
        n = values["leaves"]
        extras.append(("HINGE_5IN", "Hinge 5 in (pair)", n * (2 if values["height"] > 1500 else 1), "pair", "per leaf"))
        extras.append(("LOCK_PADLOCK", "Padlock hasp & staple", 1, "set", ""))
        if n == 2:
            extras.append(("TOWER_BOLT", "Tower bolt 6 in", 2, "piece", "drop bolts for the fixed leaf"))
    out.update(members=members, sheets=sheets, view=view, extras=extras, notes=notes + view.get("notes", []),
               finish=values.get("finish", "matte_black"))
    return out


def _times(members: list[Member], n: int) -> list[Member]:
    return [Member(mm.name, mm.code, mm.length, mm.segs * n, mm.path) for mm in members] if n != 1 else members


def cost(parts: list[dict], prices: dict | None = None, *, labour_rate=None, margin_pct=25) -> dict:
    """Material list, labour and price for one or more built designs, each with a quantity.
    All pieces of the same profile share one cutting plan, so ten windows use fewer lengths than
    ten separate plans would."""
    prices = prices or {}
    members, sheets, extras, finishes = [], [], [], {}
    for part in parts:
        n = max(1, int(part.get("qty", 1)))
        members += _times(part["members"], n)
        sheets += [dict(x, qty=x["qty"] * n) for x in part["sheets"]]
        extras += [(c, nm, round(q * n, 2), u, why) for c, nm, q, u, why in part["extras"]]
        area = n * (sum(mm.qty * mm.length / 1000 * _perimeter_m(mm.code) for mm in part["members"])
                    + sum(x["w"] * x["h"] / 1e6 * 2 * x["qty"] for x in part["sheets"]))
        finishes[part["finish"]] = finishes.get(part["finish"], 0) + area
    plan = stock_plan(members)

    pieces = sum(mm.qty for mm in members if mm.length > 120)
    lugs = sum(mm.qty for mm in members if mm.length <= 120)
    joints = 2 * sum(mm.qty for mm in members)
    cuts = sum(mm.qty for mm in members)
    max_size = max(PROFILES[mm.code][2] for mm in members)
    rods = sum(mm.qty * 2 * (1 if PROFILES[mm.code][2] <= 25 else 2 if PROFILES[mm.code][2] <= 50 else 3) for mm in members)
    paint_area = sum(finishes.values())
    primer_l = paint_area / 8
    setup = 30 * len(parts)  # set-up once per design, not per copy
    labour_h = (setup + cuts * 4 + joints * 8 + paint_area * 10) / 60

    def tins(litres, big, small):
        n5 = int(litres // 5)
        n1 = math.ceil(max(litres - n5 * 5, 0))
        if n1 >= 4:  # four 1 L tins cost more than one 5 L tin
            n5, n1 = n5 + 1, 0
        out = []
        if n5:
            out.append((big, n5))
        if n1:
            out.append((small, n1))
        return out

    lines = []

    def add(code, label, qty, unit, why):
        if qty <= 0:
            return
        for ln in lines:  # same material twice (e.g. glass pads for top and shelf): one line
            if ln["code"] == code and ln["unit"] == unit and ln["name"] == label:
                ln["qty"] = round(ln["qty"] + qty, 2)
                ln["why"] = ", ".join(x for x in dict.fromkeys((ln["why"], why)) if x)
                ln["total"] = _d(ln["unit_cost"] * Decimal(str(ln["qty"]))) if ln["unit_cost"] is not None else None
                return
        cost_, confirmed, mid = prices.get(code, (None, False, None))
        lines.append({"code": code, "name": label, "qty": qty, "unit": unit, "why": why, "material_id": mid,
                      "unit_cost": cost_, "confirmed": confirmed,
                      "total": _d(cost_ * Decimal(str(qty))) if cost_ is not None else None})

    for code, p in plan.items():
        add(code, PROFILES[code][0], p["count"], f"{p['stock'] / 1000:g} m length",
            f"{sum(len(b) for b in p['bars'])} pieces, {p['waste_pct']}% offcut")
    by_sheet = {}
    for sh in sheets:
        by_sheet.setdefault((sh.get("code", "SHEET_0.8"), sh.get("label", "Sheet 0.8 mm (2.4×1.2 m)")), []).append(sh)
    for (code, label), group in by_sheet.items():
        area = sum(x["w"] * x["h"] * x["qty"] for x in group) / 1e6
        add(code, label, sum(sheets_needed(x["w"], x["h"], x["qty"]) for x in group),
            "sheet", f"{sum(x['qty'] for x in group)} panel(s), {area:.2f} m²")
    for code, label, qty, unit, why in extras:
        add(code, label, qty, unit, why)
    elec = "ELECTRODE_2.5_PKT" if max_size <= 25 else "ELECTRODE_3.2_PKT"
    add(elec, "Electrodes " + ("2.5" if max_size <= 25 else "3.2") + " mm (5 kg)",
        max(1, math.ceil(rods / (300 if max_size <= 25 else 190))), "packet", f"about {rods} rods for {joints} joints")
    add("DISC_CUT_4IN", "Cutting disc 4 in", max(1, math.ceil(cuts / 25)), "disc", f"{cuts} cuts")
    add("DISC_FLAP_4IN", "Flap disc 4 in", max(1, math.ceil(joints / 40)), "disc", f"{joints} joints to clean")
    for code, n in tins(primer_l, "RED_OXIDE_5L", "RED_OXIDE_1L"):
        add(code, "Red oxide primer " + ("5 L" if code.endswith("5L") else "1 L"), n, "tin", f"{primer_l:.1f} L for {paint_area:.1f} m²")
    thinner_l = primer_l * 0.1
    for finish, area in finishes.items():
        if finish == "galvanised":
            add("GALVANISING_JOB", "Hot-dip galvanising (galvaniser's price)", 1, "job",
                f"{area:.1f} m² of steel; no topcoat needed")
        elif finish == "natural":
            add("CLEAR_LACQUER_1L", "Clear lacquer 1 L", max(1, math.ceil(area / 10)), "tin", f"{area:.1f} m², one coat")
            thinner_l += area / 10 * 0.1
        else:
            gloss_l = area * 2 / 10
            thinner_l += gloss_l * 0.1
            for code, n in tins(gloss_l, "PAINT_GLOSS_5L", "PAINT_GLOSS_1L"):
                add(code, f"Gloss paint {FINISHES[finish][0].lower()} " + ("5 L" if code.endswith("5L") else "1 L"), n,
                    "tin", f"{gloss_l:.1f} L, two coats")
    add("THINNER_1L", "Thinner 1 L", max(1, math.ceil(thinner_l)), "tin", f"{thinner_l:.1f} L")

    for ln in lines:  # whole tubes, pieces, pairs...: round up once, on the total (m² stays as measured)
        if ln["unit"] != "m²" and ln["qty"] != int(ln["qty"]):
            ln["qty"] = math.ceil(ln["qty"] - 1e-9)
            ln["total"] = _d(ln["unit_cost"] * Decimal(ln["qty"])) if ln["unit_cost"] is not None else None
    known = [ln for ln in lines if ln["total"] is not None]
    materials = sum((ln["total"] for ln in known), Decimal("0"))
    unknown = [ln for ln in lines if ln["total"] is None]
    suggested = [ln for ln in known if not ln["confirmed"]]
    rate = _parse_rate(labour_rate)
    labour = _d(rate * Decimal(str(round(labour_h, 1)))) if rate is not None else None  # bill the hours shown
    margin = _parse_margin(margin_pct)
    base = materials + (labour or 0)
    profit = _d(base * margin / 100)
    cut_list = {}
    for mm in members:
        k = (mm.name, mm.code, mm.length)
        cut_list[k] = cut_list.get(k, 0) + mm.qty
    return {
        "members": members, "sheets": sheets, "plan": plan, "lines": lines,
        "cut_list": [{"name": k[0], "profile": PROFILES[k[1]][0], "code": k[1], "length": k[2], "qty": q}
                     for k, q in cut_list.items()],
        "counts": {"pieces": pieces, "lugs": lugs, "joints": joints, "cuts": cuts, "rods": rods,
                   "paint_area": round(paint_area, 2), "labour_hours": round(labour_h, 1)},
        "materials_cost": _d(materials), "unknown_lines": unknown, "suggested_lines": suggested,
        "labour_rate": rate, "labour_cost": labour, "margin_pct": margin, "profit": profit,
        "price": _d(base + profit), "complete": not unknown and labour is not None, "assumptions": ASSUMPTIONS,
    }


def estimate(design: str, data, prices: dict | None = None, *, labour_rate=None, margin_pct=25, qty=1) -> dict:
    """One design (optionally several copies). prices: {code: (unit cost or None, confirmed, material id)}."""
    b = build(design, data)
    if "error" in b:
        return dict(b, complete=False)
    r = cost([dict(b, qty=qty)], prices, labour_rate=labour_rate, margin_pct=margin_pct)
    members, sheets, view, values = b["members"], b["sheets"], b["view"], b["values"]
    structural = DESIGNS[b["design"]].get("structural", False)
    r.update({
        "design": b["design"], "design_name": b["design_name"], "values": values, "notes": b["notes"], "qty": qty,
        "svg": draw(members, sheets, view, values),
        "svg_render": draw(members, sheets, view, values, mode="render"),
        "views": {k: draw(members, sheets, view, values, proj=k) for k in (("front", "side", "top") if view["view"] == "iso" else ())},
        "facts": view.get("facts", {}),
        "fact_list": [(FACT_LABELS.get(k, k), f"{v} m²" if k == "glass_m2" else v) for k, v in view.get("facts", {}).items()],
        "structural": structural, "structural_note": STRUCTURAL_NOTE if structural else "",
        "finish": FINISHES.get(b["finish"], FINISHES["matte_black"])[0],
    })
    return r


def estimate_many(items: list[dict], prices: dict | None = None, *, labour_rate=None, margin_pct=25) -> dict:
    """items: [{"design", "params" (dict), "qty"}]. One combined material list and price, plus the
    price of each design on its own share (by its materials and work) so the quote can show each line."""
    built, errors = [], []
    for it in items:
        b = build(it["design"], it.get("params") or {})
        if "error" in b:
            errors.append(f"{b['design_name']}: {b['error']}")
            continue
        built.append(dict(b, qty=max(1, int(it.get("qty") or 1)), label=it.get("label") or b["design_name"]))
    if not built:
        return {"error": " ".join(errors) or "Nothing to price.", "complete": False}
    total = cost(built, prices, labour_rate=labour_rate, margin_pct=margin_pct)
    each = []
    for b in built:
        one = cost([b], prices, labour_rate=labour_rate, margin_pct=margin_pct)
        each.append({"design": b["design"], "label": b["label"], "qty": b["qty"], "values": b["values"],
                     "price_alone": one["price"], "complete": one["complete"],
                     "thumb": draw(b["members"], b["sheets"], b["view"], b["values"], thumb=True)})
    total.update(items=each, errors=errors)
    return total


# ------------------------------------------------------------------ drawing
PANEL_FILL = {"glass_clear": ("#bfe3f5", 0.55), "glass_frosted": ("#e2e8f0", 0.9), "glass_none": ("#ffffff", 0),
              "top_wood": ("#b07a46", 0.92), "top_glass": ("#bfe3f5", 0.55), "top_steel": ("#94a3b8", 0.85),
              "top_none": ("#ffffff", 0), "pv": ("#1e3a8a", 0.95), "roof": ("#9ca3af", 0.9),
              "mesh": ("#cbd5e1", 0.45), "door": ("#94a3b8", 0.3)}


def _projector(view_kind: str, proj: str | None):
    """iso designs can also be seen from the front (x, z), side (y, z) and top (x, y);
    front-view designs (windows, gates) are drawn flat (x, y)."""
    if view_kind == "iso" and proj in ("front", "side", "top"):
        if proj == "front":
            return lambda p: (p[0], -p[2])
        if proj == "side":
            return lambda p: (p[1], -p[2])
        return lambda p: (p[0], p[1])
    if view_kind == "iso":
        cos30, sin30 = math.cos(math.radians(30)), 0.5
        return lambda p: ((p[0] - p[1]) * cos30, -(p[0] + p[1]) * sin30 - p[2])
    return lambda p: (p[0], -p[1])


def _view_dims(view: dict, proj: str | None) -> list:
    if view["view"] != "iso" or proj not in ("front", "side", "top"):
        return view["dims"]
    L, W, H = view["box"]
    if proj == "front":
        return [{"label": f"{round(L)} mm", "a": (0, 0, -1), "b": (L, 0, -1)}, {"label": f"{round(H)} mm", "a": (-1, 0, 0), "b": (-1, 0, H)}]
    if proj == "side":
        return [{"label": f"{round(W)} mm", "a": (0, 0, -1), "b": (0, W, -1)}, {"label": f"{round(H)} mm", "a": (0, -1, 0), "b": (0, -1, H)}]
    return [{"label": f"{round(L)} mm", "a": (0, -1, 0), "b": (L, -1, 0)}, {"label": f"{round(W)} mm", "a": (-1, 0, 0), "b": (-1, W, 0)}]


def draw(members: list[Member], sheets: list[dict], view: dict, values: dict, *, mode: str = "technical",
         proj: str | None = None, thumb: bool = False) -> str:
    """mode "technical": each profile its own colour, dimension lines, legend.
    mode "render": the steel in its finish, glass and wood tops filled in; dimensions still drawn
    in dark ink on top so they stay readable. thumb: catalogue picture (render, no dimensions)."""
    if thumb:
        mode = "render"
    codes = list(dict.fromkeys(mm.code for mm in members))
    colour = {c: PROFILE_COLOURS[i % len(PROFILE_COLOURS)] for i, c in enumerate(codes)}
    steel = FINISHES.get(values.get("finish", "matte_black"), FINISHES["matte_black"])[1]
    P = _projector(view["view"], proj)
    flat = view["view"] != "iso" or proj in ("front", "side", "top")
    dims = [] if thumb else _view_dims(view, proj)

    pts = [P(p) for mm in members if mm.length > 120 for seg in (mm.segs if not mm.path else [mm.path]) for p in seg]
    for pn in view.get("panels", []):
        pts += [P(p) for p in pn["poly"]]
    for d in dims:
        pts += [P(d["a"]), P(d["b"])]
    minx, maxx = min(p[0] for p in pts), max(p[0] for p in pts)
    miny, maxy = min(p[1] for p in pts), max(p[1] for p in pts)
    span = max(maxx - minx, maxy - miny, 1)
    sw = span / 260
    # dimension lines and labels are placed first, so the frame always includes the numbers
    fs = span / 26
    dim_geo = []
    for d in dims:
        a, b = P(d["a"]), P(d["b"])
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln * fs * 2.4, dx / ln * fs * 2.4
        if flat and abs(dy) < 1:
            ny = abs(ny) if d["a"][1 if view["view"] != "iso" else 2] <= 0 or proj == "top" else -abs(ny)
        if flat and abs(dx) < 1:
            nx = -abs(nx)
        a2, b2 = (a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)
        mx, my = (a2[0] + b2[0]) / 2 + nx * 0.7, (a2[1] + b2[1]) / 2 + ny * 0.7
        ang = math.degrees(math.atan2(dy, dx))
        if ang > 90 or ang < -90:
            ang += 180
        dim_geo.append((d, a, b, a2, b2, mx, my, ang))
        half = len(d["label"]) * fs * 0.3
        horiz = abs(math.cos(math.radians(ang)))
        ex, ey = half * horiz + fs * 0.6 * (1 - horiz), fs * 0.6 * horiz + half * (1 - horiz)
        minx, maxx = min(minx, mx - ex, a2[0], b2[0]), max(maxx, mx + ex, a2[0], b2[0])
        miny, maxy = min(miny, my - ey, a2[1], b2[1]), max(maxy, my + ey, a2[1], b2[1])
    pad = span * (0.06 if thumb else 0.05)
    vb = (minx - pad, miny - pad, maxx - minx + 2 * pad, maxy - miny + 2 * pad)
    label = {"front": "front", "side": "side", "top": "top"}.get(proj, view["view"])
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb[0]:.0f} {vb[1]:.0f} {vb[2]:.0f} {vb[3]:.0f}" '
           f'role="img" aria-label="Drawing, {escape(label)} view" class="cad-svg" data-mode="{mode}">']
    if not thumb:
        step = 10 ** math.floor(math.log10(span / 2)) if span > 10 else 1
        out.append(f'<g stroke="{"#e2e8f0" if mode == "technical" else "#eef2f7"}" stroke-width="{sw / 2:.1f}">')
        gx = math.floor(vb[0] / step) * step
        while gx < vb[0] + vb[2]:
            out.append(f'<line x1="{gx:.0f}" y1="{vb[1]:.0f}" x2="{gx:.0f}" y2="{vb[1] + vb[3]:.0f}"/>')
            gx += step
        gy = math.floor(vb[1] / step) * step
        while gy < vb[1] + vb[3]:
            out.append(f'<line x1="{vb[0]:.0f}" y1="{gy:.0f}" x2="{vb[0] + vb[2]:.0f}" y2="{gy:.0f}"/>')
            gy += step
        out.append("</g>")
    # gate cladding
    if view.get("sheet_h") and (proj is None or proj == "front"):
        y0 = view.get("sheet_y0", 0)
        for x0, lw in view.get("leaves", []):
            a, b = P((x0, y0, 0)), P((x0 + lw, y0 + view["sheet_h"], 0))
            fill = steel if mode == "render" else "#94a3b8"
            out.append(f'<rect x="{min(a[0], b[0]):.0f}" y="{min(a[1], b[1]):.0f}" width="{abs(b[0] - a[0]):.0f}" '
                       f'height="{abs(b[1] - a[1]):.0f}" fill="{fill}" fill-opacity="{.9 if mode == "render" else .35}"/>')
    # glass panes and boards (under the steel); technical drawings keep them pale
    panels = view.get("panels", [])
    if proj in ("front", "side"):
        panels = []  # boards are edges in elevation; the steel shows them
    top_z = view["box"][2] if view["view"] == "iso" else None

    def paint_panels(group):
        for pn in group:
            fill, op = PANEL_FILL.get(pn["kind"], ("#e2e8f0", .5))
            if op == 0:
                continue
            if mode == "technical":
                op = min(op, .35)
            poly = " ".join(f"{P(p)[0]:.0f},{P(p)[1]:.0f}" for p in pn["poly"])
            out.append(f'<polygon points="{poly}" fill="{fill}" fill-opacity="{op}" stroke="#64748b" stroke-width="{sw / 2:.1f}"/>')
            if mode == "render" and pn["kind"].startswith(("glass_clear", "top_glass")):
                p0, p2 = P(pn["poly"][0]), P(pn["poly"][2])
                out.append(f'<line x1="{p0[0] + (p2[0] - p0[0]) * .15:.0f}" y1="{p0[1] + (p2[1] - p0[1]) * .55:.0f}" '
                           f'x2="{p0[0] + (p2[0] - p0[0]) * .45:.0f}" y2="{p0[1] + (p2[1] - p0[1]) * .2:.0f}" '
                           f'stroke="#ffffff" stroke-opacity=".8" stroke-width="{sw * 2:.0f}" stroke-linecap="round"/>')

    def _z(q):
        return sum(p[2] for p in q["poly"]) / len(q["poly"])
    ordered = sorted(panels, key=_z)
    # a table top lies on the frame: drawn over the steel; shelves and glass panes sit inside it
    over = [pn for pn in ordered if top_z is not None and proj is None and _z(pn) >= top_z * 0.9]
    paint_panels([pn for pn in ordered if pn not in over])
    # members: smaller profiles first, frame on top; thickness from the real profile size
    for mm in sorted(members, key=lambda q: PROFILES[q.code][2]):
        if mm.length <= 120:
            continue
        w = max(PROFILES[mm.code][2] * (0.9 if not flat else 1.0), sw * 2)
        col = steel if mode == "render" else colour[mm.code]
        out.append(f'<g stroke="{col}" stroke-width="{w:.0f}" stroke-linecap="square" stroke-linejoin="miter" fill="none" '
                   f'data-member="{escape(mm.name)}"><title>{escape(mm.name)} · {escape(PROFILES[mm.code][0])} · {mm.length} mm × {mm.qty}</title>')
        if mm.path:
            out.append('<polyline points="' + " ".join(f"{P(p)[0]:.0f},{P(p)[1]:.0f}" for p in mm.path) + '"/>')
        else:
            for a3, b3 in mm.segs:
                a, b = P(a3), P(b3)
                out.append(f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{b[0]:.0f}" y2="{b[1]:.0f}"/>')
        if mode == "render" and w > sw * 3:  # a lighter edge so painted steel reads as tube, not a flat line
            out.append(f'<g stroke="#ffffff" stroke-opacity=".18" stroke-width="{w / 4:.0f}">')
            for a3, b3 in ([] if mm.path else mm.segs):
                a, b = P(a3), P(b3)
                out.append(f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{b[0]:.0f}" y2="{b[1]:.0f}"/>')
            out.append("</g>")
        out.append("</g>")
    paint_panels(over)
    # opening marks (casement / awning / sliding)
    if not thumb and (proj is None or proj == "front"):
        for mk in view.get("marks", []):
            pts_ = " ".join(f"{P(p)[0]:.0f},{P(p)[1]:.0f}" for p in mk)
            out.append(f'<polyline points="{pts_}" fill="none" stroke="#0f172a" stroke-width="{sw:.1f}" stroke-dasharray="{sw * 4:.0f} {sw * 3:.0f}"/>')
    # dimensions, always dark ink
    for d, a, b, a2, b2, mx, my, ang in dim_geo:
        out.append(f'<g stroke="#334155" stroke-width="{sw:.1f}"><line x1="{a2[0]:.0f}" y1="{a2[1]:.0f}" x2="{b2[0]:.0f}" y2="{b2[1]:.0f}"/>'
                   f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{a2[0]:.0f}" y2="{a2[1]:.0f}" stroke-dasharray="{sw * 3:.0f}"/>'
                   f'<line x1="{b[0]:.0f}" y1="{b[1]:.0f}" x2="{b2[0]:.0f}" y2="{b2[1]:.0f}" stroke-dasharray="{sw * 3:.0f}"/></g>'
                   f'<text x="{mx:.0f}" y="{my:.0f}" font-size="{fs:.0f}" fill="#0f172a" text-anchor="middle" dominant-baseline="middle" '
                   f'font-family="system-ui,sans-serif" font-weight="700" paint-order="stroke" stroke="#ffffff" stroke-width="{fs / 5:.0f}" '
                   f'transform="rotate({ang:.0f} {mx:.0f} {my:.0f})">{escape(d["label"])}</text>')
    if mode == "technical" and not thumb:
        lx, ly = vb[0] + pad * 0.3, vb[1] + pad * 0.3
        for i, c in enumerate(codes):
            out.append(f'<rect x="{lx:.0f}" y="{ly + i * fs * 1.4:.0f}" width="{fs:.0f}" height="{fs * 0.6:.0f}" fill="{colour[c]}"/>'
                       f'<text x="{lx + fs * 1.3:.0f}" y="{ly + i * fs * 1.4 + fs * 0.55:.0f}" font-size="{fs * 0.75:.0f}" fill="#334155" '
                       f'font-family="system-ui,sans-serif">{escape(PROFILES[c][0])}</text>')
    out.append("</svg>")
    return "".join(out)


# ------------------------------------------------------------------ catalogue
# Each preset is a starting point the welder edits: a family plus dimensions. Pictures are drawn
# from the same geometry the cut list uses, so the catalogue never shows something we can't build.
CATEGORIES = [("windows", "Windows", "bi-window"), ("furniture", "Furniture", "bi-lamp"),
              ("gates", "Gates & doors", "bi-door-closed"), ("grilles", "Security grilles", "bi-grid-3x3"),
              ("railings", "Railings & fencing", "bi-bricks"), ("structures", "Shelters, stands & solar", "bi-house")]
PRESETS = {
    # windows (glazed): glass panes, mullions, transoms, opening sashes
    "win_single": ("windows", "Single pane", "steel_window", {"width": 600, "height": 900, "cols": 1, "rows": 1, "openers": 1}),
    "win_2h": ("windows", "2-pane side by side", "steel_window", {"width": 1200, "height": 1200, "cols": 2, "rows": 1, "openers": 2}),
    "win_2v": ("windows", "2-pane stacked", "steel_window", {"width": 600, "height": 1200, "cols": 1, "rows": 2, "openers": 1}),
    "win_3": ("windows", "3-pane", "steel_window", {"width": 1500, "height": 1200, "cols": 3, "rows": 1, "openers": 2}),
    "win_4": ("windows", "4-pane (2×2)", "steel_window", {"width": 1200, "height": 1200, "cols": 2, "rows": 2, "openers": 2}),
    "win_6": ("windows", "6-pane (3×2)", "steel_window", {"width": 1500, "height": 1200, "cols": 3, "rows": 2, "openers": 2}),
    "win_8": ("windows", "8-pane (4×2)", "steel_window", {"width": 1800, "height": 1200, "cols": 4, "rows": 2, "openers": 2}),
    "win_9": ("windows", "9-pane (3×3)", "steel_window", {"width": 1200, "height": 1500, "cols": 3, "rows": 3, "openers": 2}),
    "win_12": ("windows", "12-pane (4×3)", "steel_window", {"width": 1600, "height": 1500, "cols": 4, "rows": 3, "openers": 2}),
    "win_16": ("windows", "16-pane (4×4)", "steel_window", {"width": 1600, "height": 1800, "cols": 4, "rows": 4, "openers": 4}),
    "win_sliding": ("windows", "Sliding window", "steel_window", {"width": 1500, "height": 1200, "cols": 2, "rows": 1, "opening": "sliding", "openers": 1}),
    "win_awning": ("windows", "Awning (top-hung)", "steel_window", {"width": 900, "height": 600, "cols": 1, "rows": 1, "opening": "awning", "openers": 1}),
    "win_arched": ("windows", "Arched window", "steel_window", {"width": 1200, "height": 1800, "cols": 2, "rows": 2, "arched": "yes", "openers": 2}),
    "win_french": ("windows", "French window", "steel_window", {"width": 1200, "height": 2100, "cols": 2, "rows": 3, "openers": 6}),
    "win_industrial": ("windows", "Industrial grid", "steel_window", {"width": 2400, "height": 1800, "cols": 6, "rows": 4, "openers": 2, "opening": "awning"}),
    "win_fixed": ("windows", "Fixed picture window", "steel_window", {"width": 1800, "height": 1200, "cols": 3, "rows": 1, "opening": "fixed", "openers": 0}),
    # furniture
    "bed_single": ("furniture", "Single bed", "bed", {"width": 900, "length": 1900, "head_bars": 4}),
    "bed_double": ("furniture", "Double bed", "bed", {"width": 1370, "length": 1900}),
    "bed_queen": ("furniture", "Queen bed", "bed", {"width": 1520, "length": 2000, "head_bars": 6}),
    "bed_king": ("furniture", "King bed", "bed", {"width": 1830, "length": 2000, "head_bars": 7}),
    "bed_platform": ("furniture", "Platform bed (no boards)", "bed", {"width": 1520, "length": 2000, "leg_height": 250, "head_height": 0, "foot_height": 0, "slats": 12}),
    "tbl_coffee": ("furniture", "Coffee table", "table", {"length": 1100, "width": 600, "height": 450, "top": "glass", "top_mm": 10, "shelf": "yes", "frame": "TUBE_30x30"}),
    "tbl_dining": ("furniture", "Dining table", "table", {"length": 1800, "width": 900, "height": 750, "top": "wood", "top_mm": 30, "legs": 6}),
    "tbl_console": ("furniture", "Console table", "table", {"length": 1200, "width": 350, "height": 800, "top": "wood", "top_mm": 25, "shelf": "yes", "frame": "TUBE_25x25"}),
    "tbl_side": ("furniture", "Side table", "table", {"length": 500, "width": 500, "height": 550, "top": "wood", "top_mm": 18, "frame": "TUBE_25x25"}),
    "tbl_desk": ("furniture", "Office desk", "table", {"length": 1400, "width": 700, "height": 750, "top": "wood", "top_mm": 25}),
    "tbl_bench": ("furniture", "Bench", "table", {"length": 1500, "width": 350, "height": 450, "top": "wood", "top_mm": 30, "frame": "TUBE_40x40"}),
    "tbl_workshop": ("furniture", "Workshop table", "table", {"length": 1800, "width": 800, "height": 900, "top": "steel", "legs": 6, "shelf": "yes", "frame": "TUBE_50x50", "finish": "grey"}),
    "tbl_dressing": ("furniture", "Dressing table", "table", {"length": 1000, "width": 450, "height": 760, "top": "glass", "top_mm": 8, "frame": "TUBE_25x25", "finish": "white"}),
    "sh_book": ("furniture", "Bookshelf", "shelf", {"width": 900, "depth": 300, "height": 1800, "shelves": 5}),
    "sh_tv": ("furniture", "TV stand", "shelf", {"width": 1600, "depth": 400, "height": 550, "shelves": 2, "brace": "no", "frame": "TUBE_40x40"}),
    "sh_shoe": ("furniture", "Shoe rack", "shelf", {"width": 900, "depth": 300, "height": 600, "shelves": 3, "top": "none", "brace": "no"}),
    "sh_kitchen": ("furniture", "Kitchen shelving", "shelf", {"width": 1200, "depth": 400, "height": 1800, "shelves": 4, "top": "steel", "top_mm": 4, "finish": "white"}),
    "sh_display": ("furniture", "Shop display rack", "shelf", {"width": 1200, "depth": 450, "height": 1800, "shelves": 5, "top": "glass", "top_mm": 8, "finish": "charcoal"}),
    "sh_storage": ("furniture", "Storage rack", "shelf", {"width": 1800, "depth": 600, "height": 2100, "shelves": 4, "top": "steel", "top_mm": 4, "frame": "TUBE_40x40", "rail": "ANGLE_40x40", "finish": "galvanised"}),
    # gates & doors
    "gate_double": ("gates", "Double swing gate", "gate", {}),
    "gate_single": ("gates", "Single swing gate", "gate", {"width": 1200, "height": 1800, "leaves": 1}),
    "gate_pedestrian": ("gates", "Pedestrian gate", "gate", {"width": 1000, "height": 2000, "leaves": 1, "sheet_height": 0, "frame": "TUBE_40x40"}),
    "gate_solid": ("gates", "Solid-panel gate", "gate", {"width": 3600, "height": 2100, "leaves": 2, "sheet_height": 2000}),
    "gate_bars": ("gates", "Vertical-bar gate", "gate", {"width": 3000, "height": 1800, "leaves": 2, "sheet_height": 0}),
    "furn_bunk": ("furniture", "Bunk bed", "bunk_bed", {}),
    "furn_bunk_wide": ("furniture", "Bunk bed (3/4 width)", "bunk_bed", {"width": 1070}),
    "furn_wardrobe2": ("furniture", "2-door wardrobe", "wardrobe", {}),
    "furn_wardrobe3": ("furniture", "3-door wardrobe", "wardrobe", {"width": 1800, "doors": 3}),
    "furn_locker": ("furniture", "Steel locker", "wardrobe", {"width": 400, "depth": 450, "height": 1800, "doors": 1, "shelves": 2, "hanging": "no", "top": "steel", "top_mm": 4, "finish": "grey"}),
    "furn_cabinet": ("furniture", "Filing / storage cabinet", "wardrobe", {"width": 900, "depth": 450, "height": 1000, "doors": 2, "shelves": 2, "hanging": "no", "top": "steel", "top_mm": 4, "finish": "charcoal"}),
    "furn_chair": ("furniture", "Dining chair", "chair", {}),
    "furn_stool": ("furniture", "Stool", "chair", {"back_h": 0, "seat_w": 350, "seat_d": 350}),
    "furn_barstool": ("furniture", "Bar stool", "chair", {"back_h": 0, "seat_h": 750, "seat_w": 380, "seat_d": 380, "footrest": "yes"}),
    "door_security": ("gates", "Security door", "door", {}),
    "door_security_half": ("gates", "Security door (sheet + bars)", "door", {"style": "half"}),
    "door_solid": ("gates", "Solid steel door", "door", {"style": "sheet"}),
    "door_french": ("gates", "French door (glazed, double)", "door", {"width": 1500, "leaves": 2, "style": "glass", "frame": "TUBE_40x40", "leaf_profile": "TUBE_30x30"}),
    "door_double": ("gates", "Double security door", "door", {"width": 1500, "leaves": 2, "style": "bars"}),
    "gate_sliding": ("gates", "Sliding gate (track)", "sliding_gate", {}),
    "gate_sliding_solid": ("gates", "Sliding gate (solid)", "sliding_gate", {"sheet_height": 1700}),
    "gate_cantilever": ("gates", "Cantilever sliding gate", "sliding_gate", {"kind": "cantilever"}),
    "rail_balcony": ("railings", "Balcony railing", "railing", {}),
    "rail_stair": ("railings", "Stair railing", "railing", {"kind": "stair", "length": 3000, "height": 900}),
    "rail_veranda": ("railings", "Veranda railing", "railing", {"length": 6000, "height": 900, "spacing": 120}),
    "fence_bars": ("railings", "Bar fence", "fence", {}),
    "fence_mesh": ("railings", "Mesh fence", "fence", {"infill": "mesh", "frame": "TUBE_50x50"}),
    "fence_palisade": ("railings", "Palisade fence", "fence", {"infill": "palisade", "height": 2100, "spacing": 80}),
    "st_carport1": ("structures", "Single carport", "shelter", {"width": 3000, "depth": 5500}),
    "st_carport2": ("structures", "Double carport", "shelter", {}),
    "st_canopy": ("structures", "Wall canopy / veranda roof", "shelter", {"kind": "canopy", "width": 4000, "depth": 2500, "height": 2400, "fall": 300}),
    "st_pergola": ("structures", "Pergola", "shelter", {"kind": "pergola", "width": 4000, "depth": 3000, "purlin_every": 300, "purlin": "RECT_40x20", "gutter": "no"}),
    "st_tank1000": ("structures", "Tank stand 1,000 L", "tank_stand", {"tank": "1000", "height": 2000}),
    "st_tank2500": ("structures", "Tank stand 2,500 L", "tank_stand", {}),
    "st_tank5000": ("structures", "Tank stand 5,000 L", "tank_stand", {"tank": "5000", "height": 3000}),
    "st_solar4": ("structures", "Solar frame, 4 panels", "solar_mount", {"panels": 4}),
    "st_solar8": ("structures", "Solar frame, 8 panels (2 rows)", "solar_mount", {"panels": 8, "rows": 2}),
    # grilles (burglar bars: bars, not glass)
    "gr_window": ("grilles", "Window burglar bars", "window", {}),
    "gr_large": ("grilles", "Large window grille", "window", {"width": 2400, "height": 1500, "rails": 3, "lugs": 10}),
    "gr_shop": ("grilles", "Shop front grille", "window", {"width": 3000, "height": 2400, "spacing": 100, "rails": 4, "lugs": 14, "frame": "TUBE_40x40"}),
}
# Asked for, not modelled yet: the studio says so rather than drawing something it can't cost.
NOT_YET: list[str] = []


def preset_params(key: str) -> tuple[str, dict] | None:
    if key not in PRESETS:
        return None
    _, _, design, params = PRESETS[key]
    return design, {k: str(v) for k, v in params.items()}


_THUMBS: dict[str, str] = {}


def preset_thumb(key: str) -> str:
    """Catalogue picture of a preset, drawn from its geometry (cached; presets never change at runtime)."""
    if key not in _THUMBS:
        design, params = preset_params(key)
        b = build(design, params)
        _THUMBS[key] = "" if "error" in b else draw(b["members"], b["sheets"], b["view"], b["values"], thumb=True)
    return _THUMBS[key]


def catalogue() -> list[dict]:
    out = []
    for code, label, icon in CATEGORIES:
        items = [{"key": k, "label": p[1], "design": p[2], "svg": preset_thumb(k)} for k, p in PRESETS.items() if p[0] == code]
        out.append({"code": code, "label": label, "icon": icon, "items": items})
    return out
