"""
Game layer for the vertical dashboards (phones, liquor, farm, general store,
energy, pharmacy, clothing, cement and grocery).

One summary, computed from real sales, that the dashboards render as:
target ring, today vs yesterday, selling streak, level, milestones,
leaderboard and a 14-day strip. Nothing here is decorative: every number is
derived from recorded sales (phones: InventoryItem marked SOLD; liquor:
LiquorSale, not voided, not free; farm: sale entries in the farm ledger;
the others: their own sale records, excluding voided or reversed ones).

Scope: a manager sees the business; an agent sees their own sales (and the
shared leaderboard, where they can find themselves).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional

from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

ZERO = Decimal("0.00")

# Business levels by lifetime sales value (MWK). Names, not emojis.
LEVELS = [
    (Decimal("0"), "Starter"),
    (Decimal("500000"), "Bronze"),
    (Decimal("2000000"), "Silver"),
    (Decimal("10000000"), "Gold"),
    (Decimal("50000000"), "Platinum"),
    (Decimal("200000000"), "Diamond"),
]


@dataclass
class _Source:
    qs: object            # queryset of sold records
    when: str             # datetime field of the sale
    amount: str           # money field
    units: Optional[str]  # quantity field (None -> count rows)
    seller: str           # user FK of the seller
    is_date: bool = False  # `when` is a DateField (farm ledger), not a DateTimeField


def _source(business, vertical: str, agent=None) -> Optional[_Source]:
    if vertical == "phones":
        from inventory.models import InventoryItem

        qs = InventoryItem.objects.filter(business=business, status="SOLD", sold_at__isnull=False)
        src = _Source(qs, "sold_at", "selling_price", None, "sold_by")
    elif vertical == "liquor":
        from inventory.models_verticals import LiquorSale

        qs = LiquorSale.objects.filter(business=business, is_free=False)
        src = _Source(qs, "sold_at", "total_price", "quantity", "sold_by")
    elif vertical == "farm":
        from inventory.models_farm import FarmEntryType, FarmLedgerEntry

        qs = FarmLedgerEntry.objects.filter(business=business, entry_type=FarmEntryType.SALE)
        src = _Source(qs, "date", "amount_mwk", None, "created_by", is_date=True)
    elif vertical == "mixed_retail":
        from inventory.models_mixed_retail import RetailSale

        qs = RetailSale.objects.filter(business=business, is_rolled_back=False)
        src = _Source(qs, "sold_at", "total_amount", "quantity", "created_by")
    elif vertical == "energy":
        from inventory.models_energy import EnergyItemSale

        qs = EnergyItemSale.objects.filter(business=business, is_reversed=False)
        src = _Source(qs, "sold_at", "total_amount", "quantity", "sold_by")
    elif vertical == "pharmacy":
        from inventory.models_pharmacy import PharmacySale

        qs = PharmacySale.objects.filter(business=business, is_deleted=False, is_reversed=False,
                                         reversal_of__isnull=True)
        src = _Source(qs, "sold_at", "total_amount", "quantity", "sold_by")
    elif vertical == "clothing":
        from inventory.models_verticals import ClothingSale

        qs = ClothingSale.objects.filter(business=business, is_voided=False)
        src = _Source(qs, "sold_at", "total_price", "quantity", "sold_by")
    elif vertical == "cement":
        from inventory.models_verticals import CementSale

        qs = CementSale.objects.filter(business=business, is_void=False)
        src = _Source(qs, "sold_at", "total_price", "quantity", "sold_by")
    elif vertical == "grocery":
        from inventory.models_verticals import GrocerySale

        qs = GrocerySale.objects.filter(business=business, is_deleted=False)
        src = _Source(qs, "sold_at", "total_amount", "quantity", "sold_by")
    else:
        return None
    if agent is not None:
        src.qs = src.qs.filter(**{src.seller: agent})
    return src


def _dated(src: _Source):
    """The sale records with `_d`, the local calendar day of the sale."""
    if src.is_date:
        return src.qs.annotate(_d=F(src.when))
    return src.qs.annotate(_d=TruncDate(src.when, tzinfo=timezone.get_current_timezone()))


# What "units" means on each dashboard ("3 phones sold", "2 sales recorded").
UNIT_WORDS = {
    "phones": ("phone", "phones"), "liquor": ("unit", "units"), "farm": ("sale", "sales"),
    "mixed_retail": ("item", "items"), "energy": ("item", "items"), "pharmacy": ("unit", "units"),
    "clothing": ("item", "items"), "cement": ("bag", "bags"), "grocery": ("item", "items"),
}

SUPPORTED = ("phones", "liquor", "farm", "mixed_retail", "energy", "pharmacy", "clothing", "cement", "grocery")


def _totals(src: _Source, start: date, end: date) -> Dict:
    """Sales in [start, end] (local dates)."""
    rows = _dated(src).filter(_d__gte=start, _d__lte=end)
    agg = rows.aggregate(revenue=Sum(src.amount), units=Sum(src.units) if src.units else Count("id"))
    return {"revenue": agg["revenue"] or ZERO, "units": int(agg["units"] or 0)}


def _daily(src: _Source, start: date, end: date) -> Dict[date, Dict]:
    rows = (_dated(src).filter(_d__gte=start, _d__lte=end)
            .values("_d").annotate(revenue=Sum(src.amount),
                                   units=Sum(src.units) if src.units else Count("id")))
    return {r["_d"]: {"revenue": r["revenue"] or ZERO, "units": int(r["units"] or 0)} for r in rows}


def _pct(part, whole) -> int:
    if not whole:
        return 0
    return int(max(0, min(100, round(Decimal(part) / Decimal(whole) * 100))))


def _change(now, before) -> Optional[int]:
    if not before:
        return None
    return int(round((Decimal(now) - Decimal(before)) / Decimal(before) * 100))


def _level(lifetime: Decimal) -> Dict:
    current, nxt = LEVELS[0], None
    for i, (floor, name) in enumerate(LEVELS):
        if lifetime >= floor:
            current = (floor, name)
            nxt = LEVELS[i + 1] if i + 1 < len(LEVELS) else None
    floor, name = current
    if nxt is None:
        return {"name": name, "next": None, "progress": 100, "to_next": ZERO, "index": len(LEVELS)}
    span = nxt[0] - floor
    return {"name": name, "next": nxt[1], "progress": _pct(lifetime - floor, span),
            "to_next": (nxt[0] - lifetime).quantize(Decimal("1")), "index": LEVELS.index(current) + 1}


def _streak(daily_dates: set, today: date) -> int:
    """Consecutive days with sales, ending today (or yesterday if today has none yet)."""
    day = today if today in daily_dates else today - timedelta(days=1)
    n = 0
    while day in daily_dates:
        n += 1
        day -= timedelta(days=1)
    return n


def _target(business, vertical: str, today: date, last_month_revenue: Decimal) -> Dict:
    from inventory.models_verticals import MonthlySalesTarget

    # Business-wide target first; a location target (older liquor dashboard) is the fallback.
    t = (MonthlySalesTarget.objects.filter(business=business, year=today.year, month=today.month,
                                           vertical__in=[vertical, ""], target_revenue__gt=0)
         .order_by(F("location").asc(nulls_first=True), "-updated_at").first())
    if t and t.target_revenue:
        return {"amount": Decimal(t.target_revenue), "source": "set", "units": t.target_units or 0}
    if last_month_revenue > 0:
        # No target set: beat last month by 10%, rounded to a clean figure.
        auto = (last_month_revenue * Decimal("1.10") / 1000).quantize(Decimal("1")) * 1000
        return {"amount": auto, "source": "auto", "units": 0}
    return {"amount": ZERO, "source": "none", "units": 0}


def game_summary(*, business, vertical: str, agent=None, today: Optional[date] = None,
                 with_leaderboard: bool = True) -> Optional[Dict]:
    src = _source(business, vertical, agent)
    if src is None:
        return None
    today = today or timezone.localdate()
    yesterday = today - timedelta(days=1)
    month_start = today.replace(day=1)
    last_month_end = month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)

    daily = _daily(src, today - timedelta(days=59), today)
    day = lambda d: daily.get(d, {"revenue": ZERO, "units": 0})  # noqa: E731

    month = _totals(src, month_start, today)
    last_month = _totals(src, last_month_start, last_month_end)
    lifetime = src.qs.aggregate(t=Sum(src.amount))["t"] or ZERO

    target = _target(business, vertical, today, last_month["revenue"])
    days_in_month = ((month_start + timedelta(days=32)).replace(day=1) - month_start).days
    days_left = days_in_month - today.day + 1  # including today
    remaining = max(ZERO, target["amount"] - month["revenue"])
    per_day_needed = (remaining / days_left).quantize(Decimal("1")) if target["amount"] and days_left else ZERO

    strip = []
    for i in range(13, -1, -1):
        d = today - timedelta(days=i)
        strip.append({"date": d, "revenue": day(d)["revenue"], "units": day(d)["units"], "is_today": d == today})
    peak = max((s["revenue"] for s in strip), default=ZERO)
    for s in strip:
        s["height"] = max(6, _pct(s["revenue"], peak)) if peak else 6  # zero days still draw a stub

    month_days = {d: v for d, v in daily.items() if d >= month_start}
    best_day = max(month_days.items(), key=lambda kv: kv[1]["revenue"], default=(None, None))
    streak = _streak({d for d, v in daily.items() if v["units"] > 0 or v["revenue"] > 0}, today)

    t, y = day(today), day(yesterday)
    milestones = _milestones(t, month, target, streak, best_day, today)

    unit_word, unit_plural = UNIT_WORDS.get(vertical, ("item", "items"))
    return {
        "vertical": vertical,
        "unit_word": unit_word,
        "unit_plural": unit_plural,
        "scope": "agent" if agent is not None else "business",
        "today": {**t, "vs_yesterday": _change(t["revenue"], y["revenue"]), "yesterday": y["revenue"]},
        "month": {**month, "label": today.strftime("%B")},
        "target": {**target, "progress": _pct(month["revenue"], target["amount"]),
                   "remaining": remaining, "per_day_needed": per_day_needed, "days_left": days_left,
                   "hit": bool(target["amount"]) and month["revenue"] >= target["amount"]},
        "streak": streak,
        "level": _level(Decimal(lifetime)),
        "best_day": {"date": best_day[0], "revenue": best_day[1]["revenue"]} if best_day[0] else None,
        "strip": strip,
        "milestones": milestones,
        "leaderboard": (leaderboard(business=business, vertical=vertical, start=month_start, end=today)
                        if with_leaderboard else []),
    }


def _milestones(t, month, target, streak, best_day, today) -> List[Dict]:
    """Earned milestones first, then the next ones to aim for (never an empty list)."""
    best_rev = best_day[1]["revenue"] if best_day[0] else ZERO
    items = [
        {"key": "first_sale_today", "label": "First sale today", "earned": t["units"] > 0,
         "hint": "Make a sale to start the day"},
        {"key": "streak_3", "label": "3-day streak", "earned": streak >= 3,
         "hint": f"{max(0, 3 - streak)} more day{'s' if 3 - streak != 1 else ''} in a row"},
        {"key": "streak_7", "label": "7-day streak", "earned": streak >= 7,
         "hint": f"{max(0, 7 - streak)} more days in a row"},
        {"key": "best_day", "label": "Best day this month", "earned": bool(best_day[0]) and best_day[0] == today
         and t["revenue"] > 0, "hint": "Beat your best day this month"},
        {"key": "half_target", "label": "Halfway to target", "earned": bool(target["amount"]) and
         month["revenue"] * 2 >= target["amount"], "hint": "Reach 50% of this month's target"},
        {"key": "target_hit", "label": "Target hit", "earned": bool(target["amount"]) and
         month["revenue"] >= target["amount"], "hint": "Hit this month's target"},
    ]
    return sorted(items, key=lambda m: not m["earned"])


def leaderboard(*, business, vertical: str, start: date, end: date, limit: int = 5) -> List[Dict]:
    from django.contrib.auth import get_user_model
    from django.db.models.functions import Coalesce

    src = _source(business, vertical)
    if src is None:
        return []
    rows = _dated(src).filter(_d__gte=start, _d__lte=end)
    if vertical == "phones":
        # Older phone sales only recorded the assigned agent, not sold_by.
        rows = rows.annotate(_seller=Coalesce("sold_by", "assigned_agent"))
    else:
        rows = rows.annotate(_seller=F(src.seller))
    rows = (rows.exclude(_seller__isnull=True).values("_seller")
            .annotate(revenue=Sum(src.amount), units=Sum(src.units) if src.units else Count("id"))
            .order_by("-revenue")[:limit])
    rows = list(rows)
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=[r["_seller"] for r in rows])}
    board = []
    for rank, r in enumerate(rows, start=1):
        u = users.get(r["_seller"])
        name = (u.get_full_name().strip() if u else "") or ((u.username or "").split("@")[0] if u else "Team member")
        board.append({"rank": rank, "user_id": r["_seller"], "name": name,
                      "initials": "".join(p[0] for p in name.split()[:2]).upper() or "?",
                      "revenue": r["revenue"] or ZERO, "units": int(r["units"] or 0)})
    return board


def set_month_target(*, business, vertical: str, amount, user=None, today: Optional[date] = None):
    """Manager sets this month's business-wide sales target (MWK)."""
    from django.core.exceptions import ValidationError

    from inventory.models_verticals import MonthlySalesTarget

    try:
        amount = Decimal(str(amount).replace(",", "").strip())
    except Exception:
        raise ValidationError("Enter the target as an amount, e.g. 1,500,000.")
    if amount <= 0:
        raise ValidationError("The target must be more than zero.")
    today = today or timezone.localdate()
    obj, _ = MonthlySalesTarget.objects.update_or_create(
        business=business, location=None, vertical=vertical, year=today.year, month=today.month,
        defaults={"target_revenue": amount.quantize(Decimal("1")), "created_by": user})
    return obj
