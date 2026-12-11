"""Writes to BusinessProfile that happen outside the Make it yours page."""
from __future__ import annotations

from capabilities.models import BusinessProfile
from capabilities.registry import ACTIVITIES, KIND_DEFAULT_ACTIVITIES, VERSION
from capabilities.taxonomy import recommend


def profile_from_signup(business, description: str, *, user=None) -> BusinessProfile | None:
    """Store a new business's own words and the activities they imply.

    The business type the merchant chose stays the home experience: its
    activities come first, suggested ones follow. Capability overrides stay
    empty, so defaults (and later better defaults) apply. Does nothing if a
    profile already exists, so it never overwrites a merchant's choices.
    """
    description = (description or "").strip()[:300]
    if not description:
        return None
    if BusinessProfile.objects.filter(business=business).exists():
        return None

    home = list(KIND_DEFAULT_ACTIVITIES.get(business.business_kind or "", ()))
    rec = recommend(description=description)
    suggested = [] if rec.unmatched_text else [a for a in rec.activities if a in ACTIVITIES and a != "other"]
    activities = list(dict.fromkeys(home + suggested))
    if not activities:
        return None
    return BusinessProfile.objects.create(
        business=business,
        description=description,
        activities=activities,
        registry_version=VERSION,
        updated_by=user,
    )
