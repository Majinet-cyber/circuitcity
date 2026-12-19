from django.conf import settings


def catalog_enabled(business) -> bool:
    if getattr(settings, "EMAJINET_CATALOG", False):
        return True
    pilot = getattr(settings, "EMAJINET_PILOT_BUSINESS_IDS", frozenset())
    return bool(business is not None and getattr(business, "pk", None) in pilot)
