"""
Rules-based business recommender for onboarding.

Given what a merchant tells us in their own words, suggest activities, a home
experience (legacy ``business_kind``) and capabilities. No AI call: aliases and
synonyms from the registry do the work, so onboarding never depends on a
third-party service. The merchant can accept, change or reject every part.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import registry as R

_WORD_RE = re.compile(r"[^a-z0-9]+")


def _normalize(text: str) -> str:
    return " " + _WORD_RE.sub(" ", (text or "").lower()).strip() + " "


def _alias_hits(text: str, alias: str) -> bool:
    a = _normalize(alias).strip()
    if not a:
        return False
    return f" {a} " in text or f" {a}s " in text or f" {a}es " in text


@dataclass
class Recommendation:
    activities: List[str]
    home_kind: str
    capabilities: List[str]
    reasons: Dict[str, str] = field(default_factory=dict)
    unmatched_text: bool = False  # True when we found nothing and fell back to "other"

    @property
    def primary_activity(self) -> str:
        return self.activities[0]


def score_activities(text: str) -> Dict[str, float]:
    """Score each activity by alias matches. Multi-word aliases weigh more."""
    norm = _normalize(text)
    scores: Dict[str, float] = {}
    for act in R.ACTIVITIES.values():
        s = 0.0
        for alias in act.aliases:
            if _alias_hits(norm, alias):
                s += 1.0 + 0.5 * (len(alias.split()) - 1)
        if s:
            scores[act.key] = s
    return scores


def recommend(
    description: str = "",
    offerings: Sequence[str] = (),
    revenue_models: Sequence[str] = (),
    answers: Optional[Mapping[str, bool]] = None,
) -> Recommendation:
    """
    description     free text: "I sell football jerseys and caps"
    offerings       activity keys the merchant picked, or free text for "Other"
    revenue_models  keys of registry.REVENUE_MODELS
    answers         {question_key: bool} from registry.OPERATING_QUESTIONS
    """
    answers = dict(answers or {})
    reasons: Dict[str, str] = {}

    picked: List[str] = []
    free_text: List[str] = [description or ""]
    for o in offerings or ():
        if o in R.ACTIVITIES:
            if o not in picked:
                picked.append(o)
                reasons[o] = "You chose it"
        else:
            free_text.append(str(o))

    scores = score_activities(" ".join(free_text))
    # Picked activities lead, then matches by score (stable on registry order).
    order = list(R.ACTIVITIES.keys())
    matched = sorted(
        (k for k in scores if k not in picked),
        key=lambda k: (-scores[k], order.index(k)),
    )
    for k in matched:
        reasons.setdefault(k, "Matches what you described")
    activities = picked + matched
    unmatched = False
    if not activities:
        activities = ["other"]
        reasons["other"] = "We'll set up a flexible business you can shape yourself"
        unmatched = bool("".join(free_text).strip())

    home_kind = _choose_home_kind(activities, scores, picked)

    caps = set(R.BASELINE_CAPABILITIES)
    for a in activities:
        caps |= R.ACTIVITIES[a].capabilities
    for rm in revenue_models or ():
        if rm in R.REVENUE_MODELS:
            caps |= R.REVENUE_MODELS[rm][1]
    for q, yes in answers.items():
        if q not in R.OPERATING_QUESTIONS:
            continue
        cap = R.OPERATING_QUESTIONS[q][1]
        if yes:
            caps.add(cap)
            if cap == "serials" and "phones_electronics" in activities:
                caps.add("imei")
        else:
            caps.discard(cap)
            if cap == "serials":
                caps.discard("imei")
    # A business that keeps no stock and sells no stocked products: no inventory.
    if answers.get("keeps_stock") is False:
        caps.discard("inventory")
    caps = apply_requirements(caps)

    ordered_caps = [k for k in R.CAPABILITIES if k in caps]
    return Recommendation(activities, home_kind, ordered_caps, reasons, unmatched)


def _choose_home_kind(activities: List[str], scores: Dict[str, float], picked: List[str]) -> str:
    primary = R.ACTIVITIES[activities[0]]
    others = [R.ACTIVITIES[a] for a in activities[1:]]
    # Specialized businesses keep their own home experience.
    if primary.kind == R.KIND_SPECIALIZED:
        return primary.home_kind
    product_homes = {a.home_kind for a in [primary] + others if a.kind == R.KIND_PRODUCTS}
    if len(product_homes) > 1 and not picked:
        top = scores.get(primary.key, 0)
        runner = max((scores.get(a.key, 0) for a in others if a.kind == R.KIND_PRODUCTS), default=0)
        if runner and runner >= top:
            return "mixed_retail"
    if len(product_homes) > 1 and len(picked) > 1:
        return "mixed_retail"
    return primary.home_kind


def apply_requirements(caps: Iterable[str]) -> set:
    """Drop capabilities whose prerequisites are off; core ones always stay."""
    caps = set(caps) | set(R.CORE_CAPABILITIES)
    changed = True
    while changed:
        changed = False
        for key in list(caps):
            cap = R.CAPABILITIES.get(key)
            if cap is None:
                caps.discard(key)
                changed = True
                continue
            if cap.core:
                continue
            if any(req not in caps for req in cap.requires):
                caps.discard(key)
                changed = True
    return caps
