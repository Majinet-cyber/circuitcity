"""Which operating engine a business uses: the one place that decides it.

Business identity (``business_kind``) describes the business. It does not by
itself pick the screens. This module maps a business to the *engine* whose
navigation, dashboard, product, stock-in and sell screens it should use.

Rules (2026-12-11, unification mandate milestone 1):

- ``hardware`` businesses with no stock in the legacy serialised-item stack
  (``inventory.InventoryItem``: IMEI scan-in / scan-sold) use the shared
  General Store engine (``mixed_retail``): catalog-aware products, units such
  as bag / metre / carton, mixed baskets, no IMEI. Their Hardware & Tools and
  Building Materials departments are switched on, because the merchant chose
  Hardware at signup.
- ``hardware`` businesses that already hold legacy items keep the legacy
  screens. Nothing is moved automatically; their stock and sales stay where
  they are (preservation rule).
- Every other kind keeps its own engine. Unknown or blank kinds are never
  treated as Phones.

Callers: sidebar context processor, mobile bottom bar, dashboard routing and
the legacy hardware pages (which redirect when the business is on the shared
engine). Do not add another business-kind -> screen map elsewhere; extend this.
"""
from __future__ import annotations

SHARED_STORE = "mixed_retail"
# Kinds that move to the shared store engine when they have no legacy stock.
SHARED_WHEN_NO_LEGACY = frozenset({"hardware"})
# Departments a business of this kind starts with on the shared engine.
# The merchant chose this identity at signup; nothing else is switched on.
KIND_START_DEPARTMENTS = {
    "hardware": ("hardware-tools", "building-materials"),
    "mixed_retail": (),
}
_CACHE_ATTR = "_em_engine_kind"


def _legacy_models():
    # inventory.Product is a global catalogue (no business field), so it is not
    # merchant data and is not checked here.
    from inventory.models import InventoryItem
    from inventory.models_verticals import CementSale

    models = [InventoryItem, CementSale]
    try:
        from inventory.models import MerchProduct
    except ImportError:
        from inventory.models_verticals import MerchProduct
    models.append(MerchProduct)
    return models


def has_legacy_items(business) -> bool:
    """True when the business has stock, products or sales in the legacy hardware
    screens (serialised items, bulk-goods products, bulk-goods sales)."""
    try:
        for model in _legacy_models():
            manager = getattr(model, "_base_manager", model.objects)
            if manager.filter(business_id=business.pk).exists():
                return True
        return False
    except Exception:
        import logging

        logging.getLogger(__name__).exception("engine: legacy check failed for business %s", business.pk)
        return True  # unsure: keep the business on what it already uses


def engine_kind(business) -> str:
    """The kind whose screens this business uses ('' when it has none yet)."""
    if business is None:
        return ""
    cached = getattr(business, _CACHE_ATTR, None)
    if cached is not None:
        return cached
    kind = (getattr(business, "business_kind", "") or "").strip().lower()
    result = kind
    if kind in SHARED_WHEN_NO_LEGACY and not has_legacy_items(business):
        result = SHARED_STORE
    try:
        setattr(business, _CACHE_ATTR, result)
    except Exception:
        pass
    return result


def uses_shared_store(business) -> bool:
    return engine_kind(business) == SHARED_STORE


def start_departments(business) -> tuple:
    kind = (getattr(business, "business_kind", "") or "").strip().lower()
    return KIND_START_DEPARTMENTS.get(kind, ())


def analytics_kind(business) -> str:
    """Kind to use for analytics and reports. Follows the engine; a business with
    no kind gets the generic handlers, never Phones."""
    return engine_kind(business) or "generic"
