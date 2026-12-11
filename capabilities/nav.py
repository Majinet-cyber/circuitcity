"""Hide navigation entries for tools a merchant switched off (Make it yours).

Conservative by design: an entry is hidden only when
  * Make it yours is enabled for the business (flag or pilot), and
  * the merchant *explicitly* switched the entry's capability off
    (``BusinessProfile.capability_overrides[cap] is False``).

A business that never used Make it yours keeps exactly today's menu, and core
entries (home, sell, stock, settings...) are never mapped here, so they can't
be hidden. Hiding a link never blocks the page itself: records stay reachable.
"""
from __future__ import annotations

from typing import Any, Iterable

# nav item "key" -> capability that must not be switched off.
# Credits and layby are deliberately absent: they hold money customers still
# owe or have deposited, so their screens stay visible whatever the switches say.
NAV_KEY_CAPABILITY: dict[str, str] = {
    "marketplace": "marketplace",
    "quotes": "quotations",
    "create_quote": "quotations",
    "invoices": "invoicing",
    "locations": "branches",
    "agents": "employees",
    "time_logs": "attendance",
    "commissions": "commissions",
    "admin_wallet": "commissions",
    "payroll": "payroll",
    "analytics": "advanced_analytics",
    "sales_analytics": "advanced_analytics",
    "forecasting": "advanced_analytics",
    "intelligence": "advanced_analytics",
    "projects": "projects",
    "accessories": "variants",
}


def switched_off_capabilities(business) -> set[str]:
    """Capabilities the merchant explicitly turned off, if the feature is on."""
    if business is None:
        return set()
    from capabilities.flags import make_it_yours_enabled

    if not make_it_yours_enabled(business):
        return set()
    from capabilities.models import BusinessProfile

    overrides = (
        BusinessProfile.objects.filter(business=business).values_list("capability_overrides", flat=True).first()
    ) or {}
    return {cap for cap, on in overrides.items() if on is False}


def filter_nav_items(items: Iterable[dict[str, Any]], off: set[str]) -> list[dict[str, Any]]:
    items = list(items or [])
    if not off:
        return items
    return [i for i in items if NAV_KEY_CAPABILITY.get(str(i.get("key") or "")) not in off]
