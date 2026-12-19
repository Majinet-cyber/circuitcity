"""Starter accessories for a phones shop.

A new phones business sees the accessories it is most likely to stock (Oraimo,
Faster and common generic items) ready to pick on Stock In, instead of typing each
name. Items start with no stock and MK 0 default prices: the stock-in form asks for
the cost and selling price, and selling refuses a zero price, so nothing can be
sold for free by accident.

Seeding happens once, only while the shop has no accessories at all; a catalogue
the owner has started (or trimmed) is never refilled.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from django.db import IntegrityError, transaction

log = logging.getLogger(__name__)

# (name, category, brand)
STARTER_ACCESSORIES = [
    # Oraimo
    ("Oraimo Powerbank 10000mAh", "powerbank", "Oraimo"),
    ("Oraimo Powerbank 20000mAh", "powerbank", "Oraimo"),
    ("Oraimo Fast Charger (USB-A)", "charger", "Oraimo"),
    ("Oraimo Fast Charger (USB-C PD)", "charger", "Oraimo"),
    ("Oraimo Car Charger", "charger", "Oraimo"),
    ("Oraimo Type-C Cable 1m", "cable", "Oraimo"),
    ("Oraimo Micro USB Cable 1m", "cable", "Oraimo"),
    ("Oraimo Lightning Cable 1m", "cable", "Oraimo"),
    ("Oraimo FreePods Wireless Earbuds", "headset", "Oraimo"),
    ("Oraimo Wired Earphones", "headset", "Oraimo"),
    ("Oraimo Neckband Earphones", "headset", "Oraimo"),
    ("Oraimo Bluetooth Speaker", "speaker", "Oraimo"),
    # Faster
    ("Faster Powerbank 10000mAh", "powerbank", "Faster"),
    ("Faster Powerbank 20000mAh", "powerbank", "Faster"),
    ("Faster Fast Charger", "charger", "Faster"),
    ("Faster Type-C Cable", "cable", "Faster"),
    ("Faster Micro USB Cable", "cable", "Faster"),
    ("Faster Lightning Cable", "cable", "Faster"),
    ("Faster Wired Earphones", "headset", "Faster"),
    ("Faster Wireless Earbuds", "headset", "Faster"),
    # Common types
    ("Phone Battery (replacement)", "battery", ""),
    ("Phone Case / Cover", "other", ""),
    ("Tempered Glass Screen Protector", "other", ""),
    ("Memory Card 32GB", "other", ""),
    ("Memory Card 64GB", "other", ""),
    ("USB Flash Drive 32GB", "other", ""),
    ("OTG Adapter (Type-C)", "other", ""),
    ("Phone Holder / Stand", "other", ""),
]


def should_seed(business) -> bool:
    from inventory.models_accessories import AccessoryProduct

    if business is None or (getattr(business, "business_kind", "") or "").lower() != "phones":
        return False
    return not AccessoryProduct.objects.filter(business=business).exists()


def ensure_accessory_catalog(business) -> int:
    """Create the starter accessories once. Returns how many were created."""
    if not should_seed(business):
        return 0
    from inventory.models_accessories import AccessoryProduct

    created = 0
    for name, category, brand in STARTER_ACCESSORIES:
        try:
            with transaction.atomic():
                _, made = AccessoryProduct.objects.get_or_create(
                    business=business, name=name,
                    defaults={"category": category, "brand": brand,
                              "default_order_price": Decimal("0"), "default_selling_price": Decimal("0")},
                )
                created += int(made)
        except IntegrityError:  # another request seeded the same name at the same moment
            continue
    log.info("Seeded %s starter accessories for business %s", created, business.pk)
    return created
