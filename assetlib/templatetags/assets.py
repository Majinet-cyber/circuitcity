"""{% load assets %}

{% asset_url "airtel-money" %}                -> URL of the canonical Airtel Money logo
{% asset "tnm-mpamba" 32 %}                   -> <img> 32px, lazy, with alt text
{% product_picture product.name product.brand 48 %}  -> best registry picture or the placeholder
{% business_tile business.business_kind 40 %}
"""
from django import template
from django.templatetags.static import static
from django.utils.html import format_html

from assetlib import registry

register = template.Library()


def _img(url, alt, size, css):
    return format_html('<img src="{}" alt="{}" width="{}" height="{}" loading="lazy" decoding="async" class="{}">',
                       url, alt, size, size, css)


@register.simple_tag
def asset_url(key, fallback=registry.FALLBACK):
    return registry.url(key, fallback)


@register.simple_tag
def asset(key, size=32, css="", alt=""):
    a = registry.resolve(key)
    if a is None:
        return _img(static(registry.FALLBACK), alt or str(key or ""), size, css)
    return _img(a.url, alt or a.name, size, css)


@register.simple_tag
def product_picture(name, brand="", size=48, css=""):
    a = registry.match_product(str(name or ""), str(brand or ""))
    if a is None:
        return _img(static(registry.FALLBACK), name or "", size, css)
    return _img(a.url, name or a.name, size, css)


@register.simple_tag
def business_tile(kind, size=40, css=""):
    a = registry.business_tile(kind)
    return _img(a.url if a else static(registry.FALLBACK), a.name if a else (kind or ""), size, css)


@register.simple_tag
def product_image_url(name, brand=""):
    return registry.product_image_url(name, brand)


@register.simple_tag
def matched_product_url(name, brand=""):
    return registry.matched_product_url(name, brand)
