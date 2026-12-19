"""
Resolve the effective activities and capabilities of a business.

    from capabilities.resolver import resolve_capabilities
    caps = resolve_capabilities(business)
    if caps.has("imei"): ...

Rules, in order:
1. Activities: the merchant's profile if they set one, else derived from the
   legacy business_kind, section flags and General Store departments.
2. Capabilities: baseline + every activity's capabilities + what the legacy
   vertical already offers (KIND_EXTRA_CAPABILITIES).
3. Merchant overrides switch optional capabilities on or off. Core ones stay on.
4. Capabilities whose prerequisites are off are dropped.

Read-only and side-effect free. The result is cached on the business instance
for the life of the request.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import FrozenSet, List, Optional, Tuple

from . import registry as R
from .taxonomy import apply_requirements

log = logging.getLogger(__name__)

_CACHE_ATTR = "_emj_capabilities"


@dataclass(frozen=True)
class ResolvedCapabilities:
    home_kind: str
    activities: Tuple[str, ...]
    enabled: FrozenSet[str]
    source: str  # "profile" or "derived"
    overrides: Tuple[Tuple[str, bool], ...] = ()

    def has(self, key: str) -> bool:
        return key in self.enabled

    def has_activity(self, key: str) -> bool:
        return key in self.activities

    def __contains__(self, key: str) -> bool:  # {% if "imei" in caps %}
        return key in self.enabled

    @property
    def activity_labels(self) -> List[str]:
        return [R.ACTIVITIES[a].label for a in self.activities if a in R.ACTIVITIES]


def _kind(business) -> str:
    return (getattr(business, "business_kind", None) or "").strip().lower()


def derived_activities(business) -> List[str]:
    """Activities implied by what an existing business already is."""
    kind = _kind(business)
    acts: List[str] = list(R.KIND_DEFAULT_ACTIVITIES.get(kind, ()))
    for flag, act in R.SECTION_FLAG_ACTIVITIES.items():
        if getattr(business, flag, False) and act not in acts:
            acts.append(act)
    if kind == "mixed_retail" and getattr(business, "pk", None):
        for act in _general_store_activities(business):
            if act not in acts:
                acts.append(act)
    return acts or ["other"]


def _general_store_activities(business) -> List[str]:
    """Map a General Store's enabled departments to activities."""
    try:
        from inventory.models_mixed_retail import RetailBusinessDepartment

        slugs = set(
            RetailBusinessDepartment.objects.filter(business=business, is_enabled=True)
            .values_list("department__slug", flat=True)
        )
    except Exception:  # table missing on a half-migrated DB: stay quiet
        log.debug("General Store departments unavailable", exc_info=True)
        return []
    # Each department maps to the first activity (registry order) that lists it
    # as its main department, so "auto-accessories" gives motor_oils only, not
    # every automotive activity.
    out, claimed = [], set()
    for act in R.ACTIVITIES.values():
        main = act.retail_departments[0] if act.retail_departments else None
        if main and main in slugs and main not in claimed:
            claimed.add(main)
            if act.key != "general_retail":
                out.append(act.key)
    return out


def _profile(business):
    if not getattr(business, "pk", None):
        return None
    try:
        return business.emj_profile
    except Exception:
        return None


def compute_capabilities(
    kind: str,
    activities: List[str],
    overrides: Optional[dict] = None,
) -> FrozenSet[str]:
    caps = set(R.BASELINE_CAPABILITIES)
    for a in activities:
        act = R.ACTIVITIES.get(a)
        if act:
            caps |= act.capabilities
    caps |= R.KIND_EXTRA_CAPABILITIES.get(kind, frozenset())
    for key, on in (overrides or {}).items():
        cap = R.CAPABILITIES.get(key)
        if cap is None or cap.core:
            continue
        if on:
            caps.add(key)
        else:
            caps.discard(key)
    return frozenset(apply_requirements(caps))


def resolve_capabilities(business, *, use_cache: bool = True) -> ResolvedCapabilities:
    if business is None:
        return ResolvedCapabilities("", ("other",), frozenset(R.CORE_CAPABILITIES), "derived")
    if use_cache:
        cached = getattr(business, _CACHE_ATTR, None)
        if cached is not None:
            return cached

    kind = _kind(business)
    profile = _profile(business)
    overrides = {}
    if profile is not None and profile.activities:
        activities = [a for a in profile.activities if a in R.ACTIVITIES] or derived_activities(business)
        source = "profile"
    else:
        activities = derived_activities(business)
        source = "derived"
    if profile is not None and isinstance(profile.capability_overrides, dict):
        overrides = {k: bool(v) for k, v in profile.capability_overrides.items() if k in R.CAPABILITIES}
        if overrides and source == "derived":
            source = "profile"

    result = ResolvedCapabilities(
        home_kind=kind,
        activities=tuple(activities),
        enabled=compute_capabilities(kind, activities, overrides),
        source=source,
        overrides=tuple(sorted(overrides.items())),
    )
    try:
        setattr(business, _CACHE_ATTR, result)
    except Exception:
        pass
    return result


def clear_cache(business) -> None:
    if business is not None and hasattr(business, _CACHE_ATTR):
        try:
            delattr(business, _CACHE_ATTR)
        except Exception:
            pass
