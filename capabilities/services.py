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


def clean_onboarding(post) -> dict:
    """Read the signup step-2 answers from a POST, keeping only known keys.

    activities      activity keys the merchant ticked (registry.ACTIVITIES)
    custom          their own words for anything not listed ("Something else")
    revenue_models  registry.REVENUE_MODELS keys
    keeps_stock     True / False / None (not sure)
    """
    from capabilities.registry import REVENUE_MODELS

    acts = [a for a in dict.fromkeys(post.getlist("activities")) if a in ACTIVITIES and a != "other"]
    custom = [c.strip()[:60] for c in (post.get("custom_offerings") or "").split(",") if c.strip()][:10]
    revs = [r for r in dict.fromkeys(post.getlist("revenue_models")) if r in REVENUE_MODELS]
    stock = {"yes": True, "no": False}.get((post.get("keeps_stock") or "").strip().lower())
    return {"activities": acts, "custom": custom, "revenue_models": revs, "keeps_stock": stock}


def retail_departments_for(activities) -> list[str]:
    """General Store department slugs implied by the activities a merchant chose."""
    slugs: list[str] = []
    for a in activities or ():
        act = ACTIVITIES.get(a)
        if act:
            slugs.extend(act.retail_departments)
    return list(dict.fromkeys(slugs))


def profile_from_onboarding(business, description: str, answers: dict, *, user=None) -> BusinessProfile | None:
    """Store what a new merchant told us at signup. Configuration only.

    - The activities they ticked are their activities. If they ticked none, the
      chosen business type's defaults apply plus anything their own words imply
      (same rule as profile_from_signup).
    - "No, I don't keep stock" switches stock tools off; nothing else is forced.
    - Departments: a business on the shared store gets exactly the departments
      of the activities it ticked; none ticked means none switched on.
    - Never creates products, stock, prices or barcodes. Never overwrites an
      existing profile.
    """
    if BusinessProfile.objects.filter(business=business).exists():
        return None
    answers = answers or {}
    description = (description or "").strip()[:300]
    picked = list(answers.get("activities") or [])
    if picked:
        activities = picked
    else:
        home = list(KIND_DEFAULT_ACTIVITIES.get(business.business_kind or "", ()))
        rec = recommend(description=" ".join([description] + list(answers.get("custom") or [])))
        suggested = [] if rec.unmatched_text else [a for a in rec.activities if a in ACTIVITIES and a != "other"]
        activities = list(dict.fromkeys(home + suggested))
    overrides = {}
    if answers.get("keeps_stock") is False:
        overrides["inventory"] = False
    profile = BusinessProfile.objects.create(
        business=business,
        description=description,
        activities=activities,
        custom_offerings=list(answers.get("custom") or []),
        revenue_models=list(answers.get("revenue_models") or []),
        capability_overrides=overrides,
        registry_version=VERSION,
        updated_by=user,
    )
    try:
        from tenants.services.engine import uses_shared_store

        if uses_shared_store(business):
            from inventory.mixed_retail_seed import seed_department_choices

            seed_department_choices(business, retail_departments_for(picked) if picked else None)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("onboarding: departments not set for business %s", business.pk)
    return profile
