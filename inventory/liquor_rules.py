"""
Liquor business rules: the single source of truth for which units a liquor
product can be received in and sold in.

Every backend write path (stock-in, sale, reversal, adjustment) validates
against these rules, and every form/POS screen renders its unit choices from
them, so an invalid unit cannot be chosen in the UI or forced through the API.

Category      Stock-in            Selling
-----------   -----------------   -------------------------------------------
beer          crate               bottle
cider         six_pack, bottle    bottle, six_pack
spirits       bottle              shot, bottle
whisky        bottle              shot, bottle
wine/bottle   bottle              glass, bottle
wine/cask     cask                glass, cask
other         bottle              bottle

Stock models
------------
COUNTED (beer, cider, other): stock is a whole number of bottles.
POURED  (spirits, whisky, wine): stock is a number of SEALED containers
         (bottles or casks) plus the millilitres remaining in OPENED
         containers. Servings (shots/glasses) are poured from the opened
         liquid; a full-container sale can only take a sealed container.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from django.core.exceptions import ValidationError

# ---------------------------------------------------------------- units
BOTTLE = "bottle"
SHOT = "shot"
GLASS = "glass"
SIX_PACK = "six_pack"
CASK = "cask"
CRATE = "crate"

UNIT_LABELS = {
    BOTTLE: ("Bottle", "Bottles"),
    SHOT: ("Shot", "Shots"),
    GLASS: ("Glass", "Glasses"),
    SIX_PACK: ("Six-pack", "Six-packs"),
    CASK: ("Cask", "Casks"),
    CRATE: ("Crate", "Crates"),
}

SIX_PACK_SIZE = 6  # one six-pack is always six bottles

# ----------------------------------------------------------- categories
BEER = "beer"
CIDER = "cider"
SPIRITS = "spirits"
WHISKY = "whisky"
WINE = "wine"
OTHER = "other"

CATEGORY_ALIASES = {"whiskey": WHISKY, "spirit": SPIRITS, "wines": WINE, "beers": BEER, "ciders": CIDER}
CATEGORIES = (BEER, CIDER, SPIRITS, WHISKY, WINE, OTHER)

# Non-alcoholic drinks and bar snacks. For unit rules they are counted "other"
# products (sold by the bottle/can/item, received singly or by the case); the
# group is kept in MerchProduct.category_group for display and filtering.
DRINK_GROUPS = {
    "water": "Water", "soft_drinks": "Soft drinks", "energy": "Energy drinks",
    "mixers": "Mixers", "juice": "Juice", "snacks": "Snacks",
}


def display_category(product) -> str:
    """Category shown to cashiers: a drink group for 'other' products, else the rule category."""
    cat = normalize_category(getattr(product, "category", ""))
    group = (getattr(product, "category_group", "") or "").strip().lower()
    if cat == OTHER and group in DRINK_GROUPS:
        return group
    return cat
POURED_CATEGORIES = (SPIRITS, WHISKY, WINE)

PACKAGING_BOTTLE = "bottle"
PACKAGING_CASK = "cask"

# Editable starting values offered by the product form. They are only
# defaults: every value is stored per product and can be changed.
FORM_DEFAULTS = {
    BEER: {"bottles_per_crate": 20, "bottle_volume_ml": 375},
    CIDER: {"bottle_volume_ml": 330},
    SPIRITS: {"container_volume_ml": 750, "serving_size_ml": 30},
    WHISKY: {"container_volume_ml": 750, "serving_size_ml": 30},
    WINE: {
        PACKAGING_BOTTLE: {"container_volume_ml": 750, "serving_size_ml": 150},
        PACKAGING_CASK: {"container_volume_ml": 5000, "serving_size_ml": 200},
    },
}


def normalize_category(category: Optional[str]) -> str:
    c = (category or "").strip().lower()
    c = CATEGORY_ALIASES.get(c, c)
    return c if c in CATEGORIES else OTHER


def is_poured(product) -> bool:
    return normalize_category(product.category) in POURED_CATEGORIES


def wine_packaging(product) -> str:
    return PACKAGING_CASK if (getattr(product, "liquor_packaging", "") or "").lower() == PACKAGING_CASK else PACKAGING_BOTTLE


def container_unit(product) -> str:
    """The full-container unit: 'cask' for cask wine, otherwise 'bottle'."""
    if normalize_category(product.category) == WINE and wine_packaging(product) == PACKAGING_CASK:
        return CASK
    return BOTTLE


def serving_unit(product) -> Optional[str]:
    cat = normalize_category(product.category)
    if cat in (SPIRITS, WHISKY):
        return SHOT
    if cat == WINE:
        return GLASS
    return None


def sale_units(product) -> Tuple[str, ...]:
    cat = normalize_category(product.category)
    if cat == BEER:
        return (BOTTLE,)
    if cat == CIDER:
        return (BOTTLE, SIX_PACK)
    if cat in (SPIRITS, WHISKY):
        return (SHOT, BOTTLE)
    if cat == WINE:
        return (GLASS, container_unit(product))
    return (BOTTLE,)


def stock_in_units(product) -> Tuple[str, ...]:
    cat = normalize_category(product.category)
    if cat == BEER:
        return (CRATE, BOTTLE)
    if cat == OTHER and int(getattr(product, "bottles_per_crate", 0) or 0) > 0:
        return (CRATE, BOTTLE)  # case of N units, or single units
    if cat == CIDER:
        return (SIX_PACK, BOTTLE)
    if cat == WINE:
        return (container_unit(product),)
    return (BOTTLE,)


def unit_label(unit: str, quantity: int = 1) -> str:
    singular, plural = UNIT_LABELS.get(unit, (unit, unit + "s"))
    return singular if quantity == 1 else plural


UNIT_ALIASES = {"sixpack": SIX_PACK, "6_pack": SIX_PACK, "6pack": SIX_PACK, "pack": SIX_PACK,
                "bottles": BOTTLE, "can": BOTTLE, "shots": SHOT, "glasses": GLASS, "crates": CRATE, "casks": CASK}


def normalize_unit(unit: str) -> str:
    u = (unit or "").strip().lower().replace("-", "_").replace(" ", "_")
    return UNIT_ALIASES.get(u, u)


def validate_sale_unit(product, unit: str) -> str:
    unit = normalize_unit(unit)
    allowed = sale_units(product)
    if unit not in allowed:
        cat = normalize_category(product.category)
        nice = ", ".join(unit_label(u) for u in allowed)
        raise ValidationError(f"{product.name}: {cat} does not support selling by '{unit}'. Allowed: {nice}.")
    return unit


def validate_stock_in_unit(product, unit: str) -> str:
    unit = normalize_unit(unit)
    allowed = stock_in_units(product)
    if unit not in allowed:
        cat = normalize_category(product.category)
        nice = ", ".join(unit_label(u) for u in allowed)
        raise ValidationError(f"{product.name}: {cat} is received in {nice}, not '{unit}'.")
    return unit


# ------------------------------------------------------- configuration
@dataclass(frozen=True)
class PouredConfig:
    container_ml: int
    serving_ml: int

    @property
    def servings_per_container(self) -> int:
        return self.container_ml // self.serving_ml


def poured_config(product) -> PouredConfig:
    vol = int(getattr(product, "container_volume_ml", 0) or 0)
    srv = int(getattr(product, "serving_size_ml", 0) or 0)
    if vol <= 0 or srv <= 0:
        raise ValidationError(
            f"{product.name}: container volume and serving size must be configured before it can be stocked or sold."
        )
    if srv > vol:
        raise ValidationError(f"{product.name}: serving size ({srv} ml) cannot exceed container volume ({vol} ml).")
    return PouredConfig(vol, srv)


def bottles_per_stock_unit(product, unit: str) -> int:
    """Bottles represented by one received/sold unit for COUNTED products."""
    if unit == CRATE:
        size = int(product.bottles_per_crate or 0)
        if size <= 0:
            raise ValidationError(f"{product.name}: bottles per crate is not configured.")
        return size
    if unit == SIX_PACK:
        return SIX_PACK_SIZE
    return 1


def validate_product_config(product) -> None:
    """Raise ValidationError if a liquor product is missing required settings."""
    cat = normalize_category(product.category)
    errors: Dict[str, str] = {}
    # Beer crate size is only needed to RECEIVE stock (bottles_per_stock_unit
    # raises if it is missing); the product form requires it for new products.
    if cat in POURED_CATEGORIES:
        if not (getattr(product, "container_volume_ml", 0) or 0) > 0:
            errors["container_volume_ml"] = "Enter the bottle or cask volume in ml."
        if not (getattr(product, "serving_size_ml", 0) or 0) > 0:
            errors["serving_size_ml"] = "Enter the shot or glass size in ml."
        elif (product.serving_size_ml or 0) > (product.container_volume_ml or 0):
            errors["serving_size_ml"] = "Serving size cannot be larger than the container."
    if cat == WINE and (getattr(product, "liquor_packaging", "") or "") not in (PACKAGING_BOTTLE, PACKAGING_CASK):
        errors["liquor_packaging"] = "Choose bottled or cask wine."
    if errors:
        raise ValidationError(errors)


def apply_derived_fields(product) -> None:
    """
    Keep the legacy compatibility fields (used by existing dashboards,
    shift reports and alerts) consistent with the authoritative settings.
    """
    cat = normalize_category(product.category)
    product.category = cat
    if cat == BEER:
        product.pack_label = "Crate"
        product.supports_crates = True
        product.has_shots = False
        product.has_glasses = False
    elif cat == CIDER:
        product.pack_label = "6-Pack"
        product.bottles_per_crate = SIX_PACK_SIZE
        product.supports_crates = True
        product.has_shots = False
        product.has_glasses = False
    elif cat in (SPIRITS, WHISKY):
        product.pack_label = None
        product.supports_crates = False
        product.has_glasses = False
        product.has_shots = True
        if product.container_volume_ml and product.serving_size_ml:
            product.shots_per_bottle = product.container_volume_ml // product.serving_size_ml
    elif cat == WINE:
        product.pack_label = None
        product.supports_crates = False
        product.has_shots = False
        product.has_glasses = True
        if not product.liquor_packaging:
            product.liquor_packaging = PACKAGING_BOTTLE
        if product.container_volume_ml and product.serving_size_ml:
            product.glasses_per_bottle = product.container_volume_ml // product.serving_size_ml
    else:
        product.has_shots = False
        product.has_glasses = False


def default_sale_price(product, unit: str):
    """Configured selling price for one unit, or None if not set."""
    if unit == SHOT:
        return product.price_per_shot
    if unit == GLASS:
        return product.price_per_glass
    if unit == SIX_PACK:
        return getattr(product, "price_per_pack", None)
    return product.price_per_bottle  # bottle or cask (full container)
