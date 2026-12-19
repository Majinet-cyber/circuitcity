"""Real drink photos (plain background only) are matched only to the same product."""
import os

import pytest
from django.conf import settings

from inventory.liquor_images import image_slug, product_image

pytestmark = pytest.mark.critical


@pytest.mark.parametrize("name,slug", [
    ("Carlsberg Green", "carlsberg"), ("Coca-Cola 500ml", "coca-cola"), ("Jack Daniel's", "jack-daniels"),
    ("Smirnoff Vodka", "smirnoff"), ("Savanna Dry", "savanna-dry"),
    # no clean photo: drawn bottle
    ("Chibuku Shake Shake", ""), ("Malawi Gin", ""), ("Coke can 330ml", ""), ("Potato Crisps", ""),
    # look-alikes never borrow another brand's photo
    ("Kuche Kuche", ""), ("Special (Carlsberg Special)", ""), ("Castle Lite", ""), ("Smirnoff Spin", ""),
    ("Bottled Water 500ml", ""), ("Hunters Gold", ""),
])
def test_photo_matches_only_the_same_product(name, slug):
    assert image_slug(name) == slug


def test_every_photo_exists_and_is_credited():
    from inventory.liquor_images import _RULES

    with open(os.path.join(settings.BASE_DIR, "static", "img", "drinks", "CREDITS.md"), encoding="utf-8") as fh:
        credits = fh.read()
    for _, _, slug in _RULES:
        assert os.path.exists(os.path.join(settings.BASE_DIR, "static", "img", "drinks", f"{slug}.jpg")), slug
        assert f"| {slug}.jpg |" in credits, slug
    assert product_image("Savanna Dry").endswith("img/drinks/savanna-dry.jpg")

