"""Clothing, electronics, phones, electrical, energy, drinks, groceries, butchery, cosmetics,
hair & beauty, baking, food, cleaning, furniture, gym.

`many(category, names, ...)` makes one generic template per name; the merchant adds
brand, size and price. Brands are listed separately and picked as an attribute.
"""
from .base import (APPAREL_SIZE, BAG, BOTTLE, BOX, CONDITION, COLOUR, DOZEN, KG, KIDS_SIZE, LITRE, MATERIAL,
                   METRE, PACKET, PAIR, PIECE, ROLL, SET, SHOE_SIZE, TIN, U, VOLTAGE, WARRANTY, WATTAGE, WEIGHT_PACK,
                   A, brand, cat, dept, svc, tpl)


def many(category, names, *, units=None, unit=None, asset="", attrs=None, tracking=None):
    out = []
    for n in names:
        if isinstance(n, tuple):
            name, extra = n[0], (n[1] if len(n) > 1 else {})
        else:
            name, extra = n, {}
        out.append(tpl(name, category, units=units, unit=unit, asset=extra.get("asset", asset),
                       attrs={**(attrs or {}), **extra.get("attrs", {})}, aliases=extra.get("aliases", ()),
                       tracking=tracking))
    return out


def al(*aliases, asset=None, attrs=None):
    d = {"aliases": aliases}
    if asset:
        d["asset"] = asset
    if attrs:
        d["attrs"] = attrs
    return d


PACKS = []

# ============================================================== clothing
_C = {"size": APPAREL_SIZE, "colour": COLOUR, "material": MATERIAL}
PACKS.append({
    "DEPARTMENT": dept("clothing", "Clothing & fashion", "tshirt", ("boutique", "fashion", "clothes")),
    "CATEGORIES": [
        cat("tops", "Tops & shirts", "clothing", "tshirt"), cat("bottoms", "Trousers, shorts & skirts", "clothing",
                                                                "trousers"),
        cat("dresses-suits", "Dresses & suits", "clothing", "dress"), cat("outerwear", "Jackets & hoodies",
                                                                          "clothing", "hoodie"),
        cat("football-jerseys", "Football jerseys & kits", "clothing", "jersey", ("jerseys", "kits")),
        cat("school-uniforms", "School uniforms", "clothing", "school-uniform"),
        cat("footwear", "Shoes & sneakers", "clothing", "sneaker"),
        cat("fashion-accessories", "Caps, bags & accessories", "clothing", "handbag"),
        cat("traditional-fabric", "Chitenje & fabric", "clothing", "chitenje"),
        cat("underwear-baby", "Underwear, sleepwear & baby", "clothing", "socks"),
    ],
    "BRANDS": [brand(n, ["clothing"]) for n in ("Nike", "Adidas", "Puma", "Umbro", "Kappa", "New Balance", "Reebok",
                                                "Converse", "Vans", "Levi's", "Bata", "Timberland", "Skechers",
                                                "Jordan", "Under Armour", "Fila")],
    "TEMPLATES": many("tops", ["T-shirt", "Polo shirt", "Formal shirt", "Blouse", "Vest", "Sweater / jersey (knit)"],
                      attrs=_C, asset="tshirt")
    + many("bottoms", ["Trousers", "Jeans", "Chinos", "Shorts", "Skirt", "Leggings", "Tracksuit bottoms"],
           attrs={**_C, "waist": A("Waist", [str(w) for w in range(26, 46, 2)])}, asset="trousers")
    + many("dresses-suits", [("Dress", al(asset="dress")), ("Suit", al(asset="suit")), ("Blazer", al(asset="suit")),
                             ("Wedding dress", al(asset="dress")), ("Jumpsuit", al(asset="dress"))], attrs=_C)
    + many("outerwear", ["Hoodie", "Jacket", "Track top", "Raincoat", "Puffer jacket"], attrs=_C, asset="hoodie")
    + [tpl("Football jersey", "football-jerseys", asset="jersey",
           attrs={"team": A("Team", []), "kit": A("Kit", ["Home", "Away", "Third", "Goalkeeper", "Training"]),
                  "season": A("Season", []), "version": A("Version", ["Fan / replica", "Player version", "Retro"]),
                  "size": A("Size", ["Kids 4-6", "Kids 8-10", "Kids 12-14", "S", "M", "L", "XL", "XXL"]),
                  "print": A("Name & number", ["Plain", "Printed"])},
           aliases=["jersey", "football shirt", "soccer jersey", "replica"]),
       tpl("Full football kit (shirt, shorts, socks)", "football-jerseys", units=[SET, U("team set", of="set")],
           asset="jersey", attrs={"team": A("Team", []), "size": APPAREL_SIZE}, aliases=["team kit", "kit set"]),
       tpl("Football boots", "football-jerseys", asset="sneaker", attrs={"size": SHOE_SIZE,
           "type": A("Sole", ["FG (firm ground)", "SG (soft ground)", "TF (turf)", "IC (indoor)"])},
           units=[PAIR], aliases=["boots", "soccer boots"]),
       tpl("Goalkeeper gloves", "football-jerseys", units=[PAIR], asset="handbag"),
       tpl("Shin guards", "football-jerseys", units=[PAIR], asset="socks"),
       tpl("Football socks", "football-jerseys", units=[PAIR], asset="socks", attrs={"colour": COLOUR}),
       tpl("Football", "football-jerseys", asset="football", attrs={"size": A("Size", ["3", "4", "5"])},
           aliases=["soccer ball", "ball"]),
       tpl("Scarf (team)", "football-jerseys", asset="chitenje", attrs={"team": A("Team", [])})]
    + many("school-uniforms", [("School shirt", al(asset="school-uniform")), ("School trousers", al(asset="trousers")),
                               ("School skirt / tunic", al(asset="skirt")), ("School jersey / sweater", al(asset="hoodie")),
                               ("School socks", al(asset="socks")), ("School shoes", al(asset="shoe"))],
           attrs={"size": KIDS_SIZE, "colour": COLOUR, "school": A("School", [])})
    + many("footwear", [("Sneakers", al("takkies", "trainers", asset="sneaker")), ("Formal shoes", al(asset="shoe")),
                        ("Boots", al(asset="shoe")), ("Sandals", al(asset="sandal")),
                        ("Slippers / slides", al("patapata", "flip flops", asset="sandal")),
                        ("Heels", al(asset="shoe")), ("Kids shoes", al(asset="sneaker"))],
           units=[PAIR], attrs={"size": SHOE_SIZE, "colour": COLOUR})
    + many("fashion-accessories", [("Cap", al(asset="cap")), ("Hat", al(asset="cap")), ("Belt", al(asset="belt")),
                                   ("Handbag", al(asset="handbag")), ("Backpack", al(asset="handbag")),
                                   ("Wallet", al(asset="handbag")), ("Sunglasses", al(asset="watch")),
                                   ("Watch", al(asset="watch")), ("Tie", al(asset="suit")), ("Socks", al(asset="socks"))],
           attrs={"colour": COLOUR})
    + many("traditional-fabric", [("Chitenje", al("chitenge", "wrapper", "zitenje")), "Fabric (per metre)",
                                  "Ankara / wax print", "Lace fabric"],
           units=[PIECE, METRE], asset="chitenje", attrs={"colour": COLOUR, "design": A("Design / print", [])})
    + many("underwear-baby", ["Underwear", "Bra", "Pyjamas", "Baby clothes", "Baby blanket", "Nappies (cloth)"],
           asset="socks", attrs={"size": APPAREL_SIZE, "colour": COLOUR}),
})

# ============================================================== phones & electronics
_E = {"condition": CONDITION, "warranty": WARRANTY}
PACKS.append({
    "DEPARTMENT": dept("electronics", "Phones & electronics", "smartphone", ("electronics", "phone shop")),
    "CATEGORIES": [
        cat("phones", "Phones", "electronics", "smartphone"), cat("phone-accessories", "Phone accessories",
                                                                  "electronics", "charger"),
        cat("computers", "Computers & tablets", "electronics", "laptop"),
        cat("tv-audio", "TV & audio", "electronics", "television"),
        cat("home-appliances", "Home appliances", "electronics", "fridge"),
        cat("electronics-services", "Repairs & services", "electronics", "repair"),
    ],
    "BRANDS": [brand(n, ["electronics"]) for n in (
        "Samsung", "Apple", "Tecno", "itel", "Infinix", "Xiaomi", "Redmi", "Huawei", "Oppo", "Vivo", "Nokia",
        "Motorola", "Google", "HP", "Dell", "Lenovo", "Acer", "Asus", "LG", "Sony", "Hisense", "TCL", "JBL",
        "Oraimo", "Anker", "Philips", "Panasonic", "Sharp", "Defy", "Skyworth", "Sinotec", "Bruhm", "Ramtons",
        "Canon", "Epson", "Kingston", "SanDisk", "Logitech")],
    "TEMPLATES": [
        tpl("Smartphone", "phones", tracking="serial", asset="smartphone",
            attrs={"model": A("Model", []), "storage": A("Storage", ["16GB", "32GB", "64GB", "128GB", "256GB",
                                                                       "512GB"]),
                   "ram": A("RAM", ["2GB", "3GB", "4GB", "6GB", "8GB", "12GB"]), "colour": COLOUR, **_E},
            aliases=["phone", "android phone", "iphone"]),
        tpl("Feature phone", "phones", tracking="serial", asset="feature-phone",
            attrs={"model": A("Model", []), "sims": A("SIM", ["Single SIM", "Dual SIM"]), **_E},
            aliases=["button phone", "kabudula", "basic phone"]),
        tpl("Tablet", "computers", tracking="serial", asset="tablet",
            attrs={"model": A("Model", []), "storage": A("Storage", ["32GB", "64GB", "128GB", "256GB"]),
                   "connectivity": A("Connectivity", ["Wi-Fi", "Wi-Fi + SIM"]), **_E}),
        tpl("Laptop", "computers", tracking="serial", asset="laptop",
            attrs={"model": A("Model", []), "cpu": A("Processor", ["Celeron", "Core i3", "Core i5", "Core i7",
                                                                  "Ryzen 3", "Ryzen 5", "Ryzen 7", "Apple M1",
                                                                  "Apple M2"]),
                   "ram": A("RAM", ["4GB", "8GB", "16GB", "32GB"]), "storage": A("Storage", ["128GB SSD",
                   "256GB SSD", "512GB SSD", "1TB SSD", "500GB HDD", "1TB HDD"]), **_E}),
        tpl("Desktop computer", "computers", tracking="serial", asset="desktop-computer", attrs=_E),
        tpl("Monitor", "computers", tracking="serial", asset="desktop-computer",
            attrs={"size": A("Size", ['19"', '22"', '24"', '27"']), **_E}),
        tpl("Printer", "computers", tracking="serial", asset="printing",
            attrs={"type": A("Type", ["Inkjet", "Ink tank", "Laser mono", "Laser colour", "All-in-one"]), **_E}),
        tpl("Television", "tv-audio", tracking="serial", asset="television",
            attrs={"size": A("Screen size", ['24"', '32"', '40"', '43"', '50"', '55"', '65"', '75"']),
                   "type": A("Type", ["LED", "Smart TV", "Android TV", "QLED", "OLED"]), **_E},
            aliases=["tv", "smart tv"]),
        tpl("Decoder", "tv-audio", tracking="serial", asset="router", aliases=["dstv decoder", "gotv", "azam",
                                                                              "set top box"]),
        tpl("Speaker", "tv-audio", asset="speaker", attrs={"type": A("Type", ["Bluetooth", "Home theatre",
            "Sub-woofer system", "Party / trolley", "PA"]), **_E}),
        tpl("Radio", "tv-audio", asset="speaker", attrs={"power": A("Power", ["Battery", "Solar", "Mains", "Rechargeable"])}),
        tpl("Headphones", "phone-accessories", asset="headphones", attrs=_E),
        tpl("Earphones", "phone-accessories", asset="earphones", attrs={"type": A("Type", ["Wired 3.5 mm",
            "Type-C", "Wireless earbuds"]), **_E}, aliases=["earbuds", "handsfree"]),
        tpl("Phone charger", "phone-accessories", asset="charger", attrs={"port": A("Port", ["Micro USB", "Type-C",
            "Lightning", "USB-A"]), "power": A("Power", ["5W", "10W", "18W", "20W", "25W", "33W", "45W", "65W"]),
            **_E}, aliases=["charger", "adapter"]),
        tpl("USB cable", "phone-accessories", asset="cable", attrs={"type": A("Type", ["Micro USB", "Type-C",
            "Lightning", "Type-C to Type-C"]), "length": A("Length", ["1 m", "2 m", "3 m"])},
            units=[PIECE, PACKET], aliases=["data cable", "charging cable"]),
        tpl("Power bank", "phone-accessories", asset="power-bank", attrs={"capacity": A("Capacity",
            ["5000 mAh", "10000 mAh", "20000 mAh", "30000 mAh"]), **_E}),
        tpl("Phone battery", "phone-accessories", asset="battery", attrs={"model": A("Fits model", []), **_E}),
        tpl("Phone case / cover", "phone-accessories", asset="phone-case", attrs={"model": A("Fits model", []),
            "colour": COLOUR}, aliases=["back cover", "pouch"]),
        tpl("Screen protector", "phone-accessories", asset="screen-protector", attrs={"model": A("Fits model", []),
            "type": A("Type", ["Tempered glass", "Privacy", "Ceramic", "Hydrogel"])}, aliases=["glass protector"]),
        tpl("Memory card", "phone-accessories", asset="memory-card", attrs={"capacity": A("Capacity", ["8GB",
            "16GB", "32GB", "64GB", "128GB", "256GB"])}, aliases=["sd card", "micro sd"]),
        tpl("Flash disk", "phone-accessories", asset="memory-card", attrs={"capacity": A("Capacity", ["8GB", "16GB",
            "32GB", "64GB", "128GB"])}, aliases=["usb stick", "flash drive"]),
        tpl("Smartwatch / band", "phone-accessories", asset="smartwatch", attrs=_E),
        tpl("Router / MiFi", "phone-accessories", asset="router", tracking="serial", attrs=_E,
            aliases=["mifi", "wifi router", "modem"]),
        tpl("SIM card / airtime", "phone-accessories", asset="mobile-money", units=[PIECE],
            attrs={"network": A("Network", ["Airtel", "TNM"])}, aliases=["airtime", "sim", "talk time", "units"]),
        tpl("Fridge", "home-appliances", tracking="serial", asset="fridge", attrs={"capacity": A("Capacity", [
            "90 L", "130 L", "200 L", "300 L", "400 L"]), "type": A("Type", ["Bar fridge", "Single door",
            "Double door", "Chest freezer", "Upright freezer", "Display cooler"]), **_E}),
        tpl("Microwave", "home-appliances", tracking="serial", asset="fridge", attrs=_E),
        tpl("Electric kettle", "home-appliances", asset="tea", attrs=_E),
        tpl("Iron (clothes)", "home-appliances", asset="repair", attrs=_E),
        tpl("Blender", "home-appliances", asset="cooking-oil", attrs=_E),
        tpl("Electric stove / hot plate", "home-appliances", asset="gas-cylinder",
            attrs={"plates": A("Plates", ["1", "2", "4 + oven"]), **_E}),
        tpl("Fan", "home-appliances", asset="generator", attrs={"type": A("Type", ["Desk", "Standing", "Ceiling",
            "Wall", "Rechargeable"]), **_E}),
        tpl("Washing machine", "home-appliances", tracking="serial", asset="fridge", attrs=_E),
        svc("Phone repair", "electronics-services", asset="repair",
            attrs={"fault": A("Fault", ["Screen", "Charging port", "Battery", "Software / flashing", "Water damage",
                                        "Speaker / mic", "Camera"])}),
        svc("Screen replacement", "electronics-services", asset="screen-protector"),
        svc("Phone unlocking / flashing", "electronics-services", asset="smartphone"),
        svc("Computer repair & servicing", "electronics-services", asset="laptop"),
        svc("Software installation", "electronics-services", asset="laptop"),
        svc("TV & radio repair", "electronics-services", asset="television"),
        svc("Decoder installation", "electronics-services", asset="router"),
    ],
})

# ============================================================== electrical & renewable energy
PACKS.append({
    "DEPARTMENT": dept("energy", "Electrical & renewable energy", "solar-panel", ("solar", "electrical",
                                                                                  "renewable energy")),
    "CATEGORIES": [
        cat("solar", "Solar", "energy", "solar-panel"), cat("batteries-inverters", "Batteries & inverters",
                                                            "energy", "inverter"),
        cat("lighting", "Lighting", "energy", "light-bulb"), cat("electrical-supplies", "Electrical supplies",
                                                                 "energy", "wire"),
        cat("generators-gas", "Generators & gas", "energy", "generator"),
        cat("energy-services", "Installation & services", "energy", "repair"),
    ],
    "BRANDS": [brand(n, ["energy"]) for n in ("Jinko Solar", "Canadian Solar", "Longi", "JA Solar", "Victron",
                                              "Felicity Solar", "Growatt", "Deye", "Must", "Luminous", "Ritar",
                                              "Sunking", "d.light", "Schneider", "ABB", "Legrand", "Clipsal")],
    "TEMPLATES": [
        tpl("Solar panel", "solar", asset="solar-panel", tracking="quantity",
            attrs={"power": WATTAGE, "type": A("Type", ["Monocrystalline", "Polycrystalline", "Bifacial"]),
                   "voltage": A("System", ["12V", "24V"]), "warranty": WARRANTY}, aliases=["pv panel", "solar module"]),
        tpl("Solar charge controller", "solar", asset="inverter", attrs={"type": A("Type", ["PWM", "MPPT"]),
            "current": A("Rating", ["10A", "20A", "30A", "40A", "60A", "80A", "100A"]), "voltage": VOLTAGE}),
        tpl("Solar home system kit", "solar", asset="solar-lantern", units=[SET], aliases=["solar kit"]),
        tpl("Solar lantern", "solar", asset="solar-lantern"),
        tpl("Solar water pump", "solar", asset="solar-panel", attrs={"power": WATTAGE}),
        tpl("Solar street light", "solar", asset="light-bulb", attrs={"power": WATTAGE}),
        tpl("Solar geyser", "solar", asset="solar-panel", attrs={"capacity": A("Capacity", ["100 L", "150 L",
            "200 L", "300 L"])}),
        tpl("Solar mounting kit / brackets", "solar", asset="steel-bar", units=[SET]),
        tpl("Inverter", "batteries-inverters", asset="inverter", tracking="serial",
            attrs={"power": A("Rating", ["500VA", "1kVA", "1.5kVA", "3kVA", "5kVA", "8kVA", "10kVA"]),
                   "type": A("Type", ["Pure sine wave", "Modified sine", "Hybrid", "Off-grid", "Grid-tie"]),
                   "voltage": VOLTAGE, "warranty": WARRANTY}),
        tpl("Deep-cycle battery", "batteries-inverters", asset="solar-battery",
            attrs={"type": A("Type", ["Gel", "AGM", "Lithium (LiFePO4)", "Flooded / lead acid", "Tubular"]),
                   "capacity": A("Capacity", ["7Ah", "18Ah", "40Ah", "100Ah", "150Ah", "200Ah", "250Ah"]),
                   "voltage": VOLTAGE, "warranty": WARRANTY}, aliases=["solar battery", "lithium battery"]),
        tpl("UPS", "batteries-inverters", asset="inverter", attrs={"power": A("Rating", ["650VA", "1kVA", "2kVA"])}),
        tpl("Dry cell batteries", "batteries-inverters", asset="battery", units=[PIECE, PACKET],
            attrs={"size": A("Size", ["AA", "AAA", "C", "D", "9V", "Button cell"])}, aliases=["torch batteries"]),
        tpl("LED bulb", "lighting", asset="light-bulb", units=[PIECE, BOX], attrs={"power": A("Power", ["5W", "7W",
            "9W", "12W", "15W", "20W"]), "base": A("Base", ["B22 (pin)", "E27 (screw)", "E14"]),
            "voltage": A("Voltage", ["12V DC", "220-240V AC"])}),
        tpl("Tube light / batten", "lighting", asset="light-bulb", attrs={"length": A("Length", ["2 ft", "4 ft", "5 ft"])}),
        tpl("Floodlight", "lighting", asset="light-bulb", attrs={"power": A("Power", ["10W", "20W", "50W", "100W",
                                                                                         "200W"])}),
        tpl("Torch / headlamp", "lighting", asset="solar-lantern", aliases=["flashlight"]),
        tpl("Electric cable", "electrical-supplies", asset="wire", units=[METRE, ROLL],
            attrs={"size": A("Size", ["1.0 mm²", "1.5 mm²", "2.5 mm²", "4 mm²", "6 mm²", "10 mm²", "16 mm²"]),
                   "type": A("Type", ["Single core", "Twin & earth", "Flex", "Armoured", "Solar DC cable"]),
                   "colour": COLOUR}, aliases=["wire", "flex"]),
        tpl("Switch", "electrical-supplies", asset="adapter", attrs={"type": A("Type", ["1 gang", "2 gang",
            "3 gang", "2-way", "Isolator"])}),
        tpl("Socket outlet", "electrical-supplies", asset="adapter", attrs={"type": A("Type", ["Single", "Double",
            "With USB"])}),
        tpl("Extension / multi-plug", "electrical-supplies", asset="adapter", attrs={"ways": A("Ways", ["2", "3",
            "4", "6"]), "length": A("Cable", ["1.5 m", "3 m", "5 m"])}),
        tpl("Plug top", "electrical-supplies", asset="adapter", units=[PIECE, BOX]),
        tpl("Circuit breaker", "electrical-supplies", asset="part-fuse", attrs={"rating": A("Rating", ["6A", "10A",
            "16A", "20A", "32A", "40A", "63A"]), "type": A("Type", ["MCB", "RCD / earth leakage", "DC breaker"])}),
        tpl("Distribution board", "electrical-supplies", asset="part-fuse", attrs={"ways": A("Ways", ["4", "8", "12",
                                                                                                   "16"])}),
        tpl("Conduit pipe", "electrical-supplies", asset="pipe", units=[U("length"), PIECE],
            attrs={"size": A("Size", ["20 mm", "25 mm"])}),
        tpl("Insulation tape", "electrical-supplies", asset="wire", units=[ROLL, PACKET]),
        tpl("Prepaid electricity meter", "electrical-supplies", asset="inverter", tracking="serial"),
        tpl("Generator", "generators-gas", asset="generator", tracking="serial",
            attrs={"power": A("Rating", ["0.8 kVA", "2.5 kVA", "3.5 kVA", "5 kVA", "7.5 kVA", "10 kVA", "20 kVA"]),
                   "fuel": A("Fuel", ["Petrol", "Diesel"]), **_E}),
        tpl("LPG gas refill", "generators-gas", asset="gas-cylinder", units=[KG, PIECE],
            attrs={"size": A("Cylinder", ["3 kg", "6 kg", "9 kg", "14 kg", "19 kg", "48 kg"])},
            aliases=["gas refill", "cooking gas"]),
        tpl("Gas cylinder (with gas)", "generators-gas", asset="gas-cylinder", attrs={"size": A("Cylinder",
            ["3 kg", "6 kg", "9 kg", "14 kg", "19 kg", "48 kg"])}),
        tpl("Gas stove / burner", "generators-gas", asset="gas-cylinder"),
        tpl("Charcoal", "generators-gas", asset="flour-bag", units=[BAG, U("tin")], aliases=["makala"]),
        tpl("Paraffin", "generators-gas", asset="fuel-pump", units=[LITRE, BOTTLE], aliases=["kerosene"]),
        svc("Solar installation", "energy-services", asset="solar-panel"),
        svc("House wiring", "energy-services", asset="wire"),
        svc("Electrical fault repair", "energy-services", asset="repair"),
        svc("Solar system maintenance", "energy-services", asset="solar-panel"),
        svc("Battery charging", "energy-services", unit="piece", asset="battery", aliases=["phone charging"]),
    ],
})

# ============================================================== drinks / liquor
PACKS.append({
    "DEPARTMENT": dept("drinks", "Drinks & liquor", "beer-bottle", ("bar", "bottle store", "liquor", "drinks")),
    "CATEGORIES": [
        cat("beer", "Beer & cider", "drinks", "beer-bottle"), cat("spirits", "Spirits", "drinks", "spirit-bottle"),
        cat("wine", "Wine", "drinks", "wine-bottle"), cat("soft-drinks", "Soft drinks & water", "drinks", "soft-drink"),
        cat("traditional-beer", "Traditional / opaque beer", "drinks", "crate"),
    ],
    "BRANDS": [brand(n, ["drinks"]) for n in (
        "Carlsberg", "Kuche Kuche", "Castle", "Castle Lite", "Heineken", "Windhoek", "Hunter's", "Savanna",
        "Smirnoff", "Jack Daniel's", "Johnnie Walker", "Jameson", "Gordon's", "Malawi Gin", "Captain Morgan",
        "Amarula", "Coca-Cola", "Fanta", "Sprite", "Pepsi", "Chibuku", "Red Bull", "Sobo", "Mirinda")],
    "TEMPLATES": [
        tpl("Lager beer", "beer", asset="beer-bottle", units=[U("bottle"), U("can"), U("crate", of="bottle"),
            U("case", of="can")], attrs={"size": A("Size", ["330 ml", "340 ml", "375 ml", "440 ml", "500 ml",
                                                           "660 ml", "750 ml"]),
                                         "pack": A("Pack", ["Returnable bottle", "Non-returnable", "Can"])},
            aliases=["beer", "lager"]),
        tpl("Cider", "beer", asset="beer-bottle", units=[U("bottle"), U("can"), U("case", of="bottle")],
            attrs={"size": A("Size", ["330 ml", "440 ml", "500 ml"])}),
        tpl("Spirit (bottle)", "spirits", asset="spirit-bottle", units=[U("bottle"), U("tot", "Tot (measured)"),
            U("case", of="bottle")], tracking="measured",
            attrs={"type": A("Type", ["Gin", "Vodka", "Whisky", "Brandy", "Rum", "Cane", "Liqueur", "Tequila"]),
                   "size": A("Size", ["200 ml", "375 ml", "750 ml", "1 litre"])}, aliases=["whisky", "gin", "vodka"]),
        tpl("Spirit sachet", "spirits", asset="sachet", units=[PIECE, U("carton", of="piece")],
            attrs={"type": A("Type", ["Gin", "Vodka", "Cane"])}, aliases=["satchet", "jilijili"]),
        tpl("Wine", "wine", asset="wine-bottle", units=[U("bottle"), U("glass", "Glass (measured)"),
            U("case", of="bottle")], attrs={"type": A("Type", ["Red", "White", "Rosé", "Sweet", "Sparkling"]),
                                            "size": A("Size", ["750 ml", "1.5 litre", "3 litre box", "5 litre box"])}),
        tpl("Soft drink", "soft-drinks", asset="soft-drink", units=[U("bottle"), U("can"), U("crate", of="bottle"),
            U("pack", of="bottle")], attrs={"size": A("Size", ["300 ml", "330 ml", "350 ml", "500 ml", "1 litre",
                                                                "1.5 litres", "2 litres"])},
            aliases=["soda", "coke", "fanta", "minerals"]),
        tpl("Bottled water", "soft-drinks", asset="water-bottle", units=[U("bottle"), U("pack", of="bottle")],
            attrs={"size": A("Size", ["500 ml", "750 ml", "1 litre", "1.5 litres", "5 litres", "18.9 litres"])}),
        tpl("Energy drink", "soft-drinks", asset="beer-can", units=[U("can"), U("pack", of="can")]),
        tpl("Juice / squash", "soft-drinks", asset="soft-drink", units=[U("bottle"), U("carton")],
            attrs={"size": A("Size", ["250 ml", "500 ml", "1 litre", "2 litres"])}, aliases=["sobo", "squash"]),
        tpl("Opaque beer", "traditional-beer", asset="crate", units=[U("carton"), U("litre")],
            attrs={"size": A("Size", ["1 litre", "1.25 litres", "2 litres"])}, aliases=["chibuku", "shake shake"]),
        tpl("Ice", "soft-drinks", asset="water-bottle", units=[BAG, KG]),
    ],
})

# ============================================================== groceries & food
PACKS.append({
    "DEPARTMENT": dept("groceries", "Groceries & food", "flour-bag", ("grocery", "shop", "supermarket", "tuck shop")),
    "CATEGORIES": [
        cat("staples", "Staples (flour, rice, sugar)", "groceries", "flour-bag"),
        cat("cooking", "Cooking oil, salt & spices", "groceries", "cooking-oil"),
        cat("fresh-produce", "Fresh produce", "groceries", "food-tomato"),
        cat("dairy-bakery", "Dairy, eggs & bakery", "groceries", "milk"),
        cat("snacks-sweets", "Snacks & sweets", "groceries", "crate"),
        cat("beverages-hot", "Tea, coffee & breakfast", "groceries", "tea"),
        cat("household", "Household & toiletries", "groceries", "soap"),
        cat("meat-fish", "Meat, chicken & fish", "groceries", "meat-cut"),
    ],
    "BRANDS": [brand(n, ["groceries"]) for n in ("Illovo", "Kapani", "Sunseed", "Mukwano", "Lux", "Geisha",
                                                  "Sunlight", "Omo", "Surf", "Colgate", "Dettol", "Always",
                                                  "Lipton", "Chombe", "Nido", "Lacto", "Dairibord", "Sobo",
                                                  "Tropical", "Nestlé", "Cadbury", "Lays")],
    "TEMPLATES": many("staples", [("Maize flour", al("ufa", "nsima flour", "mgaiwa", "white flour")),
                                  ("Rice", al("mpunga", "kilombero", "faya", asset="food-sheaf-of-rice")),
                                  ("Sugar", al("shuga")), ("Wheat flour", al("baking flour", "self-raising")),
                                  ("Maize (grain)", al("chimanga", asset="food-ear-of-corn")),
                                  ("Beans", al("nyemba", asset="food-beans")), ("Soya pieces", al("soya mince")),
                                  ("Groundnuts", al("mtedza", asset="food-peanuts")), ("Pasta / spaghetti",),
                                  ("Peas / nandolo", al("pigeon peas"))],
                      units=[KG, BAG, PACKET], asset="flour-bag", attrs={"pack": WEIGHT_PACK})
    + many("cooking", [("Cooking oil", al("oil", "mafuta", asset="cooking-oil",
                                          attrs={"pack": A("Pack size", ["250 ml", "500 ml", "1 litre", "2 litres",
                                                                         "5 litres", "20 litres"])})),
                       ("Salt", al("mchere", asset="salt")), ("Spices", al("curry", "royco", asset="salt")),
                       ("Tomato paste / sauce", al(asset="food-tomato")), ("Stock cubes", al(asset="salt")),
                       ("Margarine", al("blue band", "stork", asset="milk"))], units=[PIECE, PACKET, BOX])
    + many("fresh-produce", [("Tomatoes", al("matimati", asset="food-tomato")),
                             ("Onions", al("anyezi", asset="food-onion")),
                             ("Irish potatoes", al("mbatata", asset="food-potato")),
                             ("Sweet potatoes", al(asset="food-potato")),
                             ("Leafy greens", al("rape", "mpiru", "chinese", "bonongwe", asset="food-leafy-green")),
                             ("Cabbage", al(asset="food-leafy-green")), ("Bananas", al(asset="food-banana")),
                             ("Carrots", al(asset="food-carrot")), ("Chillies", al(asset="food-hot-pepper")),
                             ("Fruit (seasonal)", al("mangoes", "oranges", "apples", asset="food-banana"))],
           units=[KG, U("heap", "Heap / mulu"), U("basket"), U("bag")], asset="farm-produce")
    + many("dairy-bakery", [("Fresh milk", al(asset="milk")), ("Chambiko / sour milk", al(asset="milk")),
                            ("Yoghurt", al(asset="milk")), ("Eggs", al("mazira", asset="eggs")),
                            ("Bread", al("loaf", asset="bread")), ("Buns / scones", al(asset="bread")),
                            ("Powdered milk", al("nido", asset="milk")), ("Butter / cheese", al(asset="milk"))],
           units=[PIECE, U("tray", of="piece"), PACKET])
    + many("snacks-sweets", ["Biscuits", "Crisps / chips", "Sweets", "Chewing gum", "Popcorn", "Chocolate",
                             "Peanut butter", "Jam"], units=[PIECE, PACKET, BOX], asset="crate")
    + many("beverages-hot", [("Tea", al("tea leaves", "teabags", asset="tea")), ("Coffee", al(asset="tea")),
                             ("Cocoa / drinking chocolate", al(asset="tea")), ("Breakfast cereal / oats", al(asset="flour-bag")),
                             ("Likuni phala / porridge flour", al("phala", asset="flour-bag"))], units=[PIECE, PACKET, BOX])
    + many("household", [("Bar soap", al("washing soap", asset="soap")), ("Bath soap", al(asset="soap")),
                         ("Washing powder", al("omo", "surf", asset="soap")), ("Dishwashing liquid", al(asset="cleaning")),
                         ("Toothpaste", al(asset="cream-tube")), ("Toothbrush", al(asset="cream-tube")),
                         ("Toilet paper", al("tissue", asset="soap")), ("Sanitary pads", al(asset="first-aid")),
                         ("Disposable nappies", al("diapers", asset="first-aid")), ("Matches", al(asset="soap")),
                         ("Candles", al(asset="light-bulb")), ("Petroleum jelly", al("vaseline", asset="cream-tube")),
                         ("Insecticide spray", al("doom", "raid", asset="cleaning")),
                         ("Mosquito coil", al(asset="cleaning")), ("Plastic bags / carrier bags", al(asset="handbag"))],
           units=[PIECE, PACKET, BOX, U("carton", of="piece")])
    + many("meat-fish", [("Chicken (whole)", al("broiler", "nkhuku", asset="food-chicken")),
                         ("Chicken pieces", al(asset="food-chicken")), ("Beef", al("ng'ombe", asset="meat-cut")),
                         ("Goat meat", al("mbuzi", asset="food-goat")), ("Pork", al("nkhumba", asset="food-pig")),
                         ("Sausages / boerewors", al(asset="sausage")), ("Fresh fish", al("chambo", asset="fish")),
                         ("Dried fish", al("usipa", "kapenta", "matemba", asset="fish")),
                         ("Offal / matumbo", al("tripe", asset="meat-cut"))],
           units=[KG, PIECE, U("heap", "Heap / mulu")], tracking="measured"),
})

# ============================================================== butchery
PACKS.append({
    "DEPARTMENT": dept("butchery", "Butchery", "meat-cut", ("butcher", "meat shop")),
    "CATEGORIES": [cat("butchery-cuts", "Meat cuts", "butchery", "meat-cut"),
                   cat("butchery-processed", "Processed & mince", "butchery", "sausage"),
                   cat("butchery-live", "Live animals", "butchery", "food-cow")],
    "BRANDS": [],
    "TEMPLATES": many("butchery-cuts", [("Beef (with bone)",), ("Beef (steak / fillet)",), ("Beef ribs",),
                                        ("Goat meat",), ("Pork chops",), ("Pork belly",), ("Lamb / mutton",),
                                        ("Chicken (whole)", al(asset="food-chicken")),
                                        ("Chicken pieces", al(asset="food-chicken")), ("Liver",), ("Offal / matumbo",),
                                        ("Trotters / feet",), ("Bones (soup)",)],
                      units=[KG], tracking="measured", asset="meat-cut")
    + many("butchery-processed", ["Mince", "Sausages / boerewors", "Russians", "Polony", "Biltong"],
           units=[KG, PACKET], tracking="measured", asset="sausage")
    + many("butchery-live", [("Live chicken", al(asset="food-rooster")), ("Live goat", al(asset="food-goat")),
                             ("Live pig", al(asset="food-pig")), ("Cattle", al(asset="food-cow"))], tracking="serial"),
})

# ============================================================== cosmetics, hair & beauty
PACKS.append({
    "DEPARTMENT": dept("beauty", "Cosmetics, hair & beauty", "perfume", ("cosmetics", "salon", "beauty", "barber")),
    "CATEGORIES": [cat("skin-care", "Skin & body care", "beauty", "cream-tube"),
                   cat("hair-products", "Hair products & extensions", "beauty", "haircut"),
                   cat("makeup-fragrance", "Make-up & fragrance", "beauty", "perfume"),
                   cat("beauty-services", "Salon & barber services", "beauty", "haircut")],
    "BRANDS": [brand(n, ["beauty"]) for n in ("Nivea", "Vaseline", "Dove", "Fair & Lovely", "Clere", "Black Opal",
                                              "Darling", "Sleek", "Dark & Lovely", "Pink", "Shea Butter", "Ambi")],
    "TEMPLATES": many("skin-care", ["Body lotion", "Petroleum jelly", "Face cream", "Body oil", "Deodorant / roll-on",
                                    "Sunscreen", "Shea butter", "Shower gel"], asset="cream-tube",
                      attrs={"size": A("Size", ["50 ml", "100 ml", "200 ml", "400 ml", "500 ml"])})
    + many("hair-products", [("Braids / attachments", al("darling", "braiding hair")), ("Weave / wig",),
                             ("Relaxer",), ("Hair food / cream",), ("Shampoo",), ("Conditioner",), ("Hair gel",),
                             ("Hair dye",), ("Combs & brushes",), ("Hair clips & bands",)],
           asset="haircut", attrs={"colour": A("Colour / shade", ["1", "1B", "2", "4", "27", "30", "33", "99J",
                                                                 "Blonde", "Burgundy"])})
    + many("makeup-fragrance", ["Perfume", "Body spray", "Lipstick", "Lip gloss", "Foundation", "Powder",
                                "Eyeliner / mascara", "Nail polish", "False nails", "Eyelashes"], asset="perfume")
    + [svc(n, "beauty-services", asset="haircut") for n in (
        "Haircut (men)", "Haircut (kids)", "Shave / beard trim", "Braiding", "Weave installation", "Relaxing",
        "Hair washing & blow dry", "Dreadlocks", "Manicure", "Pedicure", "Nail fixing", "Make-up application",
        "Massage", "Facial")],
})

# ============================================================== baking, restaurants & food business
PACKS.append({
    "DEPARTMENT": dept("food-service", "Restaurants, takeaways & baking", "bread",
                       ("restaurant", "takeaway", "bakery", "cakes", "catering", "food")),
    "CATEGORIES": [cat("meals", "Meals", "food-service", "bread"), cat("fast-food", "Fast food & snacks",
                                                                       "food-service", "bread"),
                   cat("cakes", "Cakes & baked goods", "food-service", "bread"),
                   cat("baking-supplies", "Baking supplies", "food-service", "flour-bag"),
                   cat("catering", "Catering & events", "food-service", "consultancy")],
    "BRANDS": [],
    "TEMPLATES": many("meals", ["Nsima with beef", "Nsima with chicken", "Nsima with fish", "Nsima with beans",
                                "Rice with chicken", "Rice with beef", "Chips & chicken", "Breakfast plate",
                                "Vegetable side", "Soup"], units=[U("plate")], asset="bread", tracking="none")
    + many("fast-food", ["Chips (fries)", "Burger", "Hot dog", "Pizza", "Samosa", "Mandasi / doughnut", "Chapati",
                         "Sandwich", "Grilled meat (nyama choma)", "Egg roll", "Kebab / sosaties"],
           units=[PIECE, U("portion")], asset="bread", tracking="none")
    + many("cakes", [("Birthday cake", al(attrs={"size": A("Size", ["0.5 kg", "1 kg", "2 kg", "3 kg"]),
                                                 "flavour": A("Flavour", ["Vanilla", "Chocolate", "Red velvet",
                                                                          "Fruit", "Black forest"])})),
                     ("Wedding cake",), ("Cupcakes",), ("Bread loaf",), ("Scones / buns",), ("Cookies",),
                     ("Doughnuts",), ("Meat pies",)], units=[PIECE, U("dozen", of="piece")], asset="bread")
    + many("baking-supplies", ["Baking flour", "Baking powder", "Yeast", "Icing sugar", "Food colouring",
                               "Vanilla essence", "Cake boards & boxes", "Fondant", "Baking tins"],
           units=[PIECE, PACKET, KG], asset="flour-bag")
    + [svc(n, "catering", asset="consultancy", unit=u) for n, u in (
        ("Catering (per head)", "person"), ("Event catering package", "job"), ("Outside catering", "job"),
        ("Cake decorating", "job"), ("Food delivery", "job"))],
})

# ============================================================== cleaning
PACKS.append({
    "DEPARTMENT": dept("cleaning", "Cleaning supplies & services", "cleaning", ("cleaning", "detergents", "janitorial")),
    "CATEGORIES": [cat("cleaning-chemicals", "Detergents & chemicals", "cleaning", "cleaning"),
                   cat("cleaning-tools", "Mops, brooms & tools", "cleaning", "cleaning"),
                   cat("cleaning-services", "Cleaning services", "cleaning", "cleaning")],
    "BRANDS": [brand(n, ["cleaning"]) for n in ("Jik", "Handy Andy", "Harpic", "Dettol", "Domestos", "Sunlight")],
    "TEMPLATES": many("cleaning-chemicals", ["Bleach", "Dishwashing liquid", "Multi-purpose cleaner",
                                             "Toilet cleaner", "Floor polish", "Disinfectant", "Hand sanitiser",
                                             "Liquid hand soap", "Window cleaner", "Air freshener", "Washing powder"],
                      units=[BOTTLE, LITRE, U("carton", of="bottle")], asset="cleaning",
                      attrs={"size": A("Size", ["500 ml", "750 ml", "1 litre", "2 litres", "5 litres", "20 litres"])})
    + many("cleaning-tools", ["Mop", "Broom", "Bucket", "Scrubbing brush", "Squeegee", "Dustbin", "Bin liners",
                              "Gloves", "Dust pan", "Sponges & scourers", "Cleaning cloths"],
           units=[PIECE, PACKET], asset="cleaning")
    + [svc(n, "cleaning-services", asset="cleaning") for n in ("House cleaning", "Office cleaning",
                                                                "Carpet cleaning", "Laundry (per kg)", "Dry cleaning",
                                                                "Fumigation", "Car wash")],
})

# ============================================================== furniture
PACKS.append({
    "DEPARTMENT": dept("furniture", "Furniture", "timber", ("furniture", "carpentry")),
    "CATEGORIES": [cat("home-furniture", "Home furniture", "furniture", "timber"),
                   cat("office-furniture", "Office & school furniture", "furniture", "timber"),
                   cat("furniture-services", "Carpentry & upholstery", "furniture", "repair")],
    "BRANDS": [],
    "TEMPLATES": many("home-furniture", ["Bed (frame)", "Mattress", "Sofa set", "Dining set", "Coffee table",
                                         "Wardrobe", "Kitchen cupboard", "TV stand", "Plastic chair",
                                         "Plastic table", "Shoe rack"], asset="timber",
                      attrs={"size": A("Size", ["Single", "3/4", "Double", "Queen", "King"]),
                             "material": A("Material", ["Wood", "Metal", "Plastic", "Foam", "Leather", "Fabric"])})
    + many("office-furniture", ["Office desk", "Office chair", "School desk", "Filing cabinet", "Bookshelf",
                                "Reception counter"], asset="timber")
    + [svc(n, "furniture-services", asset="repair") for n in ("Furniture making (custom)", "Upholstery",
                                                               "Furniture repair", "Varnishing")],
})

# ============================================================== gym & sport
PACKS.append({
    "DEPARTMENT": dept("fitness", "Gym & fitness", "dumbbell", ("gym", "fitness", "sport")),
    "CATEGORIES": [cat("memberships", "Memberships & classes", "fitness", "membership-card"),
                   cat("gym-equipment", "Gym equipment", "fitness", "dumbbell"),
                   cat("supplements", "Supplements & drinks", "fitness", "water-bottle")],
    "BRANDS": [],
    "TEMPLATES": [svc(n, "memberships", unit=u, asset="membership-card") for n, u in (
        ("Gym membership (monthly)", "month"), ("Gym membership (quarterly)", "quarter"),
        ("Gym membership (annual)", "year"), ("Day pass", "day"), ("Personal training session", "session"),
        ("Aerobics / group class", "session"), ("Registration fee", "job"))]
    + many("gym-equipment", ["Dumbbells", "Kettlebell", "Weight plates", "Barbell", "Skipping rope",
                             "Resistance bands", "Yoga mat", "Treadmill", "Exercise bike", "Bench"],
           asset="dumbbell", attrs={"weight": A("Weight", ["2 kg", "5 kg", "10 kg", "20 kg"])})
    + many("supplements", ["Protein powder", "Energy drink", "Water", "Electrolyte drink"],
           units=[PIECE, U("tub"), BOTTLE], asset="water-bottle"),
})
