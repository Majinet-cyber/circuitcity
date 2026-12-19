from django.conf import settings


def asset_library_enabled(business) -> bool:
    if getattr(settings, "EMAJINET_ASSET_LIBRARY", False):
        return True
    pilot = getattr(settings, "EMAJINET_PILOT_BUSINESS_IDS", frozenset())
    return bool(business is not None and getattr(business, "pk", None) in pilot)
