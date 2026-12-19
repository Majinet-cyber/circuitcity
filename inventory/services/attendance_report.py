"""Attendance totals for any period: one set of figures for the screen, CSV, PDF, month end and payslips.

Time is cut at the period's edges, so a shift over midnight on the last day of a month is split between
the two months and never counted twice. A shift nobody closed counts to its last recorded event only."""
from __future__ import annotations

import csv
import io
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from inventory.models_attendance import AttendanceAdjustment as Adj
from inventory.models_attendance import AttendanceMonth, TimeLog
from inventory.services import attendance as A

LATE_GRACE_MIN = 15  # the same tolerance as the Time Logs page
SECS = ("shop", "offsite", "break", "away", "away_confirmed", "away_unseen", "worked")


def enabled() -> bool:
    return bool(getattr(settings, "EMAJINET_TIME_REPORTS", False))


def local_day(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, time.min), timezone.get_current_timezone())


def month_window(year: int, month: int):
    first = date(year, month, 1)
    return local_day(first), local_day(first + timedelta(days=monthrange(year, month)[1]))


def previous_month(today=None):
    d = (today or timezone.localdate()).replace(day=1) - timedelta(days=1)
    return d.year, d.month


def _schedule(biz_id):
    """Working hours the business really set. No set hours = lateness is not judged."""
    from timelogs.models import WorkingHours

    rows = list(WorkingHours.objects.filter(business_id=biz_id, is_active=True))

    def start_for(day, location_id):
        for loc in (location_id, None):
            for dow in (day.weekday(), None):
                for w in rows:
                    if w.scheduled_start and w.location_id == loc and w.day_of_week == dow:
                        return w.scheduled_start
        return None
    return start_for


def person(events, start, end, *, schedule=None, location_id=None, now=None) -> dict:
    """One person's figures for [start, end). `events` should reach LOOKBACK_HOURS beyond both edges."""
    now = now or timezone.now()
    t = {k: 0 for k in SECS}
    late = unresolved = unverified = 0
    shifts_out, first_by_day = [], {}
    for sh in A.split_shifts(events, now):
        if not sh.started_at:
            continue
        loc = sh.events[0].location_id
        if location_id and loc != location_id:
            continue
        ivs = A.clip(sh.intervals, start, end)
        begins = start <= sh.started_at < end
        if not ivs and not begins:
            continue
        s = {k: 0 for k in SECS}
        for iv in ivs:
            secs = int((iv["end"] - iv["start"]).total_seconds())
            s["shop" if iv["state"] == "on_duty" else iv["state"]] += secs
            if iv["state"] == "away":
                # The readings start at the event, which is earlier than iv["start"] when the period cut it.
                log = next((e for e in reversed(sh.events) if e.kind == "AWAY" and e.ts <= iv["start"]), None)
                if log and log.verified and log.confirmed_secs:
                    before = int((iv["start"] - log.ts).total_seconds())
                    s["away_confirmed"] += min(secs, max(0, log.confirmed_secs - before))
        s["away_unseen"] = s["away"] - s["away_confirmed"]
        s["worked"] = s["shop"] + s["offsite"]
        for k in SECS:
            t[k] += s[k]
        if begins:
            first_by_day.setdefault(timezone.localtime(sh.started_at).date(), sh)
            unresolved += 1 if sh.needs_review else 0
            unverified += 0 if sh.events[0].verified else 1
        shifts_out.append({
            "start": sh.started_at, "end": sh.ended_at, "location_id": loc,
            "location": sh.events[0].location.name if loc else "", "open": sh.is_open and not sh.needs_review,
            "unresolved": sh.needs_review, "verified": bool(sh.events[0].verified), "carried": not begins, **s,
            "events": [{"label": A.ACTION_LABELS.get(e.kind, e.kind), "at": e.ts, "source": e.source}
                       for e in sh.events],
        })
    scheduled = 0
    for d, sh in first_by_day.items():
        sched = schedule(d, sh.events[0].location_id) if schedule else None
        if not sched:
            continue
        scheduled += 1
        due = timezone.make_aware(datetime.combine(d, sched), timezone.get_current_timezone())
        if sh.started_at > due + timedelta(minutes=LATE_GRACE_MIN):
            late += int((sh.started_at - due).total_seconds() // 60)
    ends = [s["end"] for s in shifts_out if s["end"] and start <= s["end"] < end]
    starts = [s["start"] for s in shifts_out if not s["carried"]]
    return {"days": len(first_by_day), "late_minutes": late, "scheduled_days": scheduled,
            "first_in": min(starts) if starts else None, "last_out": max(ends) if ends else None,
            "unresolved": unresolved, "unverified_arrivals": unverified, "shifts": shifts_out, **t}


def build(biz_id, start, end, *, user_id=None, location_id=None, now=None) -> dict:
    """Everyone's figures for the period, plus what policies proposed and what payroll approved."""
    pad = timedelta(hours=A.LOOKBACK_HOURS)
    qs = (TimeLog.objects.filter(business_id=biz_id, ts__gte=start - pad, ts__lt=end + pad)
          .select_related("user", "location").order_by("user_id", "ts", "id"))
    adj = Adj.objects.filter(business_id=biz_id, started_at__gte=start, started_at__lt=end).exclude(status=Adj.VOID)
    if user_id:
        qs, adj = qs.filter(user_id=user_id), adj.filter(user_id=user_id)
    if location_id:
        adj = adj.filter(location_id=location_id)
    by_user, money = defaultdict(list), defaultdict(lambda: {"open": 0, "approved": Decimal("0"), "minutes": 0})
    for ev in qs:
        by_user[ev.user_id].append(ev)
    for a in adj:
        m = money[a.user_id]
        if a.status in (Adj.PROPOSED, Adj.DISPUTED):
            m["open"] += 1
            m["minutes"] += a.eligible_minutes
        elif a.status == Adj.APPROVED:
            m["approved"] += a.amount or Decimal("0")
    schedule, rows = _schedule(biz_id), []
    for uid, evs in by_user.items():
        p = person(evs, start, end, schedule=schedule, location_id=location_id, now=now)
        if not p["shifts"]:
            continue
        u = evs[0].user
        rows.append({"user_id": uid, "name": u.get_full_name() or u.username or f"User {uid}",
                     "to_review": money[uid]["open"], "review_minutes": money[uid]["minutes"],
                     "approved": money[uid]["approved"], **p})
    rows.sort(key=lambda r: r["name"].lower())
    total = {k: sum(r[k] for r in rows)
             for k in SECS + ("days", "late_minutes", "unresolved", "unverified_arrivals", "to_review",
                              "scheduled_days")}
    total["approved"] = sum((r["approved"] for r in rows), Decimal("0"))
    return {"start": start, "end": end, "rows": rows, "total": total}


def for_payslip(user, business, year, month) -> dict:
    """What a payslip says about attendance: the same figures as the month report."""
    if business is None:
        return {}
    start, end = month_window(year, month)
    rows = build(business.pk, start, end, user_id=user.pk)["rows"]
    if not rows:
        return {"days_worked": 0, "hours_worked": "0.00", "open_shifts": 0}
    p = rows[0]
    return {"days_worked": p["days"],
            "hours_worked": str((Decimal(p["worked"]) / 3600).quantize(Decimal("0.01"))),
            "worked_seconds": p["worked"], "offsite_seconds": p["offsite"], "break_seconds": p["break"],
            "away_seconds": p["away"], "open_shifts": sum(1 for s in p["shifts"] if s["unresolved"] or s["open"])}


# ---------------------------------------------------------------- month end
COLUMNS = (("Days worked", "days"), ("At shop", "shop"), ("Off-site work", "offsite"), ("Total work", "worked"),
           ("Breaks", "break"), ("Away, seen by GPS", "away_confirmed"), ("Away, not confirmed", "away_unseen"),
           ("Minutes late", "late_minutes"), ("Never clocked out", "unresolved"),
           ("Arrivals without GPS", "unverified_arrivals"), ("To review", "to_review"),
           ("Approved deductions", "approved"))


def _plain(r) -> dict:
    """JSON-safe and stable, so two runs over the same records compare equal."""
    def row(x):
        out = {k: (f"{x[k]:.2f}" if k == "approved" else x[k]) for _, k in COLUMNS}
        out.update(scheduled_days=x["scheduled_days"], user_id=x.get("user_id"), name=x.get("name"))
        for k in ("first_in", "last_out"):
            out[k] = x[k].isoformat() if x.get(k) else None
        return out
    return {"rows": [row(x) for x in r["rows"]], "total": row(r["total"])}


def month_row(biz_id, year, month):
    return AttendanceMonth.objects.filter(business_id=biz_id, year=year, month=month).order_by("-version").first()


def close_month(biz_id, year, month, *, user=None, again=False):
    """Save the month once it is over. Repeating returns the saved one; `again` adds a version if the
    figures changed. Returns (row, created)."""
    start, end = month_window(year, month)
    if end > timezone.now():
        raise ValueError("This month is not over yet.")
    last = month_row(biz_id, year, month)
    if last and not again:
        return last, False
    data = _plain(build(biz_id, start, end))
    if last and last.data == data:
        return last, False
    try:
        with transaction.atomic():
            row = AttendanceMonth.objects.create(business_id=biz_id, year=year, month=month, created_by=user,
                                                 data=data, version=(last.version + 1 if last else 1))
            return row, True
    except IntegrityError:  # two workers at once: the other one saved it
        return month_row(biz_id, year, month), False


# ---------------------------------------------------------------- files
def safe_cell(v):
    """Names typed by people must not run as formulas when the file is opened in Excel."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def hm(secs) -> str:
    secs = int(secs or 0)
    return f"{secs // 3600}h {secs % 3600 // 60:02d}m"


def cell(row, key) -> str:
    if key in SECS:
        return hm(row[key])
    if key == "late_minutes" and not row["scheduled_days"]:
        return "No hours set"
    if key == "approved":
        return f"{Decimal(str(row[key])):,.2f}"
    return str(row[key])


def to_csv(r) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    unit = {"approved": " (MWK)", **{k: " (minutes)" for k in SECS}}
    w.writerow(["Name", "First in", "Last out"] + [c + unit.get(k, "") for c, k in COLUMNS])
    for x in r["rows"]:
        line = [safe_cell(x["name"])]
        line += [timezone.localtime(x[k]).strftime("%Y-%m-%d %H:%M") if x[k] else "" for k in ("first_in", "last_out")]
        for _, k in COLUMNS:
            line.append(x[k] // 60 if k in SECS else f"{x[k]:.2f}" if k == "approved" else cell(x, k))
        w.writerow(line)
    return buf.getvalue()


def to_pdf(r, business, label) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ink, muted, line = colors.HexColor("#0f172a"), colors.HexColor("#64748b"), colors.HexColor("#e2e8f0")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=8, leading=10, textColor=ink)
    bold = ParagraphStyle("bb", parent=base, fontName="Helvetica-Bold")
    head = ParagraphStyle("h", parent=bold, textColor=muted, fontSize=7, leading=8.5)
    title = ParagraphStyle("t", parent=bold, fontSize=17, leading=21)
    small = ParagraphStyle("s", parent=base, textColor=muted)
    page = landscape(A4)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f"Attendance {label}", author=business.name)
    story = []
    try:
        if business.logo:
            with business.logo.open("rb") as fh:
                raw = fh.read()
            w, h = ImageReader(io.BytesIO(raw)).getSize()
            k = min(45 * mm / w, 16 * mm / h)
            story += [Image(io.BytesIO(raw), w * k, h * k, hAlign="LEFT"), Spacer(1, 3 * mm)]
    except Exception:
        pass  # a missing logo file never blocks the report
    made = timezone.localtime().strftime("%d %b %Y %H:%M")
    story += [Paragraph(f"Attendance, {escape(label)}", title),
              Paragraph(f"{escape(business.name)}, made {made}", small), Spacer(1, 5 * mm)]
    data = [[Paragraph(x, head) for x in ["Name"] + [c for c, _ in COLUMNS]]]
    for x in r["rows"]:
        data.append([Paragraph(escape(x["name"]), base)] + [Paragraph(cell(x, k), base) for _, k in COLUMNS])
    if r["rows"]:
        data.append([Paragraph("Everyone", bold)] + [Paragraph(cell(r["total"], k), bold) for _, k in COLUMNS])
        wid = (page[0] - 28 * mm - 44 * mm) / len(COLUMNS)
        tb = Table(data, colWidths=[44 * mm] + [wid] * len(COLUMNS), repeatRows=1)
        tb.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.append(tb)
    else:
        story.append(Paragraph("No attendance was recorded in this period.", base))
    story += [Spacer(1, 5 * mm), Paragraph(
        "Total work is time at the shop plus off-site work. Away time is only called seen by GPS while the phone was "
        "sending readings. A shift that was never clocked out counts to its last recorded event. Approved deductions "
        "are in MWK.", small)]

    def foot(c, d):
        c.setFont("Helvetica", 7.5)
        c.setFillColor(muted)
        c.drawRightString(page[0] - 14 * mm, 9 * mm, f"Page {d.page}")
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()
