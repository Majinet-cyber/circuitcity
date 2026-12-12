"""
Settings hub: makes the shared Settings page feel like *this* business's
settings, not a generic form.

Everything here is read-only and best-effort: a missing app, URL or field
must never break the Settings page, so each piece is guarded.
"""
from __future__ import annotations

from datetime import date

from django.urls import NoReverseMatch, reverse

# Look and voice for each vertical. Colours match each vertical's dashboard.
THEMES = {
    "phones": ("#4338ca", "linear-gradient(135deg,#4f46e5 0%,#4338ca 50%,#312e81 100%)", "bi-phone",
               "Phones, IMEIs, dealers and agents."),
    "liquor": ("#a3297d", "linear-gradient(135deg,#db2777 0%,#a21caf 55%,#7c3aed 100%)", "bi-cup-straw",
               "Bottles, shots, credit and the bar team."),
    "clothing": ("#be185d", "linear-gradient(135deg,#f472b6 0%,#db2777 55%,#9d174d 100%)", "bi-bag-heart",
                 "Styles, sizes, colours and the shop floor."),
    "pharmacy": ("#0f766e", "linear-gradient(135deg,#14b8a6 0%,#0f766e 55%,#134e4a 100%)", "bi-capsule",
                 "Medicines, batches, expiry and dispensing."),
    "gym": ("#ea580c", "linear-gradient(135deg,#fb923c 0%,#ea580c 55%,#9a3412 100%)", "bi-heart-pulse",
            "Members, plans, check-ins and trainers."),
    "grocery": ("#16a34a", "linear-gradient(135deg,#4ade80 0%,#16a34a 55%,#14532d 100%)", "bi-basket",
                "Fresh stock, quick sales and suppliers."),
    "hardware": ("#b45309", "linear-gradient(135deg,#f59e0b 0%,#b45309 55%,#78350f 100%)", "bi-tools",
                 "Materials, quotes and trade customers."),
    "cement": ("#57534e", "linear-gradient(135deg,#a8a29e 0%,#57534e 55%,#292524 100%)", "bi-bricks",
               "Bags, loads and building customers."),
    "farm": ("#4d7c0f", "linear-gradient(135deg,#84cc16 0%,#4d7c0f 55%,#365314 100%)", "bi-flower1",
             "Fields, inputs, harvests and buyers."),
    "welding": ("#475569", "linear-gradient(135deg,#94a3b8 0%,#475569 55%,#1e293b 100%)", "bi-fire",
                "Jobs, estimates and workshop materials."),
    "car_hire": ("#0369a1", "linear-gradient(135deg,#38bdf8 0%,#0369a1 55%,#0c4a6e 100%)", "bi-car-front",
                 "Fleet, bookings and drivers."),
    "car_dealer": ("#1d4ed8", "linear-gradient(135deg,#60a5fa 0%,#1d4ed8 55%,#1e3a8a 100%)", "bi-car-front-fill",
                   "Vehicles, buyers and the showroom."),
    "energy": ("#ca8a04", "linear-gradient(135deg,#facc15 0%,#ca8a04 55%,#713f12 100%)", "bi-sun",
               "Solar systems, installs and savings."),
    "mobile_money": ("#0891b2", "linear-gradient(135deg,#22d3ee 0%,#0891b2 55%,#164e63 100%)", "bi-phone-vibrate",
                     "Float, transactions and agents."),
    "butchery": ("#b91c1c", "linear-gradient(135deg,#f87171 0%,#b91c1c 55%,#7f1d1d 100%)", "bi-shop",
                 "Cuts, weights and daily fresh stock."),
    "consultancy": ("#7c3aed", "linear-gradient(135deg,#a78bfa 0%,#7c3aed 55%,#4c1d95 100%)", "bi-briefcase",
                    "Clients, projects and invoices."),
    "mixed_retail": ("#0d9488", "linear-gradient(135deg,#2dd4bf 0%,#0d9488 55%,#134e4a 100%)", "bi-shop-window",
                     "Every product line in one store."),
}
DEFAULT_THEME = ("#059669", "linear-gradient(135deg,#34d399 0%,#059669 55%,#064e3b 100%)", "bi-gear",
                 "Your profile, security and business tools.")

# Sidebar keys -> which group they belong to on the Settings page, plus a
# one-line description. Keys not listed fall back to the "shop" group.
GROUPS = [
    ("shop", "Run the shop", "bi-shop"),
    ("money", "Money & costs", "bi-cash-coin"),
    ("team", "Team & places", "bi-people"),
    ("safety", "Fix & protect", "bi-shield-check"),
]
KEY_GROUP = {
    "wallet": "money", "admin_wallet": "money", "costs": "money", "billing": "money",
    "billing_history": "money", "credits": "money", "dealer_credit": "money", "reconciliation": "money",
    "agents": "team", "locations": "team", "assignments": "team", "performance": "team", "time_logs": "team",
    "data_correction": "safety", "backups": "safety", "fix_mistakes": "safety",
}
BLURBS = {
    "costs": "Rent, salaries and bills that come off your profit.",
    "admin_wallet": "Cash & bank, payouts and the company ledger.",
    "wallet": "Commissions and what each person has earned.",
    "billing": "Your Emajinet plan and limits.",
    "billing_history": "Invoices and receipts for your plan.",
    "credits": "Customers who owe you and what they have paid.",
    "dealer_credit": "Phones given to dealers now, paid later.",
    "reconciliation": "Match counted cash against recorded sales.",
    "agents": "Invite staff, set roles, approve new agents.",
    "locations": "Shops, branches and stores you run.",
    "assignments": "Hand stock to staff and track it back.",
    "performance": "Who is selling and who needs help.",
    "time_logs": "Clock-in history for your team.",
    "data_correction": "Undo a wrong sale or entry, with a full record.",
    "backups": "Download a copy of all your business data.",
    "fix_mistakes": "Undo a wrong sale or delivery. Stock and cash are put right.",
    "marketplace": "Your public listings on Emajinet.",
    "reports": "Profit & loss and exports.",
    "simulator": "Try price and cost changes before you make them.",
    "add_product": "Add a new product to your list.",
    "stock": "Everything in stock and its value.",
    "analytics": "Trends, best sellers and team results.",
    "hub": "All liquor stock tools on one page.",
    "accessories": "Chargers, earphones, cases: stock and sales.",
    "accessories_stock_in": "Add accessories to stock.",
    "accessories_sell": "Sell accessories by quantity.",
    "sales_history": "Every sale, with receipts.",
    "products": "Phone models and their prices.",
    "orders": "Purchase orders to suppliers.",
}
# Day-to-day selling screens already live in the bottom bar; keep Settings for setup.
SKIP_KEYS = {"dashboard", "sell", "accessories_sell", "scan_in", "scan_sold", "home", "hub", "my_stock", "pos"}


def _url(name: str) -> str | None:
    if not name:
        return None
    if name.startswith("/"):
        return name
    try:
        return reverse(name)
    except NoReverseMatch:
        return None


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def build_settings_hub(request) -> dict:
    from inventory.utils_verticals import (get_vertical_display_name, get_vertical_kind,
                                           get_vertical_sidebar_items)
    from tenants.services.active_business import get_active_business

    user = request.user
    business = _safe(lambda: get_active_business(request))
    vertical = get_vertical_kind(business) if business else "generic"
    color, gradient, icon, tagline = THEMES.get(vertical, DEFAULT_THEME)

    membership = None
    if business is not None:
        from tenants.models import Membership
        membership = _safe(lambda: Membership.objects.filter(user=user, business=business, status="ACTIVE")
                           .order_by("pk").first())
    role = (getattr(membership, "role", "") or "").upper()
    is_manager = bool(user.is_superuser or role in ("OWNER", "MANAGER", "ADMIN", "BAR_MANAGER")
                      or (business is not None and getattr(business, "owner_id", None) == user.pk))

    hub = {
        "vertical": vertical,
        "vertical_name": get_vertical_display_name(vertical) if business else "Your account",
        "color": color, "gradient": gradient, "icon": icon, "tagline": tagline,
        "business": business, "role": role.replace("_", " ").title() if role else "",
        "is_manager": is_manager, "groups": [], "snapshot": [], "checklist": [], "done": 0, "total": 0,
    }
    if business is None:
        return hub

    # Emajinet 2.0 "Make It Yours" (flag-gated, managers only)
    if is_manager:
        def _miy_url():
            from capabilities.flags import make_it_yours_enabled
            return reverse("capabilities:make_it_yours") if make_it_yours_enabled(business) else ""
        hub["make_it_yours_url"] = _safe(_miy_url) or ""

    # --- Business snapshot (real counts only) ---
    from tenants.models import Membership
    team = _safe(lambda: Membership.objects.filter(business=business, status="ACTIVE").count(), 0)
    places = _safe(lambda: business.locations.count(), None)
    if places is None:
        from inventory.models import Location
        places = _safe(lambda: Location.objects.filter(business=business).count(), 0)
    sub = _safe(lambda: business.subscription, None)
    plan = ""
    if sub is not None:
        plan_name = _safe(lambda: sub.plan.name, "") or ""
        status = (_safe(lambda: sub.status, "") or "").lower()
        plan = f"{plan_name} · trial" if status == "trial" and plan_name else plan_name
    monthly = []
    if is_manager:
        from wallet.services_costs import monthly_costs_qs, recurring_stop
        from django.utils import timezone as _tz
        today = _tz.localdate()
        monthly = _safe(lambda: [c for c in monthly_costs_qs(business)
                                 if not recurring_stop(c) or recurring_stop(c) >= today], []) or []
    hub["snapshot"] = [
        {"label": "Team", "value": team, "icon": "bi-people"},
        {"label": "Locations", "value": places, "icon": "bi-geo-alt"},
    ]
    if plan:
        hub["snapshot"].append({"label": "Plan", "value": plan, "icon": "bi-stars"})
    if is_manager:
        hub["snapshot"].append({"label": "Monthly costs", "value": len(monthly), "icon": "bi-receipt"})

    # --- Setup checklist (each item is a real check) ---
    has_photo = bool(_safe(lambda: user.profile.avatar and user.profile.avatar.url, False))
    has_logo = bool(_safe(lambda: business.logo and business.logo.url, False))
    checks = [
        ("Add your photo", has_photo, "#profile-security"),
    ]
    if is_manager:
        checks += [
            ("Add your business logo", has_logo, _url("inventory:marketplace_storefront_settings") or "#storefront"),
            ("Invite your team", team > 1, _url("tenants:manager_review_agents") or "#"),
            ("Record monthly costs like rent", bool(monthly), _url("wallet:admin_cost_list") or "#"),
        ]
    hub["checklist"] = [{"label": l, "done": d, "url": u} for l, d, u in checks]
    hub["done"] = sum(1 for _, d, _ in checks if d)
    hub["total"] = len(checks)
    hub["pct"] = int(round(100 * hub["done"] / hub["total"])) if hub["total"] else 100

    # --- This vertical's own tools, grouped ---
    items = _safe(lambda: get_vertical_sidebar_items(vertical), []) or []
    grouped = {k: [] for k, _, _ in GROUPS}
    seen = set()
    for it in items:
        key = it.get("key") or ""
        if (it.get("is_header") or it.get("is_menu") or key in seen or key == "settings_tools"
                or (key in SKIP_KEYS and not it.get("hub_only"))
                or (it.get("require_manager") and not is_manager)):
            continue
        url = _url(it.get("url") or "")
        if not url:
            continue
        seen.add(key)
        grouped[KEY_GROUP.get(key, "shop")].append({
            "key": key, "label": it.get("label") or key.replace("_", " ").title(),
            "icon": it.get("icon") or "bi-dot", "url": url,
            "blurb": BLURBS.get(key, ""),
        })
    hub["groups"] = [{"key": k, "title": t, "icon": i, "items": grouped[k]} for k, t, i in GROUPS if grouped[k]]
    return hub
