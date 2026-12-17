"""Shared, price-free suggestions for General Store. Never read another shop's catalog."""
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Device:
    kind: str
    brand: str
    model: str
    ram: str = ""
    storage: str = ""
    cpu: str = ""

    @property
    def label(self):
        if self.model.casefold().startswith(self.brand.casefold() + " "):
            return self.model
        return f"{self.brand} {self.model}"

    @property
    def name(self):
        return " · ".join(v for v in [self.label, self.storage, self.ram, self.cpu] if v)

    @property
    def preset(self):
        return {key: value for key, value in vars(self).items() if key != "kind" and value}


@lru_cache(maxsize=1)
def devices():
    from inventory.electronics_catalog_seed import LAPTOP_TEMPLATES
    from inventory.phone_catalog_seed import FLAGSHIP_PHONES
    from inventory.phone_starters import DEFAULT_PRODUCTS, STARTER_MODELS

    brands = {"TECNO": "TECNO", "ITEL": "itel", "IPHONE": "Apple", "GOOGLE PIXEL": "Google",
              "OPPO": "OPPO", "VIVO": "vivo", "REALME": "realme"}
    variants = {}

    def phone(brand, model, ram="", storage=""):
        brand = brands.get(brand.upper(), brand.title())
        if model.lower().startswith(brand.lower() + " "):
            model = model[len(brand) + 1:]
        item = Device("phone", brand, model, f"{ram}GB" if ram else "", f"{storage}GB" if storage else "")
        variants.setdefault(item.name.casefold(), item)

    for row in FLAGSHIP_PHONES:
        phone(row["brand"], row["model"], row["ram"], row["rom"])
    for brand, model, ram, storage, *_ in DEFAULT_PRODUCTS:
        phone(brand, model, ram, storage)
    for row in STARTER_MODELS:
        model = row["model"]
        storage = row["variant"].strip("()").removesuffix("GB").split("+")[-1]
        if not any(d.model.casefold() == model.casefold() and (not storage or d.storage == storage + "GB")
                   for d in variants.values()):
            phone(row["brand"], model, storage=storage)

    for row in LAPTOP_TEMPLATES:
        item = Device("laptop", row["brand"], row["model_name"], row["ram_str"], row["storage_str"], row["cpu"])
        variants.setdefault(item.name.casefold(), item)
    return {item.name: item for item in variants.values()}


# Each row describes what is sold, in its usual unit. No opening quantity or price.
SUGGESTIONS = {
    "electronics": {
        "pcs": "USB-C hub|Laptop sleeve|Laptop battery|Wireless mouse|Wireless keyboard|Laptop cooling pad|"
               "HDMI adapter|M.2 NVMe SSD|DDR4 laptop RAM|USB-C laptop charger|MiFi hotspot|Ring light|"
               "Smart TV box|Surge protector|Wireless earbuds|Bluetooth soundbar|Memory card reader|HDMI cable",
    },
    "clothing-fashion": {
        "pcs": "Denim jacket|Puffer jacket|Polo shirt|Cargo trousers|Chino trousers|Wrap dress|Kaftan|"
               "Pencil skirt|School blazer|School shorts|School tie|Work overalls|Scrub top|Tracksuit bottoms",
        "set": "Scrub suit|Two-piece suit|School sports kit",
    },
    "shoes": {"pair": "Leather loafers|Safety boots|School sandals|Football boots|Gumboots|Running shoes|"
                       "Canvas trainers|Ankle boots|Ballet flats|Walking sandals|Slides|Wedge heels|Shoe laces"},
    "general-goods": {
        "bag": "Maize flour 5 kg|Maize flour 10 kg|Maize flour 25 kg|Kilombero rice 5 kg|Charcoal bag",
        "pack": "Soya pieces|Ufa woyera|Tea bags|Groundnuts|Dried usipa|Dried beans|Mandasi pack|"
                "Washing powder sachets|Stock cubes|Matches|Bath tissue 10 pack",
        "bottle": "Cooking oil 500 ml|Cooking oil 2 litres|Cooking oil 5 litres|Dishwashing liquid 750 ml",
    },
    "furniture": {
        "pcs": "Single bed frame|Double bed frame|Queen bed frame|King bed frame|Bunk bed|Foam mattress|"
               "Spring mattress|Headboard|Bedside table|Chest of drawers|Two-door wardrobe|Three-door wardrobe|"
               "TV stand|Bookshelf|Office chair|Dining chair|Study desk|Corner sofa|Two-seater sofa|Coffee table",
        "set": "Dining table and four chairs|Six-seater dining set|Lounge suite",
    },
    "home-appliances": {"pcs": "Chest freezer|Upright freezer|Double-door fridge|Tabletop cooker|Gas stove|"
                               "Electric hotplate|Air fryer|Rice cooker|Hand mixer|Deep fryer|Steam iron|"
                               "Standing fan|Water dispenser|Sandwich maker|Electric pressure cooker"},
    "hardware-tools": {
        "pcs": "Claw hammer|Pipe wrench|Digital multimeter|Combination pliers|Step ladder|Trowel|"
               "Cordless drill|Grinding disc|Cutting disc|Spirit level|Hacksaw blade|Paint roller tray",
        "set": "Socket set|Drill bit set|Screwdriver set", "roll": "Masking tape|Thread seal tape",
    },
    "building-materials": {
        "pcs": "Air brick|Hollow block|Concrete lintel|Paving block|Roof ridge cap|Door frame|Door hinge|"
               "PVC gutter|Downpipe|Reinforcing bar 10 mm|Reinforcing bar 12 mm",
        "bag": "Tile adhesive|Wall putty|Tile grout", "sheet": "Gypsum board|Plywood sheet|Corrugated roofing sheet",
    },
    "beauty-cosmetics": {
        "pack": "Braiding hair|Crochet braids|False lashes|Cotton pads",
        "bottle": "Leave-in conditioner|Hair food oil|Body mist|Shower gel|Facial toner|Beard oil|Nail polish remover",
        "pcs": "Edge control gel|Lip gloss|Hair bonnet|Wig cap|Eyebrow pencil",
    },
    "pharmacy-personal-care": {
        "pcs": "Digital thermometer|First aid kit|Blood pressure monitor|Hot water bottle|Dental floss|Toothbrush",
        "pack": "Gauze pads|Adhesive plasters|Cotton wool|Sanitary pads|Disposable face masks|Maternity pads",
        "roll": "Elastic bandage|Medical tape",
    },
    "bags-accessories": {"pcs": "Laptop backpack|Crossbody bag|Travel duffel|Overnight bag|Cabin suitcase|Tote bag|"
                               "Gym bag|Waist bag|Card holder|Leather belt|Purse|Sunglasses|Key holder|School backpack"},
    "office-stationery": {
        "pcs": "A5 exercise book 48 pages|A5 exercise book 96 pages|A4 counter book|Attendance register|"
               "Receipt book duplicate|Invoice book triplicate|Petty cash book|Lever arch file|Scientific calculator|"
               "Whiteboard eraser|Pencil sharpener|Geometry set", "pack": "Laminating pouches|Sticky notes|File dividers",
        "roll": "Thermal receipt paper 57 mm|Thermal receipt paper 80 mm",
    },
    "kitchenware": {
        "pcs": "Aluminium pot|Non-stick frying pan|Cast iron pot|Pressure pot|Wooden spoon|Slotted spoon|"
               "Ladle|Rolling pin|Chopping board|Colander|Water jug|Measuring cup|Mixing bowl|Grater|"
               "Food flask|Tea flask|Lunch box|Dish rack|Bottle opener|Bread bin|Baking tray|Sieve",
        "set": "Dinner set|Cutlery set|Storage container set|Saucepan set",
    },
    "auto-accessories": {
        "pcs": "Car phone holder|USB car charger|Dashboard camera|Warning triangle|Wheel spanner|Car jack|"
               "Tyre inflator|Steering wheel cover|Tow rope|Reflective vest|Car air freshener",
        "set": "Car floor mats|Seat covers|Jumper cables",
    },
    "services-non-stock": {
        "service": "Document scanning|Lamination|Spiral binding|Colour printing|Passport photos|Computer setup|"
                   "Laptop diagnostics|Screen replacement labour|Clothing alterations|Local delivery|Furniture assembly|"
                   "Tyre fitting|Shoe repair|Hair braiding|Equipment hire",
    },
    "baby-kids": {"pcs": "Baby blanket|Baby grow|Changing mat|Baby bath|Baby carrier|Baby cot|Baby towel|"
                         "Training cup|Bottle brush|Baby bib|Baby socks|Teething ring|School lunch bag",
                  "pack": "Newborn nappies|Baby wipes|Cotton buds"},
    "agriculture-inputs": {
        "pack": "Hybrid maize seed|Groundnut seed|Soya bean seed|Tomato seed|Onion seed|Cabbage seed",
        "bag": "Broiler starter feed|Broiler finisher feed|Layer mash|Pig grower feed|Dairy meal",
        "pcs": "Chicken feeder|Chick drinker|Garden rake|Wheelbarrow|Watering hose",
    },
    "sports-fitness": {
        "pcs": "Training cone|Football pump|Goalkeeper jersey|Whistle|Netball|Basketball|Volleyball|"
               "Yoga mat|Foam roller|Resistance band|Kettlebell|Gym towel|Gym shaker",
        "pair": "Shin guards|Goalkeeper gloves|Boxing gloves",
    },
    "mobile-money-services": {
        "pcs": "Airtel SIM card|TNM SIM card|Airtel airtime voucher|TNM airtime voucher|Airtel data bundle|TNM data bundle",
    },
    "motor-oils-lubricants": {
        "bottle": "Motorcycle engine oil 4T|Two-stroke oil 2T|Automatic transmission fluid|CVT fluid|"
                  "Gear oil 80W-90|Gear oil 85W-140|Power steering fluid|Radiator coolant 1 litre|Brake fluid DOT 4",
        "tin": "Wheel bearing grease|Multipurpose grease", "container": "Hydraulic oil ISO 46|Hydraulic oil ISO 68",
    },
    "vehicle-motorcycle-parts": {
        "pcs": "Oil filter cartridge|Diesel fuel filter|Cabin air filter|Clutch master cylinder|Clutch slave cylinder|"
               "Clutch release bearing|Crankshaft sensor|Thermostat housing|Radiator cap|Upper radiator hose|"
               "Motorcycle clutch cable|Motorcycle throttle cable|Motorcycle inner tube|Rear sprocket",
        "set": "Rear brake shoes|Clutch kit|Motorcycle chain kit",
    },
    "electrical-solar": {
        "pcs": "Solar panel 100 W|Solar panel 450 W|Solar panel 550 W|Hybrid inverter 3 kVA|Hybrid inverter 5 kVA|"
               "MPPT charge controller|Lithium battery 12 V|Lithium battery 48 V|DC isolator|DC circuit breaker|"
               "Changeover switch|Double wall socket|Solar floodlight|Rechargeable lantern",
        "pair": "MC4 connectors", "m": "Solar cable 4 mm²|Solar cable 6 mm²|Twin and earth cable",
    },
}


def templates_for(slug):
    if slug == "electronics":
        for name in devices():
            yield name, "pcs"
    for unit, names in SUGGESTIONS.get(slug, {}).items():
        for name in names.split("|"):
            yield name, unit


def extend_templates(Department, Template):
    """Add global suggestions once for both existing installations and new shops."""
    created = skipped = 0
    for dept in Department.objects.filter(is_seeded=True, business__isnull=True, slug__in=SUGGESTIONS):
        known = {n.casefold() for n in Template.objects.filter(department=dept).values_list("name", flat=True)}
        rows = []
        for order, (name, unit) in enumerate(templates_for(dept.slug), 1000):
            if name.casefold() in known:
                skipped += 1
                continue
            known.add(name.casefold())
            rows.append(Template(department=dept, name=name, suggested_unit=unit, sort_order=order))
        if rows:
            Template.objects.bulk_create(rows)
            created += len(rows)
    return created, skipped
