from django import template

from catalog.flags import catalog_enabled

register = template.Library()


@register.simple_tag(takes_context=True)
def catalog_picker_on(context):
    """True when the shared catalog picker should show for the active business."""
    business = context.get("business") or context.get("active_business")
    if business is None:
        request = context.get("request")
        try:
            from tenants.resolution import resolve_active_business

            business = resolve_active_business(request) if request else None
        except Exception:
            business = None
    return catalog_enabled(business)
