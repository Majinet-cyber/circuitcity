"""Farm dashboard game layer and money intelligence.

Everything here is computed from the farm's own records (ledger, batches, crop
seasons, events). Nothing is invented: when a figure cannot be worked out, the
item is left out or says what to record to unlock it.

* ``level_for(score)``: rank ladder with progress to the next rank.
* ``achievements(earned)``: the full trophy shelf, earned or locked with how to earn.
* ``weekly_quests(...)``: this week's record-keeping quests with XP.
* ``farm_brain(...)``: ranked money insights (best and weakest enterprise,
  break-even prices, feed share, harvest cash, profit trend).
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Iterable, List, Optional

from inventory.services.farm_manager import FARM_ACHIEVEMENTS_DEFS, FARM_RANKS

ZERO = Decimal("0")

ACHIEVEMENT_INFO = {
    "profitable_farm": ("trophy", "Make more than you spend in the period."),
    "clean_records": ("journal-check", "Record a sale and an expense within the last 30 days."),
    "sales_active": ("cash-coin", "Record a sale in the last 7 days."),
    "low_mortality": ("heart-pulse", "Keep every batch out of the high-deaths range."),
    "cost_controlled": ("shield-check", "Keep spending under 60% of income."),
    "marketplace_ready": ("shop", "Publish a batch or crop on the marketplace."),
    "books_balanced": ("calculator", "Keep income and expenses recorded every month."),
    "feed_master": ("basket", "Record feed costs for every animal batch."),
    "harvest_ready": ("calendar-check", "Have a field ready to harvest."),
}


def level_for(score: Optional[int]) -> dict:
    score = max(0, min(100, int(score or 0)))
    ladder = sorted(FARM_RANKS)  # ascending thresholds
    current, nxt = ladder[0], None
    for i, step in enumerate(ladder):
        if score >= step[0]:
            current = step
            nxt = ladder[i + 1] if i + 1 < len(ladder) else None
    if nxt:
        span = nxt[0] - current[0]
        progress = int(round((score - current[0]) * 100 / span)) if span else 100
        to_next = nxt[0] - score
    else:
        progress, to_next = 100, 0
    return {
        "name": current[1], "number": ladder.index(current) + 1, "of": len(ladder),
        "next": nxt[1] if nxt else None, "to_next": to_next, "progress": progress, "xp": score * 10,
    }


def achievements(earned_labels: Iterable[str]) -> List[dict]:
    earned = set(earned_labels or [])
    shelf = []
    for key, label in FARM_ACHIEVEMENTS_DEFS.items():
        icon, how = ACHIEVEMENT_INFO.get(key, ("award", ""))
        shelf.append({"key": key, "label": label, "icon": icon, "how": how, "earned": label in earned})
    shelf.sort(key=lambda a: not a["earned"])
    return shelf


def weekly_quests(*, today, ledger_qs, events_qs, has_batches: bool, has_crops: bool,
                  missing_price: int, missing_yield: int, listings: int, is_manager: bool,
                  urls: dict) -> dict:
    """Quests reset every Monday. Each one is a real check against this week's records."""
    week_start = today - timedelta(days=today.weekday())
    from inventory.models_farm import FarmEntryType

    week = ledger_qs.filter(date__gte=week_start)
    quests = [
        {"key": "sale", "label": "Record a sale", "xp": 50, "icon": "cash-coin",
         "done": week.filter(entry_type=FarmEntryType.SALE).exists(), "url": urls["sale"]},
        {"key": "spend", "label": "Log what you spent", "xp": 30, "icon": "receipt",
         "done": week.filter(entry_type=FarmEntryType.EXPENSE).exists(), "url": urls["expense"]},
    ]
    if has_batches:
        quests.append({"key": "event", "label": "Log an animal event", "xp": 30, "icon": "clipboard2-pulse",
                       "done": events_qs.filter(date__gte=week_start).exists(), "url": urls["event"]})
        quests.append({"key": "price", "label": "Set a sale price on every batch", "xp": 40, "icon": "tag",
                       "done": missing_price == 0, "url": urls["livestock"]})
    if has_crops:
        quests.append({"key": "yield", "label": "Add expected yield to every field", "xp": 40, "icon": "sprout",
                       "done": missing_yield == 0, "url": urls["crops"]})
    if is_manager:
        quests.append({"key": "market", "label": "Have a listing on the marketplace", "xp": 40, "icon": "shop",
                       "done": listings > 0, "url": urls["market"]})
    done = [q for q in quests if q["done"]]
    total_xp = sum(q["xp"] for q in quests)
    won_xp = sum(q["xp"] for q in done)
    return {
        "items": quests, "done": len(done), "total": len(quests), "xp": won_xp, "xp_total": total_xp,
        "progress": int(round(won_xp * 100 / total_xp)) if total_xp else 0,
        "resets": week_start + timedelta(days=7),
    }


def _get(obj, key):
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def _money(v) -> Decimal:
    try:
        return Decimal(str(v or 0))
    except Exception:  # noqa: BLE001
        return ZERO


def farm_brain(*, snapshot, crop_intelligences, livestock_intelligences, urls: dict) -> List[dict]:
    """Money insights, most valuable first. Each has art, a headline figure and the reason."""
    out: List[dict] = []
    crops = list(crop_intelligences or [])
    herds = list(livestock_intelligences or [])

    # 1. Which enterprise earns the most and which the least (recorded or expected profit).
    enterprises = []
    for c in crops:
        profit = c.actual_profit_mwk if c.actual_income_mwk else c.projected_profit_mwk
        if profit is not None:
            enterprises.append({"name": c.season_name, "art": c.crop_type, "profit": _money(profit),
                                "basis": "recorded" if c.actual_income_mwk else "expected",
                                "url": urls["crop"](c.season_id)})
    for b in herds:
        if b.revenue_mwk or b.has_asking_price:
            profit = b.net_profit_mwk if b.revenue_mwk else _money(b.estimated_value) - _money(b.total_cost_mwk)
            enterprises.append({"name": b.batch_name, "art": b.animal_type, "profit": _money(profit),
                                "basis": "recorded" if b.revenue_mwk else "at your asking price",
                                "url": urls["batch"](b.batch_id)})
    enterprises.sort(key=lambda e: e["profit"], reverse=True)
    if enterprises:
        best = enterprises[0]
        out.append({"tone": "good", "art": best["art"], "title": f"Best earner: {best['name']}",
                    "figure": best["profit"], "figure_label": f"profit, {best['basis']}",
                    "text": "Give this enterprise first call on land, feed and labour.", "url": best["url"]})
        if len(enterprises) > 1:
            worst = enterprises[-1]
            tone = "bad" if worst["profit"] < 0 else "info"
            text = ("Losing money. Check its costs and price before the next cycle." if worst["profit"] < 0
                    else "Earns the least of your enterprises. Review its costs and price.")
            out.append({"tone": tone, "art": worst["art"], "title": f"Weakest: {worst['name']}",
                        "figure": worst["profit"], "figure_label": f"profit, {worst['basis']}",
                        "text": text, "url": worst["url"]})

    # 2. Break-even price per head: the lowest price that covers what the batch has cost.
    for b in herds:
        be = b.break_even_price_mwk
        if be and b.count_current:
            asking = _money(b.estimated_value) / b.count_current if b.has_asking_price and b.estimated_value else None
            if asking:
                margin = asking - _money(be)
                text = (f"Your asking price of MK {asking:,.0f} leaves MK {margin:,.0f} a head."
                        if margin >= 0 else f"Your asking price of MK {asking:,.0f} is MK {-margin:,.0f} below cost.")
                tone = "good" if margin >= 0 else "bad"
            else:
                text, tone = "Set an asking price to see your margin per head.", "info"
            out.append({"tone": tone, "art": b.animal_type, "title": f"{b.batch_name}: break-even",
                        "figure": _money(be), "figure_label": "per head to cover costs", "text": text,
                        "url": urls["batch"](b.batch_id)})

    # 3. Crop break-even price per unit of harvest.
    for c in crops:
        if c.break_even_price:
            out.append({"tone": "info", "art": c.crop_type, "title": f"{c.season_name}: break-even",
                        "figure": _money(c.break_even_price), "figure_label": "per kg to cover costs",
                        "text": (f"Inputs so far MK {_money(c.input_cost_per_acre):,.0f} an acre. "
                                 "Do not sell the harvest below this price.") if c.input_cost_per_acre else
                                "Do not sell the harvest below this price.",
                        "url": urls["crop"](c.season_id)})

    # 4. Feed share of spending.
    feed = next((e for e in (snapshot.expense_breakdown or []) if str(_get(e, "category") or "").lower() == "feed"), None)
    if feed and _money(_get(feed, "percentage")) >= 50:
        out.append({"tone": "warn", "art": "feed", "title": "Feed is your biggest cost",
                    "figure": _money(_get(feed, "amount")), "figure_label": f"{_money(_get(feed, 'percentage')):.0f}% of spending",
                    "text": "Compare feed suppliers, buy in bulk with neighbours, or mix part of the ration on the farm.",
                    "url": urls["expenses"]})

    # 5. Harvest cash on the way in the next 60 days.
    soon = [c for c in crops if c.days_to_harvest is not None and 0 <= c.days_to_harvest <= 60 and c.projected_income_mwk]
    if soon:
        total = sum((_money(c.projected_income_mwk) for c in soon), ZERO)
        first = min(soon, key=lambda c: c.days_to_harvest)
        out.append({"tone": "good", "art": first.crop_type, "title": "Harvest cash coming",
                    "figure": total, "figure_label": "expected in the next 60 days",
                    "text": f"{first.season_name} is first, in {first.days_to_harvest} days. Line up buyers and transport now.",
                    "url": urls["crop"](first.season_id)})

    # 6. Profit trend against the previous period.
    pct = snapshot.profit_change_pct
    if pct is not None and abs(_money(pct)) >= 10:
        up = _money(pct) > 0
        out.append({"tone": "good" if up else "bad", "art": "sun" if up else "droplet",
                    "title": "Profit is " + ("up" if up else "down") + f" {abs(_money(pct)):.0f}%",
                    "figure": _money(snapshot.net_profit_mwk), "figure_label": "net profit this period",
                    "text": ("Keep the same mix of sales and spending." if up else
                             f"The biggest cost was {str(snapshot.top_cost_driver_name or 'unknown').lower()}. Start there."),
                    "url": urls["reports"]})

    order = {"bad": 0, "warn": 1, "good": 2, "info": 3}
    out.sort(key=lambda i: order.get(i["tone"], 9))
    return out[:6]
