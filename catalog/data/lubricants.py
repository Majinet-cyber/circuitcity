"""Motor oils, lubricants and automotive fluids.

Generic templates carry the full grade and pack-size lists. Branded templates exist
only for long-standing, well-known product lines, each with the grade it is sold
under; pack sizes stay merchant-chosen because they vary by market.
"""
from .base import A, U, brand, cat, dept, tpl

DEPARTMENT = dept("lubricants", "Motor oils & lubricants", "lube-bottle",
                  ("engine oil", "lubricants", "oil dealer", "oils"))

CATEGORIES = [
    cat("engine-oil", "Engine oil", "lubricants", "lube-container", ("motor oil",)),
    cat("petrol-engine-oil", "Petrol engine oil", "engine-oil", "lube-container"),
    cat("diesel-engine-oil", "Diesel engine oil", "engine-oil", "lube-container"),
    cat("motorcycle-oil", "Motorcycle oil", "engine-oil", "lube-bottle", ("4t oil", "2t oil")),
    cat("transmission-oil", "Gear & transmission oil", "lubricants", "lube-bottle"),
    cat("hydraulic-industrial", "Hydraulic & industrial oil", "lubricants", "lube-drum"),
    cat("car-fluids", "Brake, steering & cooling fluids", "lubricants", "lube-bottle"),
    cat("grease-sprays", "Grease & sprays", "lubricants", "lube-grease"),
]

BRANDS = [brand(n, ["lubricants"], aliases=a) for n, a in (
    ("Castrol", ()), ("Shell", ("shell helix", "shell rimula")), ("TotalEnergies", ("total", "total quartz")),
    ("Mobil", ("mobil 1", "exxonmobil")), ("Caltex", ("chevron", "delo", "havoline")), ("Valvoline", ()),
    ("Motul", ()), ("Liqui Moly", ("liquimoly",)), ("Engen", ()), ("Puma Energy", ("puma oil",)),
    ("Petronas", ("syntium",)), ("WD-40", ("wd40",)), ("Prestone", ()),
)]

VISCOSITY = A("Viscosity grade", ["0W-20", "5W-20", "5W-30", "5W-40", "10W-30", "10W-40", "15W-40", "20W-50",
                                  "SAE 30", "SAE 40", "SAE 50"])
GEAR_GRADE = A("Gear oil grade", ["75W-90", "80W-90", "85W-140", "SAE 90", "SAE 140"])
BASE = A("Base oil", ["Fully synthetic", "Semi-synthetic", "Mineral"], free=False)
PACK = A("Pack size", ["250 ml", "500 ml", "1 litre", "4 litres", "5 litres", "20 litres", "25 litres",
                       "60 litres", "208 litres (drum)"])
SPEC = A("Specification (as printed on the pack)", [])
UNITS = [U("container", "Sealed container"), U("litre", "Litre (measured from bulk)"),
         U("carton", of="container")]
BULK_UNITS = [U("container", "Sealed container"), U("litre", "Litre (measured)"), U("drum")]


def oil(name, category, *, attrs=None, asset="lube-container", aliases=(), brand=None, units=None):
    a = {"pack": PACK}
    a.update(attrs or {})
    return tpl(name, category, attrs=a, units=units or UNITS, asset=asset, aliases=aliases, brand=brand,
               tracking="quantity")


TEMPLATES = [
    # generic engine oils
    oil("Petrol engine oil", "petrol-engine-oil", attrs={"grade": VISCOSITY, "base": BASE, "spec": SPEC},
        aliases=["car oil", "motor oil", "engine oil"]),
    oil("Diesel engine oil", "diesel-engine-oil", attrs={"grade": VISCOSITY, "base": BASE, "spec": SPEC},
        aliases=["diesel oil", "truck oil", "15w40"]),
    oil("Fully synthetic engine oil", "engine-oil", attrs={"grade": VISCOSITY, "spec": SPEC}),
    oil("Semi-synthetic engine oil", "engine-oil", attrs={"grade": VISCOSITY, "spec": SPEC}),
    oil("Mineral engine oil", "engine-oil", attrs={"grade": VISCOSITY, "spec": SPEC}),
    oil("Four-stroke motorcycle oil", "motorcycle-oil", attrs={"grade": A("Viscosity grade", ["10W-30", "10W-40",
        "15W-40", "15W-50", "20W-50", "SAE 40"]), "spec": SPEC}, asset="lube-bottle",
        aliases=["4t oil", "motorbike oil", "kabaza oil"]),
    oil("Two-stroke oil", "motorcycle-oil", attrs={"spec": SPEC}, asset="lube-bottle",
        aliases=["2t oil", "2 stroke oil", "chainsaw oil"]),
    # branded lines (grade = the grade the line is sold under)
    oil("Castrol GTX 20W-50", "petrol-engine-oil", brand="castrol", aliases=["gtx"]),
    oil("Castrol Magnatec 5W-30", "petrol-engine-oil", brand="castrol", aliases=["magnatec"]),
    oil("Castrol EDGE 5W-30", "petrol-engine-oil", brand="castrol", aliases=["castrol edge"]),
    oil("Castrol CRB 15W-40", "diesel-engine-oil", brand="castrol", aliases=["crb"]),
    oil("Shell Helix HX7 10W-40", "petrol-engine-oil", brand="shell", aliases=["helix hx7"]),
    oil("Shell Helix Ultra 5W-40", "petrol-engine-oil", brand="shell", aliases=["helix ultra"]),
    oil("Shell Rimula R4 X 15W-40", "diesel-engine-oil", brand="shell", aliases=["rimula"]),
    oil("Shell Advance 4T AX7 10W-40", "motorcycle-oil", brand="shell", asset="lube-bottle",
        aliases=["shell advance"]),
    oil("Total Quartz 7000 10W-40", "petrol-engine-oil", brand="totalenergies", aliases=["quartz 7000"]),
    oil("Total Quartz 9000 5W-40", "petrol-engine-oil", brand="totalenergies", aliases=["quartz 9000"]),
    oil("Total Rubia TIR 15W-40", "diesel-engine-oil", brand="totalenergies", aliases=["rubia"]),
    oil("Mobil Super 2000 10W-40", "petrol-engine-oil", brand="mobil", aliases=["mobil super"]),
    oil("Mobil 1 5W-30", "petrol-engine-oil", brand="mobil"),
    oil("Mobil Delvac MX 15W-40", "diesel-engine-oil", brand="mobil", aliases=["delvac"]),
    oil("Caltex Delo 400 15W-40", "diesel-engine-oil", brand="caltex", aliases=["delo 400", "delo"]),
    oil("Caltex Havoline 20W-50", "petrol-engine-oil", brand="caltex", aliases=["havoline"]),
    oil("Valvoline MaxLife 10W-40", "petrol-engine-oil", brand="valvoline", aliases=["maxlife"]),
    oil("Motul 7100 4T 10W-40", "motorcycle-oil", brand="motul", asset="lube-bottle", aliases=["motul 7100"]),
    oil("Liqui Moly Top Tec 4200 5W-30", "petrol-engine-oil", brand="liqui-moly", aliases=["top tec"]),
    # transmission
    oil("Gear oil", "transmission-oil", attrs={"grade": GEAR_GRADE, "spec": A("API class", ["GL-4", "GL-5"])},
        asset="lube-bottle", aliases=["diff oil", "gearbox oil"]),
    oil("Differential oil", "transmission-oil", attrs={"grade": GEAR_GRADE, "spec": SPEC}, asset="lube-bottle"),
    oil("Automatic transmission fluid (ATF)", "transmission-oil", attrs={"spec": A("Specification",
        ["Dexron III", "Dexron VI", "Toyota WS", "Multi-vehicle"])}, asset="lube-bottle", aliases=["atf"]),
    oil("CVT transmission fluid", "transmission-oil", attrs={"spec": SPEC}, asset="lube-bottle", aliases=["cvt fluid"]),
    # hydraulic & industrial
    oil("Hydraulic oil", "hydraulic-industrial", attrs={"grade": A("ISO grade", ["ISO 32", "ISO 46", "ISO 68"])},
        asset="lube-drum", units=BULK_UNITS),
    oil("Compressor oil", "hydraulic-industrial", attrs={"grade": A("ISO grade", ["ISO 68", "ISO 100"])},
        asset="lube-drum", units=BULK_UNITS),
    oil("Industrial gear oil", "hydraulic-industrial", attrs={"grade": A("ISO grade", ["ISO 150", "ISO 220",
        "ISO 320"])}, asset="lube-drum", units=BULK_UNITS),
    oil("Chain bar oil", "hydraulic-industrial", asset="lube-bottle"),
    # fluids
    oil("Brake fluid", "car-fluids", attrs={"spec": A("Type", ["DOT 3", "DOT 4", "DOT 5.1"])}, asset="lube-bottle"),
    oil("Power steering fluid", "car-fluids", asset="lube-bottle"),
    oil("Coolant", "car-fluids", attrs={"mix": A("Mix", ["Ready to use", "Concentrate"]),
        "colour": A("Colour", ["Green", "Red / pink", "Blue", "Yellow"])}, asset="lube-container",
        aliases=["radiator coolant"]),
    oil("Antifreeze", "car-fluids", asset="lube-container"),
    oil("Distilled / battery water", "car-fluids", asset="lube-bottle", aliases=["battery water"]),
    oil("Windscreen washer fluid", "car-fluids", asset="lube-bottle"),
    oil("Fuel system cleaner / additive", "car-fluids", asset="lube-bottle", aliases=["injector cleaner"]),
    # grease & sprays
    tpl("Grease", "grease-sprays", attrs={"type": A("Type", ["Multipurpose (MP3)", "Lithium EP2", "Wheel bearing",
        "Calcium"]), "pack": A("Pack size", ["100 g", "500 g", "1 kg", "3 kg", "18 kg"])},
        units=[U("tin"), U("tube"), U("kg", "Kilogram (from bulk)")], asset="lube-grease"),
    tpl("Penetrating oil spray", "grease-sprays", attrs={"pack": A("Size", ["100 ml", "200 ml", "330 ml", "400 ml"])},
        units=[U("can")], asset="lube-grease", aliases=["wd40", "wd-40", "rust release"]),
    tpl("Chain lubricant spray", "grease-sprays", units=[U("can")], asset="lube-grease", aliases=["chain lube"]),
    tpl("Contact cleaner spray", "grease-sprays", units=[U("can")], asset="lube-grease"),
]
