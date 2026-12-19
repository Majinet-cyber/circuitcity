"""More original Emajinet illustrations: stationery, lubricants, spare parts, vehicle body types.
Same 64x64 flat style as svg_sources.py; merged into ILLUSTRATIONS there."""

MORE = {
    # ------------------------------------------------------------ stationery
    "stationery-ream": ("Paper ream", "stationery", ["ream", "a4 paper", "printing paper"],
        '<path d="M8 22 32 12l24 10v26L32 58 8 48z" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/>'
        '<path d="M8 22l24 10 24-10M32 32v26" fill="none" stroke="#94a3b8" stroke-width="2"/>'
        '<path d="M8 30l24 10 24-10" fill="none" stroke="#0ea5e9" stroke-width="5"/>'),
    "stationery-exercise-book": ("Exercise book", "stationery", ["notebook", "book"],
        '<rect x="14" y="6" width="38" height="52" rx="3" fill="#2563eb"/><rect x="14" y="6" width="6" height="52" fill="#1e3a8a"/>'
        '<rect x="26" y="16" width="20" height="10" rx="1" fill="#f8fafc"/><path d="M28 20h16M28 23h10" stroke="#94a3b8" stroke-width="1.5"/>'),
    "stationery-receipt-book": ("Receipt book", "stationery", ["invoice book", "receipt"],
        '<rect x="12" y="8" width="40" height="50" rx="3" fill="#fef3c7" stroke="#d97706" stroke-width="2"/>'
        '<rect x="12" y="8" width="40" height="9" fill="#d97706"/><path d="M18 26h28M18 33h28M18 40h18" stroke="#b45309" stroke-width="2"/>'
        '<path d="M12 48h40" stroke="#b45309" stroke-width="1.5" stroke-dasharray="3 2"/>'),
    "stationery-envelope": ("Envelope", "stationery", ["envelopes", "brown envelope"],
        '<rect x="6" y="16" width="52" height="34" rx="3" fill="#d6a76b"/><path d="M6 18l26 18 26-18" fill="none" stroke="#92400e" stroke-width="2.5"/>'),
    "stationery-pen": ("Pen", "stationery", ["ballpoint", "biro"],
        '<g transform="rotate(45 32 32)"><rect x="27" y="4" width="10" height="42" rx="2" fill="#2563eb"/>'
        '<path d="M27 46h10l-5 12z" fill="#e2e8f0"/><path d="M31 54h2l-1 4z" fill="#1e293b"/><rect x="36" y="8" width="3" height="16" rx="1" fill="#1e3a8a"/></g>'),
    "stationery-pencil": ("Pencil", "stationery", ["pencils", "colour pencils"],
        '<g transform="rotate(45 32 32)"><rect x="27" y="10" width="10" height="36" fill="#facc15"/><rect x="27" y="4" width="10" height="6" rx="2" fill="#f472b6"/>'
        '<rect x="27" y="9" width="10" height="3" fill="#94a3b8"/><path d="M27 46h10l-5 12z" fill="#fde68a"/><path d="M30.5 54h3l-1.5 4z" fill="#334155"/></g>'),
    "stationery-marker": ("Marker", "stationery", ["highlighter", "permanent marker", "whiteboard marker"],
        '<g transform="rotate(45 32 32)"><rect x="25" y="14" width="14" height="36" rx="3" fill="#334155"/><rect x="25" y="4" width="14" height="12" rx="3" fill="#dc2626"/>'
        '<path d="M28 50h8l-1 8h-6z" fill="#dc2626"/></g>'),
    "stationery-ruler": ("Ruler", "stationery", ["maths set", "tape measure"],
        '<rect x="4" y="22" width="56" height="18" rx="2" fill="#fde047" stroke="#ca8a04" stroke-width="1.5"/>'
        + "".join(f'<path d="M{8 + i * 5} 22v{8 if i % 2 == 0 else 5}" stroke="#854d0e" stroke-width="1.5"/>' for i in range(11))),
    "stationery-calculator": ("Calculator", "stationery", ["scientific calculator"],
        '<rect x="14" y="4" width="36" height="56" rx="5" fill="#334155"/><rect x="18" y="9" width="28" height="12" rx="2" fill="#bbf7d0"/>'
        + "".join(f'<rect x="{19 + c * 9}" y="{26 + r * 8}" width="6" height="5" rx="1" fill="{"#f97316" if c == 2 and r == 3 else "#cbd5e1"}"/>' for r in range(4) for c in range(3))),
    "stationery-stapler": ("Stapler", "stationery", ["staples", "paper clips", "desk supplies"],
        '<path d="M6 44h48a4 4 0 0 1 0 8H6z" fill="#475569"/><path d="M8 40 50 26a4 4 0 0 1 4 6L12 44z" fill="#dc2626"/>'
        '<circle cx="10" cy="44" r="3" fill="#1e293b"/>'),
    "stationery-glue": ("Glue", "stationery", ["glue stick", "correction fluid"],
        '<rect x="22" y="22" width="20" height="36" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><rect x="22" y="30" width="20" height="14" fill="#16a34a"/>'
        '<rect x="24" y="8" width="16" height="14" rx="2" fill="#16a34a"/>'),
    "stationery-tape": ("Adhesive tape", "stationery", ["sellotape", "masking tape"],
        '<circle cx="30" cy="34" r="22" fill="#fde68a" stroke="#d97706" stroke-width="2"/><circle cx="30" cy="34" r="11" fill="#f8fafc" stroke="#d97706" stroke-width="2"/>'
        '<path d="M50 42l10 4-4 8-10-4z" fill="#fde68a" stroke="#d97706" stroke-width="1.5"/>'),
    "stationery-file": ("File folder", "stationery", ["lever arch file", "document wallet", "binder"],
        '<path d="M6 16h20l4 6h28v32H6z" fill="#f59e0b"/><rect x="6" y="26" width="52" height="28" rx="2" fill="#fbbf24"/>'),
    "stationery-cartridge": ("Ink cartridge", "stationery", ["toner", "printer ink"],
        '<rect x="12" y="16" width="40" height="32" rx="4" fill="#1f2937"/><rect x="18" y="22" width="10" height="20" rx="2" fill="#06b6d4"/>'
        '<rect x="30" y="22" width="10" height="20" rx="2" fill="#ec4899"/><rect x="42" y="22" width="6" height="20" rx="2" fill="#facc15"/><rect x="24" y="48" width="16" height="6" fill="#64748b"/>'),
    # ------------------------------------------------------------ lubricants
    "lube-bottle": ("Oil bottle (1 L)", "motor", ["oil bottle", "1 litre oil", "2t oil", "4t oil"],
        '<path d="M26 4h10v8h-10z" fill="#1f2937"/><path d="M20 12h22l4 8v36a4 4 0 0 1-4 4H20a4 4 0 0 1-4-4V18z" fill="#0f766e"/>'
        '<rect x="19" y="28" width="24" height="18" rx="2" fill="#f8fafc"/><path d="M31 31c-3 4-4 6-4 8a4 4 0 0 0 8 0c0-2-1-4-4-8z" fill="#ca8a04"/>'),
    "lube-container": ("Oil container (5 L)", "motor", ["5 litre oil", "oil jerrican", "engine oil container"],
        '<path d="M10 16h32l12 10v30a4 4 0 0 1-4 4H14a4 4 0 0 1-4-4z" fill="#1d4ed8"/><path d="M14 16v-6h12v6M40 10h8l4 6" fill="none" stroke="#1e3a8a" stroke-width="4" stroke-linejoin="round"/>'
        '<rect x="14" y="28" width="28" height="20" rx="2" fill="#f8fafc"/><path d="M28 32c-3 4-4 6-4 8a4 4 0 0 0 8 0c0-2-1-4-4-8z" fill="#ca8a04"/>'),
    "lube-drum": ("Oil drum", "motor", ["drum", "208 litres", "bulk oil"],
        '<rect x="12" y="6" width="40" height="52" rx="4" fill="#b91c1c"/><path d="M12 18h40M12 32h40M12 46h40" stroke="#7f1d1d" stroke-width="3"/>'
        '<ellipse cx="32" cy="8" rx="20" ry="3" fill="#ef4444"/><circle cx="42" cy="8" r="2" fill="#1f2937"/>'),
    "lube-grease": ("Grease / spray", "motor", ["grease tin", "wd40 spray"],
        '<rect x="8" y="30" width="28" height="24" rx="3" fill="#ca8a04"/><ellipse cx="22" cy="30" rx="14" ry="4" fill="#fde047"/>'
        '<rect x="40" y="18" width="14" height="36" rx="4" fill="#2563eb"/><rect x="43" y="10" width="8" height="8" fill="#94a3b8"/><rect x="40" y="30" width="14" height="10" fill="#fde047"/>'),
    # ------------------------------------------------------------ spare parts
    "part-oil-filter": ("Oil filter", "motor", ["filter", "fuel filter"],
        '<rect x="16" y="14" width="32" height="42" rx="6" fill="#1d4ed8"/><rect x="14" y="8" width="36" height="8" rx="2" fill="#94a3b8"/>'
        '<path d="M22 24v24M28 24v24M34 24v24M40 24v24" stroke="#93c5fd" stroke-width="2"/>'),
    "part-air-filter": ("Air filter", "motor", ["cabin filter"],
        '<rect x="6" y="16" width="52" height="32" rx="4" fill="#f8fafc" stroke="#475569" stroke-width="3"/>'
        + "".join(f'<path d="M{12 + i * 5} 20v24" stroke="#f59e0b" stroke-width="2.5"/>' for i in range(9))),
    "part-brake-pad": ("Brake pads", "motor", ["brake shoes"],
        '<path d="M8 22a28 28 0 0 1 48 0l-8 8a18 18 0 0 0-32 0z" fill="#475569"/><path d="M14 40a20 20 0 0 0 36 0l-6-4a12 12 0 0 1-24 0z" fill="#1f2937"/>'),
    "part-brake-disc": ("Brake disc", "motor", ["rotor", "disc"],
        '<circle cx="32" cy="32" r="26" fill="#94a3b8"/><circle cx="32" cy="32" r="12" fill="#475569"/><circle cx="32" cy="32" r="4" fill="#e2e8f0"/>'
        + "".join(f'<circle cx="{32 + 8 * c:.1f}" cy="{32 + 8 * s:.1f}" r="1.5" fill="#e2e8f0"/>' for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1)))
        + '<path d="M44 10l10 8v14l-8-4z" fill="#dc2626"/>'),
    "part-shock": ("Shock absorber", "motor", ["suspension", "coil spring"],
        '<rect x="28" y="4" width="8" height="20" fill="#64748b"/><rect x="24" y="24" width="16" height="32" rx="3" fill="#f59e0b"/>'
        '<path d="M18 14h28M18 20h28M18 26h28M18 32h28M18 38h28" stroke="#dc2626" stroke-width="2.5" stroke-linecap="round" opacity=".85"/>'
        '<circle cx="32" cy="6" r="3" fill="#334155"/><circle cx="32" cy="58" r="3" fill="#334155"/>'),
    "part-belt": ("Belt", "motor", ["fan belt", "timing belt"],
        '<rect x="8" y="16" width="48" height="32" rx="16" fill="none" stroke="#1f2937" stroke-width="6"/>'
        '<circle cx="22" cy="32" r="9" fill="#94a3b8"/><circle cx="44" cy="32" r="6" fill="#94a3b8"/>'),
    "part-radiator": ("Radiator", "motor", ["water pump", "cooling"],
        '<rect x="8" y="10" width="48" height="44" rx="3" fill="#94a3b8"/><rect x="12" y="14" width="40" height="36" fill="#cbd5e1"/>'
        + "".join(f'<path d="M{15 + i * 4} 14v36" stroke="#64748b" stroke-width="1.5"/>' for i in range(10))
        + '<rect x="44" y="4" width="8" height="8" rx="2" fill="#475569"/>'),
    "part-headlight": ("Headlight", "motor", ["tail light", "lamp"],
        '<path d="M6 24c0-8 6-12 16-12h26c6 0 10 6 10 14v8c0 10-6 16-14 16H22C12 50 6 42 6 34z" fill="#e2e8f0" stroke="#475569" stroke-width="2.5"/>'
        '<circle cx="24" cy="31" r="9" fill="#fef9c3" stroke="#ca8a04" stroke-width="2"/><circle cx="44" cy="31" r="6" fill="#fef9c3" stroke="#ca8a04" stroke-width="2"/>'),
    "part-wiper": ("Wiper blade", "motor", ["wipers"],
        '<path d="M6 50 54 14" stroke="#1f2937" stroke-width="5" stroke-linecap="round"/><path d="M10 54 58 18" stroke="#475569" stroke-width="2"/>'
        '<path d="M30 32l-8-18" stroke="#334155" stroke-width="3"/>'),
    "part-fuse": ("Fuse / sensor", "motor", ["fuse", "relay", "sensor"],
        '<rect x="16" y="12" width="32" height="28" rx="4" fill="#f59e0b"/><rect x="20" y="40" width="6" height="14" fill="#94a3b8"/><rect x="38" y="40" width="6" height="14" fill="#94a3b8"/>'
        '<path d="M24 26h16" stroke="#92400e" stroke-width="3"/>'),
    "part-gasket": ("Gasket / seal", "motor", ["seal", "head gasket"],
        '<rect x="6" y="14" width="52" height="36" rx="6" fill="#475569"/>'
        + "".join(f'<circle cx="{17 + i * 10}" cy="32" r="6" fill="#f8fafc"/>' for i in range(4))
        + '<circle cx="10" cy="18" r="1.8" fill="#f8fafc"/><circle cx="54" cy="18" r="1.8" fill="#f8fafc"/><circle cx="10" cy="46" r="1.8" fill="#f8fafc"/><circle cx="54" cy="46" r="1.8" fill="#f8fafc"/>'),
    "part-gear": ("Gear / mechanical part", "motor", ["clutch", "cv joint", "engine part"],
        '<path d="M28 4h8l1 7 5 2 6-4 5 5-4 6 2 5 7 1v8l-7 1-2 5 4 6-5 5-6-4-5 2-1 7h-8l-1-7-5-2-6 4-5-5 4-6-2-5-7-1v-8l7-1 2-5-4-6 5-5 6 4 5-2z" fill="#64748b"/>'
        '<circle cx="32" cy="32" r="9" fill="#e2e8f0"/>'),
    "part-bearing": ("Bearing / joint", "motor", ["bearing", "ball joint", "bush"],
        '<circle cx="32" cy="32" r="24" fill="#94a3b8"/><circle cx="32" cy="32" r="18" fill="#475569"/><circle cx="32" cy="32" r="10" fill="#cbd5e1"/>'
        + "".join(f'<circle cx="{32 + 14 * x:.1f}" cy="{32 + 14 * y:.1f}" r="3.5" fill="#e2e8f0"/>' for x, y in ((1, 0), (.5, .87), (-.5, .87), (-1, 0), (-.5, -.87), (.5, -.87)))),
    "part-alternator": ("Alternator / starter", "motor", ["alternator", "starter motor"],
        '<circle cx="28" cy="34" r="20" fill="#94a3b8"/><circle cx="28" cy="34" r="12" fill="#64748b"/>'
        + "".join(f'<path d="M{18 + i * 5} 26v16" stroke="#cbd5e1" stroke-width="2"/>' for i in range(5))
        + '<rect x="46" y="28" width="14" height="12" rx="2" fill="#475569"/>'),
    "part-turbo": ("Turbocharger", "motor", ["turbo", "intercooler"],
        '<path d="M32 10a22 22 0 1 1-22 22h12a10 10 0 1 0 10-10z" fill="#94a3b8"/><circle cx="32" cy="32" r="6" fill="#475569"/>'
        '<rect x="4" y="26" width="18" height="12" fill="#64748b"/>'),
    "part-chain": ("Chain & sprocket", "motor", ["motorcycle chain", "sprocket"],
        '<circle cx="22" cy="32" r="16" fill="#64748b"/><circle cx="22" cy="32" r="6" fill="#e2e8f0"/>'
        '<path d="M22 16h28a16 16 0 0 1 0 32H22" fill="none" stroke="#1f2937" stroke-width="4" stroke-dasharray="4 2"/>'),
    "part-helmet": ("Helmet", "motor", ["motorcycle helmet", "hard hat"],
        '<path d="M8 40a24 24 0 0 1 48 0v10H8z" fill="#dc2626"/><path d="M30 28h26v12H30z" fill="#1f2937"/><path d="M8 50h48" stroke="#7f1d1d" stroke-width="3"/>'),
    # ---------------------------------------------------------- vehicle body types
    "vehicle-hatchback": ("Hatchback", "vehicles", ["hatch", "city car"],
        '<path d="M6 42v-8l8-3 8-11h20l10 12 6 2v8z" fill="#2563eb"/><path d="M24 22h7v9H17zM34 22h7l7 9H34z" fill="#bfdbfe"/>'
        '<circle cx="18" cy="44" r="6" fill="#1f2937"/><circle cx="46" cy="44" r="6" fill="#1f2937"/>'),
    "vehicle-sedan": ("Sedan", "vehicles", ["saloon"],
        '<path d="M4 42v-7l8-3 8-10h20l10 10 10 3v7z" fill="#0f766e"/><path d="M22 24h8v8H15zM34 24h6l7 8H34z" fill="#a5f3fc"/>'
        '<circle cx="16" cy="44" r="6" fill="#1f2937"/><circle cx="48" cy="44" r="6" fill="#1f2937"/>'),
    "vehicle-suv": ("SUV", "vehicles", ["4x4", "crossover", "jeep"],
        '<path d="M4 44V28l6-2 6-10h30l8 10 6 2v18z" fill="#334155"/><path d="M18 18h10v9H13zM32 18h12l6 9H32z" fill="#bae6fd"/>'
        '<rect x="14" y="12" width="32" height="3" rx="1" fill="#475569"/><circle cx="16" cy="46" r="7" fill="#1f2937"/><circle cx="48" cy="46" r="7" fill="#1f2937"/>'),
    "vehicle-minivan": ("Minivan / MPV", "vehicles", ["mpv", "people carrier"],
        '<path d="M4 44V24l10-10h40l6 8v22z" fill="#7c3aed"/><path d="M16 17h10v10H10zM30 17h10v10H30zM44 17h8l4 10H44z" fill="#ddd6fe"/>'
        '<circle cx="16" cy="46" r="6" fill="#1f2937"/><circle cx="48" cy="46" r="6" fill="#1f2937"/>'),
    "vehicle-wagon": ("Station wagon", "vehicles", ["estate", "wagon"],
        '<path d="M4 42v-8l8-3 8-10h36l4 10v11z" fill="#a16207"/><path d="M22 23h8v8H15zM34 23h8v8h-8zM46 23h8l3 8H46z" fill="#fef3c7"/>'
        '<circle cx="16" cy="44" r="6" fill="#1f2937"/><circle cx="48" cy="44" r="6" fill="#1f2937"/>'),
    "vehicle-van": ("Van", "vehicles", ["panel van", "minibus"],
        '<path d="M4 44V16h44l10 14v14z" fill="#f8fafc" stroke="#475569" stroke-width="2"/><path d="M48 18l8 12H48z" fill="#bae6fd"/>'
        '<rect x="4" y="32" width="54" height="3" fill="#0ea5e9"/><circle cx="16" cy="46" r="6" fill="#1f2937"/><circle cx="46" cy="46" r="6" fill="#1f2937"/>'),
    "vehicle-truck": ("Truck / lorry", "vehicles", ["lorry", "truck"],
        '<rect x="2" y="12" width="38" height="30" rx="2" fill="#64748b"/><path d="M40 20h12l8 10v12H40z" fill="#dc2626"/><path d="M43 23h8l5 7H43z" fill="#fecaca"/>'
        '<circle cx="12" cy="46" r="6" fill="#1f2937"/><circle cx="26" cy="46" r="6" fill="#1f2937"/><circle cx="50" cy="46" r="6" fill="#1f2937"/>'),
    "vehicle-bus": ("Bus", "vehicles", ["coach", "coaster"],
        '<rect x="2" y="12" width="60" height="32" rx="5" fill="#facc15"/>'
        + "".join(f'<rect x="{6 + i * 11}" y="17" width="8" height="10" rx="1" fill="#1e3a8a"/>' for i in range(5))
        + '<circle cx="14" cy="46" r="6" fill="#1f2937"/><circle cx="50" cy="46" r="6" fill="#1f2937"/>'),
    "vehicle-coupe": ("Coupe", "vehicles", ["sports car", "convertible"],
        '<path d="M4 42v-6l12-4 10-8h14l14 8 6 3v7z" fill="#dc2626"/><path d="M28 26h11l9 6H22z" fill="#fecaca"/>'
        '<circle cx="16" cy="44" r="6" fill="#1f2937"/><circle cx="48" cy="44" r="6" fill="#1f2937"/>'),
}
