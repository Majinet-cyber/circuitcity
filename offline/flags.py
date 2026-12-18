"""EMAJINET_OFFLINE (global) or EMAJINET_OFFLINE_BUSINESS_IDS (pilot) turn offline mode on.

Off by default. Turning it off is the rollback: pages stop registering the offline
service worker and the existing cleanup script unregisters it; queued records already
on devices are kept and still sync when the flag is back on.
"""
from django.conf import settings

OFFLINE_KINDS = {"mixed_retail", "hardware"}  # verticals with registered offline operations


def offline_enabled(business) -> bool:
    if business is None or getattr(business, "pk", None) is None:
        return False
    if getattr(settings, "EMAJINET_OFFLINE", False):
        return True
    return business.pk in getattr(settings, "EMAJINET_OFFLINE_BUSINESS_IDS", frozenset())


def offline_session_hours() -> int:
    return int(getattr(settings, "EMAJINET_OFFLINE_SESSION_HOURS", 72) or 72)
