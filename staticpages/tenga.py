"""Tenga financing links: the one place Emajinet decides where and how Tenga appears.

Emajinet handles discovery; Tenga owns financing terms, applications, approval
and repayments. Everything here is a plain link to Tenga's public site:
- fixed destinations only (no redirect endpoint, no user-supplied URLs);
- nothing about the visitor, search, merchant, listing, price or session is
  added to the URL;
- no orders, reservations, enquiries or commission are created by a click.

Availability lives in settings (TENGA_SOLAR_STATUS), so a future solar launch
changes every placement at once.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings

DEFAULT_BASE = "https://tenga.emajinet.africa"

PHONES = "phones"
SOLAR = "solar"
GENERAL = "general"

AVAILABLE = "available"
COMING_SOON = "coming_soon"

# Listing categories that already mean "phones" / "solar" on the Marketplace.
PHONE_VERTICALS = frozenset({"phones"})
SOLAR_VERTICALS = frozenset({"energy"})


@dataclass(frozen=True)
class Destination:
    key: str
    label: str
    url: str
    status: str  # AVAILABLE or COMING_SOON

    @property
    def coming_soon(self) -> bool:
        return self.status == COMING_SOON


def base_url() -> str:
    """Tenga's public site. Only an https URL is accepted; anything else falls back."""
    raw = (getattr(settings, "TENGA_BASE_URL", "") or DEFAULT_BASE).strip().rstrip("/")
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.netloc or parts.query or parts.fragment:
        return DEFAULT_BASE
    return raw


def solar_status() -> str:
    raw = (getattr(settings, "TENGA_SOLAR_STATUS", AVAILABLE) or "").strip().lower()
    return COMING_SOON if raw == COMING_SOON else AVAILABLE


def destinations() -> dict[str, Destination]:
    b = base_url()
    return {
        GENERAL: Destination(GENERAL, "Financing with Tenga", f"{b}/", AVAILABLE),
        PHONES: Destination(PHONES, "Explore phone plans", f"{b}/#phones", AVAILABLE),
        SOLAR: Destination(SOLAR, "Learn about solar PayGo", f"{b}/#solar", solar_status()),
    }


def marketplace_variant(*, vertical: str = "", has_filters: bool = False) -> str | None:
    """Which financing row the Marketplace results page shows, if any.

    - unfiltered home: the general row with both options;
    - the phones category: phone plans only; the energy category: solar only;
    - any other category, a search or other filters: nothing, because the
      results can't be known to be phones or solar systems.
    """
    v = (vertical or "").strip().lower()
    if v in PHONE_VERTICALS:
        return PHONES
    if v in SOLAR_VERTICALS:
        return SOLAR
    if not v and not has_filters:
        return GENERAL
    return None


def listing_kind(listing) -> str | None:
    """PHONES when a listing is reliably a handset, else None.

    Trusted data only: the listing must be in the phones category AND be linked
    to a stock unit of the same business whose identifier is a valid 15-digit
    IMEI (Luhn). Accessories, chargers, laptops and anything not tied to an
    IMEI unit never qualify. A title, keyword or the seller's business type is
    not enough on its own.

    Solar home systems have no structured classification on listings yet
    (the energy "category" is free text), so no item-level solar link is shown.
    """
    from inventory.imei import luhn_ok

    if (getattr(listing, "vertical", "") or "").lower() not in PHONE_VERTICALS:
        return None
    item = getattr(listing, "inventory_item", None)
    if item is None or getattr(item, "business_id", None) != getattr(listing, "business_id", None):
        return None
    imei = (getattr(item, "imei", "") or "").strip()
    return PHONES if luhn_ok(imei) else None
