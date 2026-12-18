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
}
PROFILE_COLOURS = ["#0f766e", "#2563eb", "#c2410c", "#7c3aed", "#be123c", "#4d7c0f"]


def _perimeter_m(code: str) -> float:
    _, kind, size, _ = PROFILES[code]
    s = size / 1000
    return {"square": 4 * s, "round": math.pi * s, "flat": 2 * s + 0.006, "angle": 4 * s}[kind]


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
}


def clean_params(design: str, data) -> tuple[dict, list[str]]:
    """Read and clamp inputs; returns (values, notes about anything adjusted)."""
    spec = DESIGNS[design]
    values, notes = {}, []
    for p in spec["params"]:
        raw = (data.get(p.key) if data is not None else None)
        if p.kind == "profile":
            values[p.key] = raw if raw in PROFILES else p.default
            continue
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


BUILDERS = {"bed": build_bed, "window": build_window, "gate": build_gate}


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


def estimate(design: str, data, prices: dict | None = None, *, labour_rate=None, margin_pct=25) -> dict:
    """prices: {material code: (unit cost Decimal or None, confirmed bool, material id)}."""
    if design not in DESIGNS:
        design = "bed"
    values, notes = clean_params(design, data)
    members, sheets, view = BUILDERS[design](values)
    plan = stock_plan(members)
    prices = prices or {}

    pieces = sum(mm.qty for mm in members if mm.length > 120)
    lugs = sum(mm.qty for mm in members if mm.length <= 120)
    joints = 2 * sum(mm.qty for mm in members)
    cuts = sum(mm.qty for mm in members)
    max_size = max(PROFILES[mm.code][2] for mm in members)
    rods = sum(mm.qty * 2 * (1 if PROFILES[mm.code][2] <= 25 else 2 if PROFILES[mm.code][2] <= 50 else 3) for mm in members)
    paint_area = sum(mm.qty * mm.length / 1000 * _perimeter_m(mm.code) for mm in members)
    paint_area += sum(s["w"] * s["h"] / 1e6 * 2 * s["qty"] for s in sheets)
    primer_l = paint_area / 8
    gloss_l = paint_area * 2 / 10
    thinner_l = (primer_l + gloss_l) * 0.1
    labour_h = (30 + cuts * 4 + joints * 8 + paint_area * 10) / 60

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
        cost, confirmed, mid = prices.get(code, (None, False, None))
        lines.append({"code": code, "name": label, "qty": qty, "unit": unit, "why": why, "material_id": mid,
                      "unit_cost": cost, "confirmed": confirmed,
                      "total": _d(cost * Decimal(qty)) if cost is not None else None})

    for code, p in plan.items():
        add(code, PROFILES[code][0], p["count"], f"{p['stock'] / 1000:g} m length",
            f"{sum(len(b) for b in p['bars'])} pieces, {p['waste_pct']}% offcut")
    if sheets:
        area = sum(s["w"] * s["h"] * s["qty"] for s in sheets) / 1e6
        add("SHEET_0.8", "Sheet 0.8 mm (2.4×1.2 m)", sum(sheets_needed(s["w"], s["h"], s["qty"]) for s in sheets),
            "sheet", f"{len(sheets) and sum(s['qty'] for s in sheets)} panel(s), {area:.2f} m² of cladding")
    elec = "ELECTRODE_2.5_PKT" if max_size <= 25 else "ELECTRODE_3.2_PKT"
    add(elec, "Electrodes " + ("2.5" if max_size <= 25 else "3.2") + " mm (5 kg)",
        max(1, math.ceil(rods / (300 if max_size <= 25 else 190))), "packet", f"about {rods} rods for {joints} joints")
    add("DISC_CUT_4IN", "Cutting disc 4 in", max(1, math.ceil(cuts / 25)), "disc", f"{cuts} cuts")
    add("DISC_FLAP_4IN", "Flap disc 4 in", max(1, math.ceil(joints / 40)), "disc", f"{joints} joints to clean")
    for code, n in tins(primer_l, "RED_OXIDE_5L", "RED_OXIDE_1L"):
        add(code, "Red oxide primer " + ("5 L" if code.endswith("5L") else "1 L"), n, "tin", f"{primer_l:.1f} L for {paint_area:.1f} m²")
    for code, n in tins(gloss_l, "PAINT_GLOSS_5L", "PAINT_GLOSS_1L"):
        add(code, "Gloss paint " + ("5 L" if code.endswith("5L") else "1 L"), n, "tin", f"{gloss_l:.1f} L, two coats")
    add("THINNER_1L", "Thinner 1 L", max(1, math.ceil(thinner_l)), "tin", f"{thinner_l:.1f} L")
    if design == "gate":
        n = values["leaves"]
        add("HINGE_5IN", "Hinge 5 in (pair)", n * (2 if values["height"] > 1500 else 1), "pair", "per leaf")
        add("LOCK_PADLOCK", "Padlock hasp & staple", 1, "set", "")
        if n == 2:
            add("TOWER_BOLT", "Tower bolt 6 in", 2, "piece", "drop bolts for the fixed leaf")

    known = [ln for ln in lines if ln["total"] is not None]
    materials = sum((ln["total"] for ln in known), Decimal("0"))
    unknown = [ln for ln in lines if ln["total"] is None]
    suggested = [ln for ln in known if not ln["confirmed"]]
    rate = None
    if labour_rate not in (None, ""):
        try:
            rate = Decimal(str(labour_rate).replace(",", ""))
            rate = rate if rate.is_finite() and rate >= 0 else None
        except Exception:
            rate = None
    labour = _d(rate * Decimal(str(round(labour_h, 1)))) if rate is not None else None  # bill the hours shown
    try:
        margin = Decimal(str(margin_pct))
        margin = margin if margin.is_finite() and 0 <= margin <= 300 else Decimal("25")
    except Exception:
        margin = Decimal("25")
    base = materials + (labour or 0)
    profit = _d(base * margin / 100)
    return {
        "design": design, "design_name": DESIGNS[design]["name"], "values": values, "notes": notes,
        "members": members, "sheets": sheets, "plan": plan, "lines": lines,
        "cut_list": [{"name": mm.name, "profile": PROFILES[mm.code][0], "code": mm.code, "length": mm.length,
                      "qty": mm.qty} for mm in members],
        "counts": {"pieces": pieces, "lugs": lugs, "joints": joints, "cuts": cuts, "rods": rods,
                   "paint_area": round(paint_area, 2), "labour_hours": round(labour_h, 1)},
        "materials_cost": _d(materials), "unknown_lines": unknown, "suggested_lines": suggested,
        "labour_rate": rate, "labour_cost": labour, "margin_pct": margin, "profit": profit,
        "price": _d(base + profit), "complete": not unknown and labour is not None,
        "svg": draw(members, sheets, view, values), "assumptions": ASSUMPTIONS,
    }


# ------------------------------------------------------------------ drawing
def draw(members: list[Member], sheets: list[dict], view: dict, values: dict) -> str:
    codes = list(dict.fromkeys(mm.code for mm in members))
    colour = {c: PROFILE_COLOURS[i % len(PROFILE_COLOURS)] for i, c in enumerate(codes)}
    if view["view"] == "iso":
        cos30, sin30 = math.cos(math.radians(30)), 0.5

        def P(pt):
            x, y, z = pt
            return ((x - y) * cos30, -(x + y) * sin30 - z)
    else:
        def P(pt):
            return (pt[0], -pt[1])

    pts = [P(p) for mm in members for seg in mm.segs for p in seg if mm.length > 120]
    for d in view["dims"]:
        pts += [P(d["a"]), P(d["b"])]
    minx, maxx = min(p[0] for p in pts), max(p[0] for p in pts)
    miny, maxy = min(p[1] for p in pts), max(p[1] for p in pts)
    span = max(maxx - minx, maxy - miny, 1)
    pad = span * 0.12
    vb = (minx - pad, miny - pad, maxx - minx + 2 * pad, maxy - miny + 2 * pad)
    sw = span / 260
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb[0]:.0f} {vb[1]:.0f} {vb[2]:.0f} {vb[3]:.0f}" '
           f'role="img" aria-label="Drawing of the {escape(view["view"])} view" class="cad-svg">']
    # grid
    step = 10 ** math.floor(math.log10(span / 2)) if span > 10 else 1
    out.append(f'<g stroke="#e2e8f0" stroke-width="{sw / 2:.1f}">')
    gx = math.floor(vb[0] / step) * step
    while gx < vb[0] + vb[2]:
        out.append(f'<line x1="{gx:.0f}" y1="{vb[1]:.0f}" x2="{gx:.0f}" y2="{vb[1] + vb[3]:.0f}"/>')
        gx += step
    gy = math.floor(vb[1] / step) * step
    while gy < vb[1] + vb[3]:
        out.append(f'<line x1="{vb[0]:.0f}" y1="{gy:.0f}" x2="{vb[0] + vb[2]:.0f}" y2="{gy:.0f}"/>')
        gy += step
    out.append("</g>")
    if view.get("sheet_h"):
        for x0, lw in view.get("leaves", []):
            a, b = P((x0, 0, 0)), P((x0 + lw, view["sheet_h"], 0))
            out.append(f'<rect x="{min(a[0], b[0]):.0f}" y="{min(a[1], b[1]):.0f}" width="{abs(b[0] - a[0]):.0f}" '
                       f'height="{abs(b[1] - a[1]):.0f}" fill="#94a3b8" fill-opacity=".35"/>')
    # members: slats / bars first, frame on top; thickness scales with the real profile size
    for mm in sorted(members, key=lambda q: PROFILES[q.code][2]):
        if mm.length <= 120:
            continue
        w = max(PROFILES[mm.code][2] * (0.9 if view["view"] == "iso" else 1.0), sw * 2)
        out.append(f'<g stroke="{colour[mm.code]}" stroke-width="{w:.0f}" stroke-linecap="square" data-member="{escape(mm.name)}">'
                   f'<title>{escape(mm.name)} · {escape(PROFILES[mm.code][0])} · {mm.length} mm × {mm.qty}</title>')
        for a3, b3 in mm.segs:
            a, b = P(a3), P(b3)
            out.append(f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{b[0]:.0f}" y2="{b[1]:.0f}"/>')
        out.append("</g>")
    # dimensions
    fs = span / 26
    for d in view["dims"]:
        a, b = P(d["a"]), P(d["b"])
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln * fs * 2.4, dx / ln * fs * 2.4
        if view["view"] == "front" and abs(dy) < 1:
            ny = abs(ny)
        if view["view"] == "front" and abs(dx) < 1:
            nx = -abs(nx)
        a2, b2 = (a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)
        mx, my = (a2[0] + b2[0]) / 2 + nx * 0.7, (a2[1] + b2[1]) / 2 + ny * 0.7
        ang = math.degrees(math.atan2(dy, dx))
        if ang > 90 or ang < -90:
            ang += 180
        out.append(f'<g stroke="#334155" stroke-width="{sw:.1f}"><line x1="{a2[0]:.0f}" y1="{a2[1]:.0f}" x2="{b2[0]:.0f}" y2="{b2[1]:.0f}"/>'
                   f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{a2[0]:.0f}" y2="{a2[1]:.0f}" stroke-dasharray="{sw * 3:.0f}"/>'
                   f'<line x1="{b[0]:.0f}" y1="{b[1]:.0f}" x2="{b2[0]:.0f}" y2="{b2[1]:.0f}" stroke-dasharray="{sw * 3:.0f}"/></g>'
                   f'<text x="{mx:.0f}" y="{my:.0f}" font-size="{fs:.0f}" fill="#0f172a" text-anchor="middle" dominant-baseline="middle" '
                   f'font-family="system-ui,sans-serif" font-weight="700" transform="rotate({ang:.0f} {mx:.0f} {my:.0f})">{escape(d["label"])}</text>')
    # legend
    lx, ly = vb[0] + pad * 0.3, vb[1] + pad * 0.3
    for i, c in enumerate(codes):
        out.append(f'<rect x="{lx:.0f}" y="{ly + i * fs * 1.4:.0f}" width="{fs:.0f}" height="{fs * 0.6:.0f}" fill="{colour[c]}"/>'
                   f'<text x="{lx + fs * 1.3:.0f}" y="{ly + i * fs * 1.4 + fs * 0.55:.0f}" font-size="{fs * 0.75:.0f}" fill="#334155" '
                   f'font-family="system-ui,sans-serif">{escape(PROFILES[c][0])}</text>')
    out.append("</svg>")
    return "".join(out)
