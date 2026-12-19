"""Feature flags for Emajinet 2.0 capability features."""
from __future__ import annotations

from django.conf import settings


def make_it_yours_enabled(business) -> bool:
    """True when the Make It Yours settings page is available to this business."""
    if getattr(settings, "EMAJINET_MAKE_IT_YOURS", False):
        return True
    pilot = getattr(settings, "EMAJINET_PILOT_BUSINESS_IDS", frozenset())
    return bool(business is not None and getattr(business, "pk", None) in pilot)
