"""Generic catalogue additions to existing departments (owner brief, 2026-12-18).

Merged into the department packs by `catalog.seed._packs`. Same rules as every pack
(`catalog/data/base.py`): suggestions only, never prices, stock, barcodes or invented
branded models. Pack sizes and types are offered as attributes the merchant picks.
"""
from __future__ import annotations

from .base import BAG, BOTTLE, BOX, CARTON, KG, LITRE, METRE, PACKET, PAIR, PIECE, ROLL, SET, TIN, A, U, cat, tpl

PACK = A("Pack size", [])

EXTRA_CATEGORIES: dict[str, list[dict]] = {
    "farming": [cat("irrigation", "Irrigation", "farming", asset="food-potable-water", aliases=("watering", "drip", "sprinkler"))],
}

EXTRA_TEMPLATES: dict[str, list[dict]] = {
    "groceries": [
        tpl("Canned fish", "staples", asset="fish", units=[TIN, CARTON], attrs={"type": A("Type", ["Pilchards", "Sardines", "Tuna",
                                                                                     "Mackerel"])}),
        tpl("Canned beans", "staples", asset="food-beans", units=[TIN, CARTON], attrs={"type": A("Type", ["Baked beans", "Kidney beans",
                                                                                      "Mixed beans"])}),
        tpl("Canned vegetables", "staples", asset="food-carrot", units=[TIN, CARTON], aliases=["canned food", "tinned food"]),
        tpl("Instant noodles", "staples", asset="flour-bag", units=[PACKET, CARTON], aliases=["noodles"]),
        tpl("Long-life milk (UHT)", "dairy-bakery", asset="milk", units=[U("carton"), U("pack", of="carton")],
            attrs={"pack": A("Size", ["250 ml", "500 ml", "1 litre"])}),
        tpl("Baking powder", "cooking", asset="flour-bag", units=[TIN, PACKET]),
        tpl("Yeast", "cooking", asset="flour-bag", units=[PACKET]),
        tpl("Vinegar", "cooking", asset="cooking-oil", units=[BOTTLE]),
        tpl("Tomato sauce / ketchup", "cooking", asset="food-tomato", units=[BOTTLE], aliases=["ketchup"]),
        tpl("Mayonnaise", "cooking", asset="cooking-oil", units=[BOTTLE]),
        tpl("Custard powder", "cooking", asset="flour-bag", units=[TIN, PACKET]),
        tpl("Soup powder", "cooking", asset="salt", units=[PACKET]),
        tpl("Rice (loose, per kg)", "staples", asset="food-sheaf-of-rice", units=[KG], aliases=["loose rice"]),
        tpl("Sugar (loose, per kg)", "staples", asset="flour-bag", units=[KG], aliases=["loose sugar"]),
    ],
    "drinks": [
        tpl("Malt drink", "soft-drinks", asset="soft-drink", units=[BOTTLE, U("can"), U("crate", of="bottle")]),
        tpl("Flavoured milk drink", "soft-drinks", asset="milk", units=[BOTTLE, U("pack", of="bottle")]),
        tpl("Sports drink", "soft-drinks", asset="water-bottle", units=[BOTTLE]),
        tpl("Soda water / tonic", "soft-drinks", asset="soft-drink", units=[BOTTLE, U("can")]),
        tpl("Maheu / mahewu", "soft-drinks", asset="soft-drink", units=[BOTTLE, U("carton")], aliases=["thobwa", "maheu"]),
        tpl("Fruit juice (carton)", "soft-drinks", asset="soft-drink", units=[U("carton"), U("pack", of="carton")],
            attrs={"pack": A("Size", ["200 ml", "500 ml", "1 litre", "2 litres"])}),
        tpl("Squash concentrate", "soft-drinks", asset="soft-drink", units=[BOTTLE], attrs={"pack": A("Size", ["1 litre", "2 litres",
                                                                                        "5 litres"])}),
    ],
    "cleaning": [
        tpl("Toilet brush", "cleaning-tools", asset="cleaning"),
        tpl("Steel wool", "cleaning-tools", asset="cleaning", units=[PIECE, PACKET]),
        tpl("Fabric softener", "cleaning-chemicals", asset="soap", units=[BOTTLE]),
        tpl("Stain remover", "cleaning-chemicals", asset="soap", units=[BOTTLE]),
        tpl("Drain cleaner", "cleaning-chemicals", asset="cleaning", units=[BOTTLE]),
        tpl("Laundry bar soap", "cleaning-chemicals", asset="soap", units=[PIECE, BOX], aliases=["washing bar"]),
        tpl("Mop bucket", "cleaning-tools", asset="cleaning"),
        tpl("Feather duster", "cleaning-tools", asset="cleaning"),
    ],
    "electronics": [
        tpl("HDMI cable", "tv-audio", asset="cable", attrs={"length": A("Length", ["1.5 m", "3 m", "5 m", "10 m"])}),
        tpl("TV wall bracket", "tv-audio", asset="television", attrs={"size": A("TV size", ['14–42"', '26–55"', '32–70"'])}),
        tpl("Satellite dish & LNB", "tv-audio", asset="television", units=[SET, PIECE]),
        tpl("Remote control", "tv-audio", asset="television"),
        tpl("TV antenna / aerial", "tv-audio", asset="television"),
        tpl("Wireless earbuds", "phone-accessories", asset="earphones", tracking="quantity"),
        tpl("Car phone charger", "phone-accessories", asset="charger"),
        tpl("OTG / USB adapter", "phone-accessories", asset="adapter"),
        tpl("Computer mouse", "computers", asset="desktop-computer"),
        tpl("Keyboard", "computers", asset="desktop-computer"),
        tpl("External hard drive", "computers", asset="memory-card", tracking="serial",
            attrs={"capacity": A("Capacity", ["500GB", "1TB", "2TB", "4TB"])}),
        tpl("Laptop charger", "computers", asset="charger"),
        tpl("Laptop bag", "computers", asset="handbag"),
    ],
    "hardware": [
        tpl("Silicone sealant", "fasteners", asset="pipe", units=[PIECE, BOX]),
        tpl("Sandpaper", "tools", asset="hammer", units=[U("sheet"), PACKET], attrs={"grit": A("Grit", ["60", "80", "120", "180",
                                                                                         "240", "400"])}),
        tpl("Hacksaw & blades", "tools", asset="hammer", units=[PIECE, PACKET]),
        tpl("Barbed wire", "steel-timber", asset="wire", units=[ROLL]),
        tpl("Chain-link fencing", "steel-timber", asset="wire", units=[ROLL, METRE]),
        tpl("Masonry nails", "fasteners", asset="nails", units=[KG, BOX]),
        tpl("Cable ties", "fasteners", asset="wire", units=[PACKET]),
        tpl("Damp-proof membrane / plastic", "cement-blocks", asset="roofing-sheet", units=[ROLL, METRE], aliases=["dpc", "dpm"]),
        tpl("Ladder", "tools", asset="timber"),
        tpl("Chisel", "tools", asset="hammer"),
    ],
    "farming": [
        tpl("Urea fertiliser", "fertiliser", asset="food-seedling", units=[BAG, KG], attrs={"pack": A("Bag", ["5 kg", "10 kg", "25 kg",
                                                                                       "50 kg"])}),
        tpl("CAN fertiliser (calcium ammonium nitrate)", "fertiliser", asset="food-seedling", units=[BAG, KG],
            attrs={"pack": A("Bag", ["5 kg", "10 kg", "25 kg", "50 kg"])}),
        tpl("NPK basal fertiliser (23:21:0+4S)", "fertiliser", asset="food-seedling", units=[BAG, KG], aliases=["23 21 0", "chitowe"],
            attrs={"pack": A("Bag", ["5 kg", "10 kg", "25 kg", "50 kg"])}),
        tpl("D Compound fertiliser", "fertiliser", asset="food-seedling", units=[BAG, KG],
            attrs={"pack": A("Bag", ["5 kg", "10 kg", "25 kg", "50 kg"])}),
        tpl("Organic manure / compost", "fertiliser", asset="food-seedling", units=[BAG, KG]),
        tpl("Sprinkler", "irrigation", asset="food-potable-water"),
        tpl("Lay-flat irrigation hose", "irrigation", asset="pipe", units=[ROLL, METRE]),
        tpl("Garden hose pipe", "irrigation", asset="pipe", units=[ROLL, METRE]),
        tpl("Drip tape", "irrigation", asset="pipe", units=[ROLL, METRE]),
        tpl("Sickle", "farm-tools", asset="food-sheaf-of-rice"),
        tpl("Rake", "farm-tools", asset="food-tractor"),
        tpl("Pruning shears", "farm-tools", asset="food-herb"),
        tpl("Mineral / salt lick", "animal-feed-vet", asset="salt", units=[PIECE, KG]),
    ],
    "beauty": [
        tpl("Mouthwash", "skin-care", asset="syrup", units=[BOTTLE]),
        tpl("Razor blades", "skin-care", asset="haircut", units=[PIECE, PACKET]),
        tpl("Shaving cream / gel", "skin-care", asset="cream-tube"),
        tpl("Cotton wool", "skin-care", asset="first-aid", units=[PACKET]),
        tpl("Baby oil", "skin-care", asset="cream-tube", units=[BOTTLE]),
        tpl("Hair oil", "hair-products", asset="cream-tube", units=[BOTTLE]),
        tpl("Face wash", "skin-care", asset="cream-tube"),
        tpl("Nail polish remover", "makeup-fragrance", asset="perfume", units=[BOTTLE]),
    ],
    "auto-parts": [
        tpl("Car polish / wax", "body-accessories", asset="car-wash"),
        tpl("Car air freshener", "body-accessories", asset="car"),
        tpl("Jumper cables", "electrical-auto", asset="battery", aliases=["jump leads"]),
        tpl("Tyre inflator / pump", "tyres-wheels", asset="tyre"),
        tpl("Warning triangle", "body-accessories", asset="car"),
        tpl("Vehicle fire extinguisher", "body-accessories", asset="car"),
        tpl("Tow rope / strap", "body-accessories", asset="pickup"),
    ],
    "stationery": [
        tpl("Clipboard", "desk", asset="stationery-file"),
        tpl("Whiteboard", "desk", asset="stationery-marker", attrs={"size": A("Size", ["60 x 45 cm", "90 x 60 cm", "120 x 90 cm"])}),
        tpl("Box file", "desk", asset="stationery-file"),
        tpl("Spring file", "desk", asset="stationery-file"),
        tpl("Push pins / thumbtacks", "desk", asset="stationery-stapler", units=[BOX]),
        tpl("Exam pad", "books-pads", asset="stationery-exercise-book"),
    ],
}
