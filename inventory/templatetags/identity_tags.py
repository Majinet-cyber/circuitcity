"""Personal identity card shown at the top of every vertical dashboard:
greeting with the user's own name, business, role, vertical and the quote of
the hour (from the existing quote library)."""
from django import template
from django.utils import timezone

register = template.Library()

VERTICAL_STYLE = {
    "liquor": ("Liquor & Bar", "#db2777"), "phones": ("Phones & Electronics", "#4f46e5"),
    "clothing": ("Clothing & Fashion", "#0ea5e9"), "pharmacy": ("Pharmacy & Cosmetics", "#059669"),
    "grocery": ("Grocery", "#16a34a"), "mixed_retail": ("General Store", "#f97316"),
    "gym": ("Gym & Fitness", "#dc2626"), "butchery": ("Butchery", "#b91c1c"),
    "energy": ("Renewable Energy", "#ca8a04"), "farm": ("Farm", "#65a30d"),
    "car_hire": ("Car Hire", "#0f766e"), "car_dealer": ("Car Dealer", "#334155"),
    "welding": ("Welding & Fabrication", "#ea580c"), "hardware": ("Hardware", "#78716c"),
    "cement": ("Building Materials", "#78716c"), "mobile_money": ("Mobile Money", "#7c3aed"),
    "consultancy": ("Consultancy", "#2563eb"),
}


@register.simple_tag(takes_context=True, name="identity_details")
@register.inclusion_tag("partials/identity_card.html", takes_context=True)
def identity_card(context):
    request = context.get("request")
    user = getattr(request, "user", None)
    business = context.get("business") or context.get("active_business")
    hour = timezone.localtime().hour
    greeting = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
    name = ""
    if user is not None and user.is_authenticated:
        name = (user.first_name or user.get_full_name() or user.username.split("@")[0]).strip()
    kind = (getattr(business, "business_kind", "") or "").lower()
    label, color = VERTICAL_STYLE.get(kind, ((kind or "Business").replace("_", " ").title(), "#f97316"))
    role = ""
    m = context.get("membership")
    if m is not None and getattr(m, "role", ""):
        role = {"MANAGER": "Manager", "OWNER": "Owner", "ADMIN": "Admin", "AGENT": "Agent"}.get(m.role, m.role.title())
    elif context.get("IS_MANAGER"):
        role = "Manager"
    quote = {}
    try:
        from dashboard.helpers_quotes import get_quote_for_slot
        quote = get_quote_for_slot(user, slot=hour % 10 + 1) if user is not None else {}
    except Exception:
        quote = {}
    initials = "".join(w[0] for w in (getattr(business, "name", "") or name or "E").split()[:2]).upper()
    return {"business": business, "greeting": greeting, "name": name, "label": label, "color": color,
            "role": role, "quote": quote, "initials": initials}
