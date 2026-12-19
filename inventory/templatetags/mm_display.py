"""Display a ledger amount without discarding tambala or adding redundant zeroes."""

from django import template

register = template.Library()


@register.filter
def kwacha(value):
    if value is None or value == "":
        return "—"
    return "K " + format(value, ",.2f").removesuffix(".00")
