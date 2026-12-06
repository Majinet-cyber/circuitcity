"""
Analytics story: turns the vertical adapter's raw numbers into what a shop
owner wants to read: how this period compares with the one before, the daily
trend, the best days, what sells, who sells, and a few plain-language insights.

Only real figures are used. Where there is no data, the section is empty and
the template says so; nothing is invented.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _change(now: float, before: float) -> Optional[Dict[str, Any]]:
    """Percent change, or None when there is nothing to compare with."""
    if not before:
        return None
    pct = (now - before) / abs(before) * 100
    return {"pct": round(pct, 1), "up": pct >= 0, "abs": round(abs(pct), 1)}


def _mk(v: float) -> str:
    return f"MK {v:,.0f}"


def build_story(adapter, business, start: date, end: date, kpis: Dict[str, Any], charts: Dict[str, Any],
                vertical: str, location=None, payment_method=None, search_query=None) -> Dict[str, Any]:
    days = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    try:
        prev = adapter.kpis(business=business, start_date=prev_start, end_date=prev_end, location=location,
                            payment_method=payment_method, search_query=search_query) or {}
    except Exception:
        prev = {}

    revenue, profit = _f(kpis.get("revenue")), _f(kpis.get("profit"))
    sales, costs = int(_f(kpis.get("total_sales"))), _f(kpis.get("costs"))
    avg, margin = _f(kpis.get("avg_order_value")), _f(kpis.get("gross_margin"))

    tiles = [
        {"key": "revenue", "label": "Revenue", "value": _mk(revenue), "tone": "in",
         "change": _change(revenue, _f(prev.get("revenue")))},
        {"key": "profit", "label": "Profit", "value": _mk(profit), "tone": "in" if profit >= 0 else "out",
         "change": _change(profit, _f(prev.get("profit")))},
        {"key": "sales", "label": "Total Sales", "value": f"{sales:,}", "tone": "",
         "change": _change(sales, _f(prev.get("total_sales")))},
        {"key": "avg", "label": "Avg Order Value", "value": _mk(avg), "tone": "",
         "change": _change(avg, _f(prev.get("avg_order_value")))},
        {"key": "margin", "label": "Gross Margin", "value": f"{margin:.1f}%", "tone": "",
         "change": ({"pct": round(margin - _f(prev.get("gross_margin")), 1),
                     "up": margin >= _f(prev.get("gross_margin")),
                     "abs": round(abs(margin - _f(prev.get("gross_margin"))), 1), "pts": True}
                    if prev.get("gross_margin") not in (None, "") and _f(prev.get("revenue")) else None)},
        {"key": "costs", "label": "Costs", "value": _mk(costs), "tone": "out",
         "change": _change(costs, _f(prev.get("costs"))), "inverse": True},
    ]

    # ---- Daily trend, every day of the range present (max 120 days drawn) ----
    by_day = {}
    for row in charts.get("sales_trend") or []:
        d = str(row.get("date") or "")[:10]
        if d:
            by_day[d] = row
    trend: List[Dict[str, Any]] = []
    if days <= 120:
        for i in range(days):
            d = start + timedelta(days=i)
            row = by_day.get(d.isoformat(), {})
            trend.append({"d": d.isoformat(), "label": d.strftime("%d %b"), "dow": d.weekday(),
                          "revenue": _f(row.get("revenue")), "profit": _f(row.get("profit")),
                          "count": int(_f(row.get("count")))})
    active_days = [t for t in trend if t["revenue"] > 0]
    best = max(active_days, key=lambda t: t["revenue"]) if active_days else None

    # ---- Weekday pattern: average revenue on each weekday in the range ----
    wk_tot = [0.0] * 7
    wk_n = [0] * 7
    for t in trend:
        wk_tot[t["dow"]] += t["revenue"]
        wk_n[t["dow"]] += 1
    weekdays = [{"day": WEEKDAYS[i], "avg": (wk_tot[i] / wk_n[i]) if wk_n[i] else 0.0} for i in range(7)]
    wk_max = max((w["avg"] for w in weekdays), default=0) or 1
    for w in weekdays:
        w["pct"] = round(w["avg"] / wk_max * 100)
    best_wd = max(weekdays, key=lambda w: w["avg"]) if any(w["avg"] for w in weekdays) else None

    # ---- Top items with share of revenue ----
    top = []
    for p in (charts.get("top_products") or [])[:8]:
        rv = _f(p.get("revenue"))
        top.append({"name": p.get("name") or "Item", "revenue": rv, "units": int(_f(p.get("units_sold"))),
                    "share": round(rv / revenue * 100, 1) if revenue else 0})
    top_max = max((t["revenue"] for t in top), default=0) or 1
    for t in top:
        t["bar"] = round(t["revenue"] / top_max * 100)

    # ---- Mix: categories / brands / plans ----
    sections = {}
    try:
        sections = adapter.vertical_sections(business=business, start_date=start, end_date=end) or {}
    except Exception:
        sections = {}
    mix_title, mix = "", []
    if sections.get("category_mix"):
        mix_title = "Sales by category"
        mix = [{"name": str(c.get("category") or "Other").replace("_", " ").title(), "value": _f(c.get("revenue"))}
               for c in sections["category_mix"]]
    elif sections.get("top_brands"):
        mix_title = "Sales by brand"
        mix = [{"name": b.get("brand") or b.get("name") or "Other", "value": _f(b.get("revenue") or b.get("count"))}
               for b in sections["top_brands"]]
    elif charts.get("plan_mix"):
        mix_title = "Members by plan"
        mix = [{"name": p.get("plan") or p.get("name") or "Plan", "value": _f(p.get("count") or p.get("revenue"))}
               for p in charts["plan_mix"]]
    mix_total = sum(m["value"] for m in mix) or 1
    for m in mix:
        m["share"] = round(m["value"] / mix_total * 100, 1)
    mix = [m for m in mix if m["value"] > 0][:6]

    pay = [{"name": p.get("method_display") or p.get("method") or "Other", "amount": _f(p.get("amount")),
            "share": round(_f(p.get("percentage")), 1)} for p in (charts.get("payment_mix") or [])]

    palette = ["var(--acc)", "#0ea5e9", "#f59e0b", "#10b981", "#8b5cf6", "#ef4444", "#64748b"]
    for group, key in ((mix, "share"), (pay, "share")):
        acc = 0.0
        for i, m in enumerate(group):
            m["color"] = palette[i % len(palette)]
            m["from"] = round(acc, 2)
            acc += m[key]
            m["to"] = round(min(acc, 100.0), 2)

    team = [{"name": a.get("name") or "Staff", "revenue": _f(a.get("revenue")), "units": int(_f(a.get("units_sold") or a.get("count")))}
            for a in (charts.get("top_agents") or [])[:6]]
    team_max = max((a["revenue"] or a["units"] for a in team), default=0) or 1
    for a in team:
        a["bar"] = round((a["revenue"] or a["units"]) / team_max * 100)

    stock = None
    so = charts.get("stock_overview") or {}
    if vertical != "gym" and so:
        cost_v, retail_v = _f(so.get("stock_value")), _f(so.get("stock_retail_value"))
        daily_cogs = (revenue - (profit + costs)) / days if days else 0
        stock = {"cost": cost_v, "retail": retail_v, "potential": max(0.0, retail_v - cost_v) if retail_v else 0.0,
                 "low_count": int(_f(so.get("low_stock_count"))), "low": (so.get("low_stock") or [])[:6],
                 "cover_days": int(cost_v / daily_cogs) if daily_cogs > 0 else None}

    members = None
    if vertical == "gym":
        members = {"active": int(_f(kpis.get("active_members"))), "expiring": int(_f(kpis.get("expiring_soon"))),
                   "checkins_today": int(_f(kpis.get("checkins_today"))),
                   "attendance": _f(kpis.get("attendance_rate")), "missed": int(_f(kpis.get("missed_2_days"))),
                   "new": int(_f(sections.get("new_members"))) if not isinstance(sections.get("new_members"), (list, dict)) else len(sections.get("new_members") or [])}

    # ---- Plain-language insights (each from a real figure) ----
    insights: List[Dict[str, str]] = []
    rc = tiles[0]["change"]
    if rc:
        insights.append({"icon": "bi-graph-up-arrow" if rc["up"] else "bi-graph-down-arrow",
                         "tone": "good" if rc["up"] else "bad",
                         "text": f"Revenue is {'up' if rc['up'] else 'down'} {rc['abs']}% on the previous {days} days."})
    if best:
        insights.append({"icon": "bi-trophy", "tone": "good",
                         "text": f"Best day was {best['label']} with {_mk(best['revenue'])} from {best['count']} sale{'s' if best['count'] != 1 else ''}."})
    if best_wd and len(trend) >= 14 and len(active_days) >= 5:
        full = dict(zip(WEEKDAYS, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]))
        insights.append({"icon": "bi-calendar-week", "tone": "",
                         "text": f"{full[best_wd['day']]}s are your strongest day, averaging {_mk(best_wd['avg'])}."})
    if top and top[0]["share"] >= 1:
        insights.append({"icon": "bi-star", "tone": "",
                         "text": f"{top[0]['name']} brings in {top[0]['share']}% of revenue."})
    credit = next((p for p in pay if "credit" in p["name"].lower()), None)
    if credit and credit["share"] >= 20:
        insights.append({"icon": "bi-exclamation-triangle", "tone": "bad",
                         "text": f"{credit['share']}% of sales were on credit. Follow up on what is owed."})
    if stock and stock["low_count"]:
        insights.append({"icon": "bi-box-seam", "tone": "bad",
                         "text": f"{stock['low_count']} item{'s are' if stock['low_count'] != 1 else ' is'} running low."})
    if members and members["expiring"]:
        insights.append({"icon": "bi-hourglass-split", "tone": "bad",
                         "text": f"{members['expiring']} membership{'s' if members['expiring'] != 1 else ''} expire soon."})
    if revenue and costs > profit > 0:
        insights.append({"icon": "bi-receipt", "tone": "bad",
                         "text": f"Running costs ({_mk(costs)}) are larger than profit. Check the Costs page."})
    if not revenue:
        insights.append({"icon": "bi-info-circle", "tone": "",
                         "text": "No sales recorded in this period yet. Pick a longer range or record a sale."})

    trend_max = max((t["revenue"] for t in trend), default=0)
    return {
        "days": days, "prev_label": f"{prev_start:%d %b} – {prev_end:%d %b}",
        "tiles": tiles, "trend": trend, "trend_max": trend_max, "best": best,
        "weekdays": weekdays if len(trend) >= 7 else [], "top": top, "mix": mix, "mix_title": mix_title,
        "pay": pay, "team": team, "stock": stock, "members": members, "insights": insights[:5],
        "active_days": len(active_days),
    }
