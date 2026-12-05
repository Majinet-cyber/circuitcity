"""Compact sales game strip for sell screens: ``{% load sale_game %}{% sale_game_strip %}``.

Uses the same engine as the dashboard game panel (inventory.services.dashboard_game),
so the numbers match the dashboard: today's takings, the selling streak, progress to
the month target and one nudge. Vertical-aware through the active business; renders
nothing for a vertical the engine does not cover, and never breaks the page.
"""
from __future__ import annotations

import logging

from django import template

register = template.Library()
log = logging.getLogger(__name__)


def _nudge(game) -> str:
    today = game["today"]
    best = game.get("best_day") or {}
    target = game["target"]
    if target["hit"]:
        return "Target hit for the month. Every sale now is extra."
    if best and best.get("revenue") and today["revenue"] >= best["revenue"] and today["revenue"] > 0:
        return "Best day of the month so far."
    if target["amount"] and target["per_day_needed"]:
        return f"MK {target['per_day_needed']:,.0f} a day reaches this month's target."
    if game["streak"] >= 2:
        return f"{game['streak']} days in a row with sales. Keep it going today."
    if today["units"] == 0:
        return "Make the first sale of the day."
    return "Good start. One more sale beats yesterday." if (today.get("vs_yesterday") or 0) < 0 else "Nice pace today."


@register.inclusion_tag("partials/sale_game_strip.html", takes_context=True)
def sale_game_strip(context, accent="#15803d"):
    request = context.get("request")
    game = None
    try:
        from inventory.services.dashboard_game import SUPPORTED, game_summary
        from tenants.models import Membership
        from tenants.utils import get_active_business

        business = getattr(request, "business", None) or get_active_business(request)
        vertical = (getattr(business, "business_kind", "") or "").lower()
        if business is not None and vertical in SUPPORTED:
            user = request.user
            manager = user.is_superuser or user.is_staff or Membership.objects.filter(
                user=user, business=business, status="ACTIVE", role__in=("MANAGER", "BAR_MANAGER")).exists()
            game = game_summary(business=business, vertical=vertical, agent=None if manager else user,
                                with_leaderboard=False)
            if game:
                game["nudge"] = _nudge(game)
    except Exception:  # the strip is a bonus; the sell screen must always work
        log.exception("sale game strip failed")
        game = None
    return {"game": game, "accent": accent}
