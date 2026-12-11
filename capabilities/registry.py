"""
Capability registry: the vocabulary Emajinet uses to describe what a business
does (activities) and which tools it needs (capabilities).

Pure data, no database access. Everything else in the ``capabilities`` app is
built on these tables.

Concepts (see docs/emajinet-2.0/ARCHITECTURE.md):

* Business (``tenants.Business``)  - an independent, isolated workspace.
* Activity                         - something a business does or sells
                                      ("liquor", "phones_electronics", "hair_beauty").
                                      A business can have several; an activity is a
                                      department *inside* one business.
* Capability                       - an operational tool ("imei", "layby",
                                      "appointments"). Activities imply capabilities;
                                      merchants can switch optional ones on or off.
* Revenue model                    - how money is made ("stocked_products", "labour").

``business_kind`` stays the business's *home experience* (dashboards and routing)
and the source of defaults for businesses that existed before 2.0.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Tuple

# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------

GROUP_SELLING = "selling"
GROUP_STOCK = "stock"
GROUP_SERVICES = "services"
GROUP_MONEY = "money"
GROUP_TEAM = "team"
GROUP_GROWTH = "growth"

GROUP_LABELS = {
    GROUP_SELLING: "Selling",
    GROUP_STOCK: "Stock",
    GROUP_SERVICES: "Services & work",
    GROUP_MONEY: "Payments & credit",
    GROUP_TEAM: "Team",
    GROUP_GROWTH: "Growth",
}


@dataclass(frozen=True)
class Capability:
    key: str
    label: str
    group: str
    description: str
    # Core capabilities can't be switched off by the merchant (they protect
    # records or money). Everything else is optional.
    core: bool = False
    # Other capabilities that must be on for this one to work.
    requires: Tuple[str, ...] = ()


_CAPS = [
    # Selling
    Capability("sales", "Sales", GROUP_SELLING, "Record sales and print receipts.", core=True),
    Capability("variants", "Sizes & colours", GROUP_SELLING, "Products with sizes, colours or styles.", requires=("inventory",)),
    Capability("unit_conversions", "Packs, crates & servings", GROUP_SELLING, "Sell by bottle, crate, carton, shot or single unit.", requires=("inventory",)),
    Capability("measured_units", "Sell by weight or length", GROUP_SELLING, "Kilograms, litres or metres instead of pieces.", requires=("inventory",)),
    Capability("quotations", "Quotations", GROUP_SELLING, "Send priced quotes before the work or sale."),
    Capability("invoicing", "Invoices", GROUP_SELLING, "Invoice customers and track what is unpaid."),
    Capability("custom_orders", "Custom orders", GROUP_SELLING, "Orders made to request, with a future delivery date."),
    Capability("warranties", "Warranties", GROUP_SELLING, "Warranty periods on items sold."),
    Capability("vehicles", "Individual vehicles", GROUP_SELLING, "Track each vehicle with its own photos, costs and profit."),
    # Stock
    Capability("inventory", "Stock", GROUP_STOCK, "Keep stock counts, stock in and stock value."),
    Capability("barcode", "Barcode scanning", GROUP_STOCK, "Scan barcodes to find products.", requires=("inventory",)),
    Capability("imei", "IMEI tracking", GROUP_STOCK, "Record each phone's IMEI on stock in and sale.", requires=("inventory",)),
    Capability("serials", "Serial numbers", GROUP_STOCK, "Track serial numbers on individual items.", requires=("inventory",)),
    Capability("expiry_batches", "Expiry & batches", GROUP_STOCK, "Batch numbers and expiry dates.", requires=("inventory",)),
    Capability("suppliers", "Suppliers", GROUP_STOCK, "Keep suppliers and what you bought from them."),
    Capability("production", "Production & recipes", GROUP_STOCK, "Make products from ingredients and cost them."),
    # Services & work
    Capability("services", "Services", GROUP_SERVICES, "Sell services that don't use stock."),
    Capability("labour", "Labour charges", GROUP_SERVICES, "Charge for work, separately from materials."),
    Capability("billable_hours", "Billable hours", GROUP_SERVICES, "Charge by the hour or day.", requires=("services",)),
    Capability("projects", "Projects & milestones", GROUP_SERVICES, "Jobs with milestones, costs and profit."),
    Capability("appointments", "Appointments", GROUP_SERVICES, "Customer bookings and schedules."),
    Capability("memberships", "Memberships", GROUP_SERVICES, "Members, renewals and attendance."),
    Capability("rentals", "Rentals & hire", GROUP_SERVICES, "Hire out assets by the day or trip."),
    # Payments & credit
    Capability("layby", "Layby", GROUP_MONEY, "Customers pay over time before collecting."),
    Capability("credit_sales", "Credit sales", GROUP_MONEY, "Sell now, customer pays later."),
    Capability("deposits", "Deposits", GROUP_MONEY, "Take a deposit before delivery."),
    Capability("mobile_money_ops", "Mobile money agent", GROUP_MONEY, "Float, deposits, withdrawals and commission."),
    # Team
    Capability("employees", "Team members", GROUP_TEAM, "Invite agents and managers."),
    Capability("commissions", "Commissions", GROUP_TEAM, "Pay staff commission on sales.", requires=("employees",)),
    Capability("attendance", "Clock in & out", GROUP_TEAM, "Staff arrival and departure times.", requires=("employees",)),
    Capability("payroll", "Payroll & payslips", GROUP_TEAM, "Salaries and payslips.", requires=("employees",)),
    Capability("branches", "Branches", GROUP_TEAM, "More than one shop or location."),
    # Growth
    Capability("marketplace", "Marketplace", GROUP_GROWTH, "Publish products and services on Emajinet Market."),
    Capability("advanced_analytics", "Advanced analytics", GROUP_GROWTH, "Deeper reports and comparisons."),
    Capability("gamification", "Targets & milestones", GROUP_GROWTH, "Goals and progress that keep the team motivated."),
]

CAPABILITIES: Dict[str, Capability] = {c.key: c for c in _CAPS}
CORE_CAPABILITIES: FrozenSet[str] = frozenset(k for k, c in CAPABILITIES.items() if c.core)

# Capabilities every business has unless it switches them off.
BASELINE_CAPABILITIES: FrozenSet[str] = frozenset({"sales", "employees", "branches", "gamification"})


# ---------------------------------------------------------------------------
# Activities
# ---------------------------------------------------------------------------

KIND_PRODUCTS = "products"
KIND_SERVICES = "services"
KIND_SPECIALIZED = "specialized"  # has its own operational rules (gym, mobile money...)


@dataclass(frozen=True)
class Activity:
    key: str
    label: str
    kind: str
    capabilities: FrozenSet[str]
    # Words merchants use for it. Matched case-insensitively, whole words.
    aliases: Tuple[str, ...] = ()
    # Legacy BusinessKind code whose home experience fits this activity best.
    home_kind: str = "mixed_retail"
    # General Store departments (inventory/mixed_retail_seed.py) this maps to.
    retail_departments: Tuple[str, ...] = ()
    description: str = ""


def _a(key, label, kind, caps, aliases=(), home_kind="mixed_retail", depts=(), description=""):
    return Activity(
        key=key,
        label=label,
        kind=kind,
        capabilities=frozenset(caps),
        aliases=tuple(aliases),
        home_kind=home_kind,
        retail_departments=tuple(depts),
        description=description,
    )


_RETAIL = ("inventory", "suppliers")

_ACTS = [
    _a("liquor", "Liquor & bar", KIND_PRODUCTS, _RETAIL + ("unit_conversions", "credit_sales"),
       ("liquor", "bar", "bottle store", "beer", "whisky", "spirits", "wine", "drinks", "pub", "tavern", "alcohol"),
       home_kind="liquor"),
    _a("phones_electronics", "Phones & electronics", KIND_PRODUCTS,
       _RETAIL + ("imei", "serials", "barcode", "warranties", "layby"),
       ("phone", "phones", "smartphone", "electronics", "tv", "television", "speaker", "charger", "laptop",
        "tablet", "earphones", "headphones", "samsung", "tecno", "itel", "iphone", "gadgets"),
       home_kind="phones", depts=("electronics",)),
    _a("clothing", "Clothing & fashion", KIND_PRODUCTS, _RETAIL + ("variants", "barcode", "layby"),
       ("clothing", "clothes", "fashion", "boutique", "dresses", "hoodies", "t-shirts", "tshirts", "trousers",
        "uniforms", "apparel", "wear"),
       home_kind="clothing", depts=("clothing-fashion",)),
    _a("jerseys", "Football jerseys & sportswear", KIND_PRODUCTS, _RETAIL + ("variants",),
       ("jersey", "jerseys", "football kits", "kits", "sportswear", "football shirts", "replica"),
       home_kind="clothing", depts=("sports-fitness",)),
    _a("shoes", "Shoes", KIND_PRODUCTS, _RETAIL + ("variants",),
       ("shoes", "sneakers", "footwear", "sandals", "boots"), depts=("shoes",)),
    _a("groceries", "Groceries & household", KIND_PRODUCTS, _RETAIL + ("unit_conversions", "expiry_batches", "barcode"),
       ("grocery", "groceries", "supermarket", "sugar", "rice", "flour", "cooking oil", "soap", "household",
        "provisions", "tuck shop", "kantini"),
       home_kind="grocery", depts=("general-goods",)),
    _a("pharmacy", "Pharmacy", KIND_PRODUCTS, _RETAIL + ("expiry_batches", "barcode"),
       ("pharmacy", "chemist", "drug store", "medicine", "medicines", "drugs"),
       home_kind="pharmacy", depts=("pharmacy-personal-care",)),
    _a("beauty_products", "Cosmetics & beauty products", KIND_PRODUCTS, _RETAIL + ("expiry_batches", "barcode"),
       ("cosmetics", "makeup", "lotion", "perfume", "beauty products", "skincare", "hair products"),
       home_kind="pharmacy", depts=("beauty-cosmetics",)),
    _a("hardware", "Hardware & tools", KIND_PRODUCTS, _RETAIL + ("measured_units",),
       ("hardware", "tools", "plumbing", "paint", "nails", "bolts"),
       home_kind="hardware", depts=("hardware-tools",)),
    _a("building_materials", "Cement & building materials", KIND_PRODUCTS, _RETAIL + ("measured_units", "unit_conversions"),
       ("cement", "building materials", "iron sheets", "bricks", "construction"),
       home_kind="cement", depts=("building-materials",)),
    _a("electrical", "Electrical supplies", KIND_PRODUCTS, _RETAIL + ("measured_units",),
       ("electrical", "cable", "cables", "switches", "sockets", "breakers", "bulbs", "wiring"),
       home_kind="hardware", depts=("hardware-tools",)),
    _a("motor_oils", "Motor oils & lubricants", KIND_PRODUCTS, _RETAIL + ("unit_conversions",),
       ("motor oil", "engine oil", "lubricants", "oil", "grease", "coolant", "brake fluid"),
       depts=("auto-accessories",)),
    _a("auto_spares", "Car spare parts", KIND_PRODUCTS, _RETAIL + ("serials",),
       ("spare parts", "car parts", "auto parts", "spares", "brake pads", "filters", "tyres", "tires", "mechanic"),
       depts=("auto-accessories",)),
    _a("moto_spares", "Motorcycle spare parts", KIND_PRODUCTS, _RETAIL,
       ("motorcycle", "motorbike", "bike parts", "boda", "chains", "sprockets"),
       depts=("auto-accessories",)),
    _a("furniture", "Furniture & home", KIND_PRODUCTS, _RETAIL + ("custom_orders", "deposits"),
       ("furniture", "sofa", "beds", "tables", "chairs", "home appliances"), depts=("furniture", "home-appliances")),
    _a("stationery", "Stationery & office", KIND_PRODUCTS, _RETAIL + ("barcode",),
       ("stationery", "books", "printing", "office supplies"), depts=("office-stationery",)),
    _a("bakery", "Cakes & bakery", KIND_PRODUCTS, ("production", "custom_orders", "deposits", "inventory"),
       ("cake", "cakes", "bakery", "baker", "cupcakes", "pastries", "bread", "confectionery")),
    _a("butchery", "Butchery", KIND_PRODUCTS, _RETAIL + ("measured_units",),
       ("butchery", "butcher", "meat", "beef", "goat meat", "pork"), home_kind="butchery"),
    _a("hair_beauty", "Hair & beauty services", KIND_SERVICES, ("services", "appointments", "commissions"),
       ("salon", "hair", "hairdresser", "barber", "barbershop", "braids", "braiding", "nails", "wigs",
        "cornrows", "beauty salon", "spa")),
    _a("consultancy", "Consultancy & professional services", KIND_SERVICES,
       ("services", "billable_hours", "quotations", "invoicing", "projects"),
       ("consultant", "consultancy", "consulting", "advisory", "research", "training", "accounting",
        "legal", "freelance", "agency", "professional services"),
       home_kind="consultancy"),
    _a("repairs", "Repairs & labour", KIND_SERVICES, ("services", "labour", "quotations"),
       ("repair", "repairs", "fixing", "technician", "mechanic", "installation"),
       depts=("services-non-stock",)),
    _a("energy", "Renewable energy", KIND_PRODUCTS,
       _RETAIL + ("serials", "warranties", "labour", "quotations", "projects", "services"),
       ("solar", "solar panels", "inverter", "inverters", "batteries", "renewable", "energy"),
       home_kind="energy"),
    _a("welding", "Welding & fabrication", KIND_SERVICES, ("quotations", "labour", "production", "projects"),
       ("welding", "welder", "fabrication", "metal work", "gates", "burglar bars"), home_kind="welding"),
    _a("car_dealer", "Car sales", KIND_SPECIALIZED, ("vehicles", "deposits", "suppliers"),
       ("car dealer", "car sales", "vehicles", "used cars", "car import", "cars for sale"),
       home_kind="car_dealer"),
    _a("car_hire", "Car hire", KIND_SPECIALIZED, ("rentals", "deposits"),
       ("car hire", "car rental", "rent a car", "fleet", "taxi"), home_kind="car_hire"),
    _a("gym", "Gym & fitness", KIND_SPECIALIZED, ("memberships", "services", "attendance"),
       ("gym", "fitness", "workout", "aerobics", "membership"), home_kind="gym"),
    _a("farm", "Farming", KIND_SPECIALIZED, ("production", "inventory", "suppliers"),
       ("farm", "farming", "farmer", "crops", "livestock", "poultry", "chickens", "maize", "agriculture"),
       home_kind="farm", depts=("agriculture-inputs",)),
    _a("mobile_money", "Mobile money agent", KIND_SPECIALIZED, ("mobile_money_ops",),
       ("mobile money", "airtel money", "mpamba", "agent banking", "cash out", "float"),
       home_kind="mobile_money", depts=("mobile-money-services",)),
    _a("general_retail", "General store", KIND_PRODUCTS, _RETAIL + ("barcode",),
       ("general store", "shop", "retail", "mixed", "wholesale", "duka"), depts=("general-goods",)),
    _a("other", "Something else", KIND_PRODUCTS, ("inventory",),
       description="Describe what you sell; you can switch on any tool you need.",
       depts=("other-custom",)),
]

ACTIVITIES: Dict[str, Activity] = {a.key: a for a in _ACTS}


# ---------------------------------------------------------------------------
# Revenue models and operating answers -> capabilities
# ---------------------------------------------------------------------------

REVENUE_MODELS: Dict[str, Tuple[str, FrozenSet[str]]] = {
    "stocked_products": ("Selling products I keep in stock", frozenset({"inventory"})),
    "products_on_demand": ("Selling products I order on request", frozenset({"custom_orders", "deposits"})),
    "labour": ("Charging for labour", frozenset({"labour", "services"})),
    "services": ("Providing services", frozenset({"services"})),
    "consultancy": ("Consultancy", frozenset({"services", "billable_hours", "invoicing"})),
    "hourly": ("Charging per hour or day", frozenset({"services", "billable_hours"})),
    "manufacturing": ("Making products", frozenset({"production", "inventory"})),
    "custom_orders": ("Custom orders", frozenset({"custom_orders", "deposits"})),
    "projects": ("Projects and contracts", frozenset({"projects", "quotations", "invoicing"})),
    "asset_sales": ("Selling big individual items (vehicles, machines)", frozenset({"vehicles", "deposits"})),
    "rentals": ("Renting things out", frozenset({"rentals", "deposits"})),
    "subscriptions": ("Subscriptions", frozenset({"memberships"})),
    "memberships": ("Memberships", frozenset({"memberships"})),
    "commissions": ("Earning commission", frozenset({"mobile_money_ops"})),
    "retainers": ("Monthly retainers", frozenset({"services", "invoicing"})),
}

# Yes/no operating questions. A "yes" switches the capability on, a "no" off.
OPERATING_QUESTIONS: Dict[str, Tuple[str, str]] = {
    "keeps_stock": ("Do you keep stock?", "inventory"),
    "uses_barcodes": ("Do you scan barcodes?", "barcode"),
    "has_variants": ("Do your products come in sizes or colours?", "variants"),
    "tracks_serials": ("Do you record serial numbers or IMEIs?", "serials"),
    "has_team": ("Do other people sell or work for you?", "employees"),
    "takes_bookings": ("Do customers book appointments?", "appointments"),
    "takes_deposits": ("Do you take deposits?", "deposits"),
    "gives_credit": ("Do you let customers pay later?", "credit_sales"),
    "manufactures": ("Do you make your own products?", "production"),
    "multiple_branches": ("Do you have more than one shop?", "branches"),
    "issues_quotes": ("Do you send quotations?", "quotations"),
    "charges_labour": ("Do you charge for labour separately?", "labour"),
}


# ---------------------------------------------------------------------------
# Legacy business_kind -> activities (existing businesses inherit these)
# ---------------------------------------------------------------------------

KIND_DEFAULT_ACTIVITIES: Dict[str, Tuple[str, ...]] = {
    "phones": ("phones_electronics",),
    "liquor": ("liquor",),
    "grocery": ("groceries",),
    "pharmacy": ("pharmacy", "beauty_products"),
    "clothing": ("clothing",),
    "gym": ("gym",),
    "hardware": ("hardware",),
    "cement": ("building_materials",),
    "farm": ("farm",),
    "welding": ("welding",),
    "car_hire": ("car_hire",),
    "car_dealer": ("car_dealer",),
    "energy": ("energy",),
    "mobile_money": ("mobile_money",),
    "mixed_retail": ("general_retail",),
    "consultancy": ("consultancy",),
    "butchery": ("butchery",),
}

# Capabilities a legacy vertical already offers today, beyond what its
# activities imply. Keeps resolve_capabilities() faithful to current behaviour.
KIND_EXTRA_CAPABILITIES: Dict[str, FrozenSet[str]] = {
    "phones": frozenset({"commissions", "attendance", "payroll", "credit_sales", "marketplace"}),
    "liquor": frozenset({"commissions", "attendance", "payroll"}),
    "clothing": frozenset({"commissions", "attendance", "marketplace"}),
    "pharmacy": frozenset({"attendance"}),
    "gym": frozenset({"employees"}),
    "mixed_retail": frozenset({"variants", "serials", "imei", "expiry_batches", "measured_units", "marketplace"}),
    "car_dealer": frozenset({"marketplace"}),
    "farm": frozenset({"marketplace"}),
    "welding": frozenset({"marketplace", "invoicing"}),
}

# Legacy section flags on Business -> activities they add.
SECTION_FLAG_ACTIVITIES: Dict[str, str] = {
    "has_cosmetics_section": "beauty_products",
    "has_groceries_section": "groceries",
    "has_cement_section": "building_materials",
}

VERSION = 1  # bump when the meaning of a key changes; keys are never reused.


def validate_registry() -> None:
    """Raise AssertionError if the tables reference unknown keys."""
    for cap in CAPABILITIES.values():
        for req in cap.requires:
            assert req in CAPABILITIES, f"{cap.key} requires unknown {req}"
    for act in ACTIVITIES.values():
        unknown = act.capabilities - CAPABILITIES.keys()
        assert not unknown, f"activity {act.key} has unknown capabilities {unknown}"
    for kind, acts in KIND_DEFAULT_ACTIVITIES.items():
        for a in acts:
            assert a in ACTIVITIES, f"kind {kind} maps to unknown activity {a}"
    for kind, caps in KIND_EXTRA_CAPABILITIES.items():
        assert caps <= CAPABILITIES.keys(), f"kind {kind} extra caps unknown"
    for _, caps in REVENUE_MODELS.values():
        assert caps <= CAPABILITIES.keys()
    for _, cap in OPERATING_QUESTIONS.values():
        assert cap in CAPABILITIES
    for act in SECTION_FLAG_ACTIVITIES.values():
        assert act in ACTIVITIES
