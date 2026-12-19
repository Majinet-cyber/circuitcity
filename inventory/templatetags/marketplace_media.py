from django import template

from inventory.services.marketplace_media import (
    listing_media,
    marketplace_image_url,
    placeholder_icon,
)
from inventory.services.media_safety import safe_field_url

register = template.Library()


@register.filter
def listing_card_media(listing):
    return listing_media(listing)


@register.filter
def marketplace_image_src(image_obj):
    return marketplace_image_url(image_obj)


@register.filter
def marketplace_placeholder(vertical):
    return placeholder_icon(vertical)


@register.filter
def safe_media_url(field_file):
    return safe_field_url(field_file)


@register.filter
def mp_category(vertical):
    """Customer-facing category name for a listing's vertical."""
    from inventory.marketplace_vertical_config import category_label

    return category_label(vertical)


@register.filter
def mp_initials(text):
    """Up to two initials for a typographic placeholder tile (no clip-art)."""
    words = [w for w in str(text or "").replace("-", " ").split() if w[:1].isalnum()]
    if not words:
        return "E"
    return "".join(w[0] for w in words[:2]).upper()


@register.filter
def replace(value, arg):
    """Replace occurrences in a string. Usage: {{ value|replace:"old,new" }}"""
    try:
        old, new = arg.split(",", 1)
        return str(value).replace(old, new)
    except (ValueError, AttributeError):
        return value
