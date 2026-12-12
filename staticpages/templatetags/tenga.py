from django import template

from staticpages import tenga as T

register = template.Library()


@register.inclusion_tag("staticpages/partials/tenga_financing.html")
def tenga_financing(variant, layout="row", placement="", tone="light"):
    """Render the shared Tenga financing block.

    variant: "general" (both options), "phones", "solar", or "" for nothing.
    layout:  "section" (homepage), "row" (Marketplace results), "item"
             (one listing), "line" (one quiet sentence).
    placement: where it sits (test ids only; never sent to Tenga).
    tone: "light" or "dark" background.
    """
    d = T.destinations()
    return {
        "variant": variant or "",
        "layout": layout,
        "placement": placement,
        "tone": tone,
        "general": d[T.GENERAL],
        "phones": d[T.PHONES],
        "solar": d[T.SOLAR],
    }


@register.simple_tag
def tenga_url(key="general"):
    """Direct link to a Tenga section: general, phones or solar."""
    return T.destinations().get(key, T.destinations()[T.GENERAL]).url


@register.simple_tag
def tenga_solar_coming_soon():
    return T.solar_status() == T.COMING_SOON
