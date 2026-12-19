"""Shared vehicle make / model library (seeds inventory.CarMake / CarModel).

One record per model; regional names are aliases (Honda Fit = Jazz, Mitsubishi
L200 = Triton). Where a market sells a genuinely different vehicle under a related
name, it stays a separate model. Generations, trims and specifications are not
seeded: they vary by year and market and are entered per vehicle by the merchant.
body: sedan hatchback suv pickup minivan wagon coupe bus van truck ("" if mixed).
"""

M = lambda name, body="", aliases=(): (name, body, tuple(aliases))  # noqa: E731

VEHICLES = {
    "Toyota": (True, [
        M("Vitz", "hatchback"), M("Yaris", "hatchback"), M("Passo", "hatchback"), M("Corolla", "sedan"),
        M("Axio", "sedan", ("corolla axio",)), M("Corolla Fielder", "wagon", ("fielder",)), M("Belta", "sedan"),
        M("Allion", "sedan"), M("Premio", "sedan"), M("Ractis", "hatchback"), M("Sienta", "minivan"),
        M("Wish", "minivan"), M("Raum", "minivan"), M("IST", "hatchback"), M("Probox", "wagon"),
        M("Succeed", "wagon"), M("RAV4", "suv"), M("Vanguard", "suv"), M("Harrier", "suv"),
        M("Kluger", "suv", ("highlander",)), M("Rush", "suv"), M("Hilux", "pickup"), M("Fortuner", "suv"),
        M("Land Cruiser Prado", "suv", ("prado",)), M("Land Cruiser", "suv", ("land cruiser 200", "lc200", "v8")),
        M("Land Cruiser 70", "", ("land cruiser pickup", "lc79", "hardtop")), M("Hiace", "van", ("quantum",)),
        M("Noah", "minivan"), M("Voxy", "minivan"), M("Coaster", "bus"), M("Dyna", "truck"),
        M("TownAce", "van"), M("LiteAce", "van"), M("Camry", "sedan"), M("Auris", "hatchback"),
        M("C-HR", "suv"), M("Mark X", "sedan"), M("Crown", "sedan"), M("Alphard", "minivan"),
        M("Estima", "minivan"), M("Spade", "hatchback"), M("Porte", "hatchback"), M("Aqua", "hatchback"),
        M("Prius", "hatchback"), M("Avanza", "minivan"), M("Corolla Cross", "suv"),
    ]),
    "Honda": (True, [
        M("Fit", "hatchback", ("jazz",)), M("Fit Shuttle", "wagon"), M("Freed", "minivan"), M("Grace", "sedan"),
        M("Civic", "sedan"), M("Accord", "sedan"), M("CR-V", "suv"), M("HR-V", "suv"),
        M("Vezel", "suv"), M("Stream", "minivan"), M("Odyssey", "minivan"), M("Stepwgn", "minivan"),
        M("Insight", "hatchback"), M("Airwave", "wagon"),
    ]),
    "Mazda": (True, [
        M("Demio", "hatchback"), M("Mazda2", "hatchback"), M("Axela", "hatchback"), M("Mazda3", "sedan"),
        M("Atenza", "sedan"), M("Mazda6", "sedan"), M("Bongo", "van"), M("Bongo Friendee", "minivan", ("friendee",)),
        M("Premacy", "minivan"), M("Familia", ""), M("Verisa", "hatchback"), M("CX-3", "suv"), M("CX-5", "suv"),
        M("CX-7", "suv"), M("CX-8", "suv"), M("CX-9", "suv"), M("BT-50", "pickup"), M("Titan", "truck"),
        M("Tribute", "suv"),
    ]),
    "Subaru": (True, [
        M("Impreza", ""), M("Forester", "suv"), M("Legacy", ""), M("Outback", "wagon"),
        M("XV", "suv", ("crosstrek",)), M("Levorg", "wagon"), M("Exiga", "minivan"), M("WRX", "sedan"),
    ]),
    "Ford": (True, [
        M("Ranger", "pickup"), M("Everest", "suv"), M("Fiesta", "hatchback"), M("Focus", ""),
        M("EcoSport", "suv"), M("Escape", "suv", ("kuga",)), M("Territory", "suv"), M("Transit", "van"),
        M("F-150", "pickup"), M("Explorer", "suv"),
    ]),
    "Nissan": (True, [
        M("March", "hatchback", ("micra",)), M("Note", "hatchback"), M("Tiida", "hatchback"), M("Latio", "sedan"),
        M("Bluebird Sylphy", "sedan", ("sylphy",)), M("Sunny", "sedan"), M("Wingroad", "wagon"),
        M("AD Van", "wagon", ("ad",)), M("Cube", "hatchback"), M("Juke", "suv"), M("Dualis", "suv"),
        M("Qashqai", "suv"), M("X-Trail", "suv", ("xtrail",)), M("Murano", "suv"), M("Pathfinder", "suv"),
        M("Navara", "pickup", ("np300 navara", "frontier")), M("NP200", "pickup"), M("NP300 Hardbody", "pickup",
        ("hardbody",)), M("Patrol", "suv"), M("Caravan", "van", ("urvan",)), M("Serena", "minivan"),
        M("Atlas", "truck"), M("Lafesta", "minivan"), M("Bluebird", "sedan"),
    ]),
    "Mitsubishi": (True, [
        M("Colt", "hatchback"), M("Mirage", "hatchback"), M("Lancer", "sedan"), M("Outlander", "suv"),
        M("ASX", "suv", ("rvr", "outlander sport")), M("Pajero", "suv", ("shogun", "montero")),
        M("Pajero Mini", "suv"), M("Pajero Sport", "suv"), M("Delica", "van"), M("L200", "pickup", ("triton",)),
        M("Canter", "truck", ("fuso canter",)), M("Pajero iO", "suv"),
    ]),
    "Suzuki": (True, [
        M("Swift", "hatchback"), M("Alto", "hatchback"), M("Wagon R", "hatchback"), M("Baleno", "hatchback"),
        M("Escudo", "suv"), M("Vitara", "suv"), M("Grand Vitara", "suv"), M("Jimny", "suv"), M("Every", "van"),
        M("Carry", "pickup"), M("Ertiga", "minivan"), M("Dzire", "sedan"),
    ]),
    "Volkswagen": (True, [
        M("Polo", "hatchback", ("polo vivo",)), M("Golf", "hatchback"), M("Passat", "sedan"), M("Jetta", "sedan"),
        M("Tiguan", "suv"), M("Touareg", "suv"), M("Amarok", "pickup"), M("Transporter", "van", ("kombi",)),
        M("Caddy", "van"),
    ]),
    "Mercedes-Benz": (False, [
        M("A-Class", "hatchback"), M("B-Class", "hatchback"), M("C-Class", "sedan"), M("E-Class", "sedan"),
        M("S-Class", "sedan"), M("G-Class", "suv"), M("GLA", "suv"), M("GLC", "suv"), M("GLE", "suv", ("ml",)),
        M("Sprinter", "van"), M("Vito", "van"), M("Atego", "truck"), M("Actros", "truck"), M("Axor", "truck"),
    ]),
    "BMW": (False, [
        M("1 Series", "hatchback"), M("3 Series", "sedan"), M("5 Series", "sedan"), M("7 Series", "sedan"),
        M("X1", "suv"), M("X3", "suv"), M("X5", "suv"), M("X6", "suv"),
    ]),
    "Isuzu": (True, [
        M("D-Max", "pickup", ("kb",)), M("MU-X", "suv"), M("NPR", "truck"), M("NQR", "truck"), M("FRR", "truck"),
        M("FVZ", "truck"), M("Elf", "truck"), M("Trooper", "suv"),
    ]),
    "Hyundai": (False, [
        M("i10", "hatchback"), M("i20", "hatchback"), M("Accent", "sedan"), M("Elantra", "sedan"),
        M("Tucson", "suv"), M("Santa Fe", "suv"), M("Creta", "suv"), M("H-1", "van", ("h1", "starex")),
        M("H100", "truck"),
    ]),
    "Kia": (False, [
        M("Picanto", "hatchback"), M("Rio", "hatchback"), M("Cerato", "sedan"), M("Sportage", "suv"),
        M("Sorento", "suv"), M("Seltos", "suv"), M("K2700", "truck"),
    ]),
    "Land Rover": (False, [
        M("Defender", "suv"), M("Discovery", "suv"), M("Discovery Sport", "suv"), M("Range Rover", "suv"),
        M("Range Rover Sport", "suv"), M("Range Rover Evoque", "suv", ("evoque",)), M("Freelander", "suv"),
    ]),
    "Audi": (False, [M("A3", ""), M("A4", "sedan"), M("A6", "sedan"), M("Q3", "suv"), M("Q5", "suv"),
                     M("Q7", "suv")]),
    "Peugeot": (False, [M("208", "hatchback"), M("301", "sedan"), M("3008", "suv"), M("508", "sedan"),
                        M("Partner", "van"), M("Boxer", "van"), M("Landtrek", "pickup")]),
    "Renault": (False, [M("Kwid", "hatchback"), M("Sandero", "hatchback"), M("Duster", "suv"), M("Clio", "hatchback"),
                        M("Kangoo", "van")]),
    "Chevrolet": (False, [M("Spark", "hatchback"), M("Aveo", ""), M("Cruze", "sedan"), M("Captiva", "suv"),
                          M("Trailblazer", "suv"), M("Utility", "pickup")]),
    "Hino": (False, [M("300 Series", "truck", ("dutro",)), M("500 Series", "truck"), M("700 Series", "truck")]),
    "Fuso": (False, [M("Fighter", "truck"), M("Rosa", "bus"), M("Super Great", "truck")]),
    "Scania": (False, [M("P-series", "truck"), M("G-series", "truck"), M("R-series", "truck")]),
    "Volvo": (False, [M("FH", "truck"), M("FM", "truck"), M("FMX", "truck"), M("XC60", "suv"), M("XC90", "suv")]),
    "MAN": (False, [M("TGS", "truck"), M("TGX", "truck"), M("TGM", "truck")]),
    "Tata": (False, [M("Super Ace", "pickup"), M("Xenon", "pickup"), M("LPT 1518", "truck")]),
    "Mahindra": (False, [M("Scorpio", "suv"), M("Pik Up", "pickup", ("pickup",)), M("Bolero", "suv"),
                         M("XUV500", "suv")]),
    "GWM": (False, [M("Steed", "pickup"), M("P-Series", "pickup"), M("Haval H6", "suv", ("h6",))]),
    "Lexus": (False, [M("RX", "suv"), M("LX", "suv"), M("GX", "suv"), M("IS", "sedan"), M("ES", "sedan")]),
    "Daihatsu": (False, [M("Mira", "hatchback"), M("Terios", "suv"), M("Hijet", "van"), M("Boon", "hatchback")]),
    "Jeep": (False, [M("Wrangler", "suv"), M("Grand Cherokee", "suv"), M("Cherokee", "suv")]),
}

BODY_TYPES = ("sedan", "hatchback", "suv", "pickup", "minivan", "wagon", "coupe", "convertible", "bus", "van",
              "truck", "other")
