"""Workshop cutting sheet as an A4 PDF: drawing, dimensions, cut list, how to cut each stock length,
sheets and hardware to collect. Built from the same estimate the studio shows, so the floor and the
quote never disagree."""
from __future__ import annotations

import io
import math

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from inventory.services import welding_cad as C

INK = colors.HexColor("#0f172a")
MUTED = colors.HexColor("#64748b")
LINE = colors.HexColor("#e2e8f0")
PIECE = [colors.HexColor(c) for c in ("#99f6e4", "#bfdbfe", "#fed7aa", "#ddd6fe", "#fecdd3", "#d9f99d")]


class _Sheet:
    def __init__(self, title: str, business: str, ref: str = ""):
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=A4)
        self.c.setTitle(f"Cutting sheet · {title}")
        self.W, self.H = A4
        self.m = 14 * mm
        self.title, self.business, self.ref = title, business, ref
        self.page = 0
        self.new_page()

    def new_page(self):
        if self.page:
            self.c.showPage()
        self.page += 1
        c = self.c
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(self.m, self.H - self.m - 4 * mm, f"Cutting sheet · {self.title}"[:80])
        c.setFont("Helvetica", 8.5)
        c.setFillColor(MUTED)
        when = timezone.localtime().strftime("%d %b %Y %H:%M")
        c.drawString(self.m, self.H - self.m - 9 * mm, f"{self.business}{'  ·  ' + self.ref if self.ref else ''}  ·  {when}")
        c.drawRightString(self.W - self.m, self.H - self.m - 4 * mm, f"Page {self.page}")
        c.setStrokeColor(LINE)
        c.line(self.m, self.H - self.m - 11 * mm, self.W - self.m, self.H - self.m - 11 * mm)
        self.y = self.H - self.m - 17 * mm

    def need(self, h):
        if self.y - h < self.m + 8 * mm:
            self.new_page()

    def heading(self, text):
        self.need(12 * mm)
        self.c.setFillColor(INK)
        self.c.setFont("Helvetica-Bold", 11)
        self.c.drawString(self.m, self.y, text)
        self.y -= 6 * mm

    def text(self, s, size=8.5, colour=MUTED, indent=0):
        """Wrapped to the page width."""
        from reportlab.lib.utils import simpleSplit

        for line in simpleSplit(s, "Helvetica", size, self.W - 2 * self.m - indent):
            self.need(5 * mm)
            self.c.setFillColor(colour)
            self.c.setFont("Helvetica", size)
            self.c.drawString(self.m + indent, self.y, line)
            self.y -= 4.5 * mm

    def table(self, cols, rows, widths, align=None):
        align = align or ["l"] * len(cols)
        x0 = self.m

        def row(vals, bold=False):
            self.need(6 * mm)
            self.c.setFont("Helvetica-Bold" if bold else "Helvetica", 8.5)
            self.c.setFillColor(INK if not bold else MUTED)
            x = x0
            for v, w, al in zip(vals, widths, align):
                v = str(v)
                if al == "r":
                    self.c.drawRightString(x + w - 2 * mm, self.y, v)
                else:
                    self.c.drawString(x + 1 * mm, self.y, v[: int(w / mm / 1.7)])
                x += w
            self.c.setStrokeColor(LINE)
            self.c.line(x0, self.y - 1.8 * mm, x0 + sum(widths), self.y - 1.8 * mm)
            self.y -= 5.5 * mm
        row(cols, bold=True)
        for r in rows:
            row(r)
        self.y -= 2 * mm

    def drawing(self, members, view, values):
        """The piece as line work in the same projection as the studio's main drawing."""
        P = C._projector(view["view"], None)
        segs = []
        for mm_ in members:
            if mm_.length <= 120:
                continue
            if mm_.path:
                segs += [(mm_.path[i], mm_.path[i + 1], mm_.code) for i in range(len(mm_.path) - 1)]
            else:
                segs += [(a, b, mm_.code) for a, b in mm_.segs]
        if not segs:
            return
        pts = [P(p) for a, b, _ in segs for p in (a, b)]
        minx, maxx = min(p[0] for p in pts), max(p[0] for p in pts)
        miny, maxy = min(p[1] for p in pts), max(p[1] for p in pts)
        box_w, box_h = self.W - 2 * self.m, 85 * mm
        self.need(box_h + 4 * mm)
        k = min(box_w / max(maxx - minx, 1), box_h / max(maxy - miny, 1)) * 0.92
        ox = self.m + (box_w - (maxx - minx) * k) / 2
        top = self.y
        codes = list(dict.fromkeys(code for *_, code in segs))
        cols = {code: colors.HexColor(C.PROFILE_COLOURS[i % len(C.PROFILE_COLOURS)]) for i, code in enumerate(codes)}
        for a, b, code in segs:
            pa, pb = P(a), P(b)
            self.c.setStrokeColor(cols[code])
            self.c.setLineWidth(max(0.6, C.PROFILES[code][2] * k * 0.6))
            self.c.line(ox + (pa[0] - minx) * k, top - (pa[1] - miny) * k, ox + (pb[0] - minx) * k, top - (pb[1] - miny) * k)
        self.c.setLineWidth(1)
        self.y = top - (maxy - miny) * k - 4 * mm
        x = self.m
        self.c.setFont("Helvetica", 7.5)
        for code in codes:
            self.c.setFillColor(cols[code])
            self.c.rect(x, self.y, 4 * mm, 2.2 * mm, fill=1, stroke=0)
            self.c.setFillColor(INK)
            label = C.PROFILES[code][0]
            self.c.drawString(x + 5 * mm, self.y + 0.3 * mm, label)
            x += 9 * mm + self.c.stringWidth(label, "Helvetica", 7.5)
        self.y -= 7 * mm

    def stock_bars(self, plan):
        for code, p in plan.items():
            self.need(12 * mm)
            self.c.setFillColor(INK)
            self.c.setFont("Helvetica-Bold", 9)
            self.c.drawString(self.m, self.y, f"{p['label']} · {p['count']} × {p['stock']:,} mm · {p['waste_pct']}% offcut")
            self.y -= 5 * mm
            full = self.W - 2 * self.m - 14 * mm
            for i, bar in enumerate(p["view"], 1):
                self.need(7 * mm)
                self.c.setFont("Helvetica", 7)
                self.c.setFillColor(MUTED)
                self.c.drawString(self.m, self.y + 1 * mm, f"#{i}")
                x = self.m + 8 * mm
                for j, pc in enumerate(bar["pieces"]):
                    w = full * pc["pct"] / 100
                    self.c.setFillColor(PIECE[j % len(PIECE)])
                    self.c.setStrokeColor(colors.white)
                    self.c.rect(x, self.y, w, 4.5 * mm, fill=1, stroke=1)
                    self.c.setFillColor(INK)
                    if w > 9 * mm:
                        self.c.drawCentredString(x + w / 2, self.y + 1.4 * mm, str(pc["length"]))
                    x += w
                if bar["offcut"] > 0:
                    w = full * bar["offcut_pct"] / 100
                    self.c.setFillColor(colors.HexColor("#f1f5f9"))
                    self.c.rect(x, self.y, w, 4.5 * mm, fill=1, stroke=0)
                    if w > 12 * mm:
                        self.c.setFillColor(MUTED)
                        self.c.drawCentredString(x + w / 2, self.y + 1.4 * mm, f"off {bar['offcut']}")
                self.y -= 6 * mm
            if p.get("joined"):
                self.text(f"{len(p['joined'])} piece(s) longer than one length: join two lengths (weld and grind flush).", indent=0)
            self.y -= 2 * mm

    def done(self) -> bytes:
        self.c.setFont("Helvetica", 7)
        self.c.setFillColor(MUTED)
        self.c.drawString(self.m, self.m, f"Saw cut (kerf) {C.KERF} mm included between pieces. Measure twice, cut once.")
        self.c.save()
        return self.buf.getvalue()


def cut_sheet_pdf(r: dict, *, title: str, business: str, ref: str = "", built: dict | None = None,
                  items: list[dict] | None = None) -> bytes:
    """r: an estimate (or estimate_many) result. built: the single design's build() output for the drawing."""
    s = _Sheet(title, business, ref)
    if r.get("structural_note"):
        s.text("! " + r["structural_note"], colour=colors.HexColor("#b45309"))
        s.y -= 3 * mm
    if built is not None:
        s.heading("Drawing")
        s.drawing(built["members"], built["view"], built["values"])
        vals = built["values"]
        dims = [f"{p.label}: {vals[p.key]} mm" for p in C.DESIGNS[built["design"]]["params"] if p.kind == "mm" and p.key in vals]
        for i in range(0, len(dims), 3):
            s.text("   ·   ".join(dims[i:i + 3]), colour=INK)
        s.y -= 2 * mm
    if items:
        s.heading("Pieces in this job")
        for it in items:
            s.text(f"{it['qty']} × {it['label']}", colour=INK)
        s.y -= 2 * mm
    s.heading("Cut list" + (f" for {r['qty']}" if r.get("qty", 1) > 1 else ""))
    s.table(["Part", "Profile", "Length", "Qty"],
            [(c["name"], c["profile"], f"{c['length']:,} mm", c["qty"]) for c in r["cut_list"]],
            [70 * mm, 60 * mm, 28 * mm, 24 * mm], ["l", "l", "r", "r"])
    s.heading("How to cut each length")
    s.stock_bars(r["plan"])
    sheets = [ln for ln in r["lines"] if ln["unit"] == "sheet"]
    other = [ln for ln in r["lines"] if ln["unit"] not in ("sheet",) and not ln["code"].startswith(tuple(C.PROFILES))]
    if sheets:
        s.heading("Sheets")
        s.table(["Sheet", "Qty", "For"], [(ln["name"], ln["qty"], ln["why"]) for ln in sheets],
                [70 * mm, 20 * mm, 92 * mm], ["l", "r", "l"])
    if other:
        s.heading("Also collect")
        s.table(["Item", "Qty", "Unit", "Note"], [(ln["name"], ln["qty"], ln["unit"], ln["why"]) for ln in other],
                [70 * mm, 18 * mm, 24 * mm, 70 * mm], ["l", "r", "l", "l"])
    c = r["counts"]
    s.text(f"{c['cuts']} cuts · {c['joints']} weld joints · about {c['rods']} rods · {c['paint_area']} m² to paint · "
           f"about {c['labour_hours']} h of work", colour=INK)
    return s.done()
