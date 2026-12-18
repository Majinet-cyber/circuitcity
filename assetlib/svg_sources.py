"""Original Emajinet illustrations (drawn for Emajinet, no third-party artwork).

Each entry: id -> (name, category, aliases, inner SVG on a 64x64 canvas).
`build_assets` writes them to static/img/assets/<category>/<id>.svg.
Keep shapes simple and flat so they read at 24px and at 96px.
"""

INK = "#334155"
LINE = 'fill="none" stroke="#334155" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"'

TSHIRT = "M20 8 8 15l5 11 6-3v33h26V23l6 3 5-11-12-7c-2 4-6 6-12 6s-10-2-12-6z"

ILLUSTRATIONS = {
    # ------------------------------------------------------------- clothing
    "tshirt": ("T-shirt", "clothing", ["t-shirt", "tee", "top", "shirt"],
               f'<path d="{TSHIRT}" fill="#0ea5e9"/><path d="M26 9c2 3 4 4 6 4s4-1 6-4" fill="none" stroke="#0369a1" stroke-width="2"/>'),
    "polo": ("Polo shirt", "clothing", ["polo", "golf shirt"],
             f'<path d="{TSHIRT}" fill="#16a34a"/><path d="M24 8l8 9 8-9-3-1-5 5-5-5z" fill="#f8fafc"/>'
             '<rect x="31" y="17" width="2" height="11" fill="#14532d"/><circle cx="32" cy="21" r="1" fill="#f8fafc"/><circle cx="32" cy="25" r="1" fill="#f8fafc"/>'),
    "hoodie": ("Hoodie", "clothing", ["hooded sweatshirt", "sweater", "jumper"],
               '<path d="M18 13 8 19 6 54h8l3-24v28h30V30l3 24h8l-2-35-10-6z" fill="#64748b"/>'
               '<path d="M22 14c0-10 20-10 20 0l-4 8H26z" fill="#475569"/><rect x="24" y="40" width="16" height="9" rx="3" fill="#475569"/>'
               '<path d="M29 22v8M35 22v8" stroke="#e2e8f0" stroke-width="1.5"/>'),
    "trousers": ("Trousers", "clothing", ["pants", "slacks", "chinos"],
                 '<path d="M18 6h28l3 52H37l-5-34-5 34H15z" fill="#1e3a8a"/><rect x="18" y="6" width="28" height="5" fill="#172554"/>'
                 '<path d="M32 11v12" stroke="#93c5fd" stroke-width="1.5"/>'),
    "shorts": ("Shorts", "clothing", ["short trousers"],
               '<path d="M16 14h32l4 30H36l-4-16-4 16H12z" fill="#0f766e"/><rect x="16" y="14" width="32" height="5" fill="#115e59"/>'),
    "dress": ("Dress", "clothing", ["gown", "frock"],
              '<path d="M26 6h12l-1 6 3 8-4 2 12 36H16l12-36-4-2 3-8z" fill="#db2777"/><rect x="24" y="20" width="16" height="3" fill="#9d174d"/>'),
    "skirt": ("Skirt", "clothing", [],
              '<path d="M22 14h20l8 40H14z" fill="#7c3aed"/><rect x="22" y="14" width="20" height="4" fill="#5b21b6"/>'),
    "school-uniform": ("School uniform", "clothing", ["uniform", "school shirt"],
                       f'<path d="{TSHIRT}" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.5"/>'
                       '<path d="M26 9l6 7 6-7" fill="none" stroke="#94a3b8" stroke-width="1.5"/>'
                       '<path d="M30 16h4l1 4-3 22-3-22z" fill="#1e3a8a"/><rect x="38" y="28" width="7" height="8" rx="1" fill="#1e3a8a"/>'),
    "suit": ("Suit", "clothing", ["blazer", "jacket"],
             '<path d="M20 8 10 14l-2 42h48l-2-42-10-6-12 20z" fill="#1f2937"/><path d="M26 8l6 20 6-20z" fill="#f8fafc"/>'
             '<path d="M31 14h2l1 4-2 8-2-8z" fill="#b91c1c"/>'),
    "chitenje": ("Chitenje / wrapper", "clothing", ["chitenge", "wrapper", "kanga", "fabric"],
                 '<rect x="8" y="12" width="48" height="40" rx="4" fill="#f59e0b"/>'
                 '<path d="M8 22h48M8 32h48M8 42h48" stroke="#b45309" stroke-width="3"/>'
                 '<circle cx="20" cy="27" r="3" fill="#7c2d12"/><circle cx="44" cy="37" r="3" fill="#7c2d12"/><circle cx="32" cy="17" r="2" fill="#7c2d12"/>'),
    "shoe": ("Shoe", "clothing", ["formal shoe", "leather shoe"],
             '<path d="M6 42c0-7 2-12 6-14l13 4c9 2 19 4 27 6 4 1 6 4 6 8v2H6z" fill="#78350f"/><rect x="6" y="48" width="52" height="5" rx="2" fill="#1c1917"/>'),
    "sneaker": ("Sneaker", "clothing", ["trainers", "sports shoe", "takkies", "running shoe"],
                '<path d="M6 40c0-9 4-15 10-15l8 6 10 2 16 4c6 1 8 4 8 8v3H6z" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.5"/>'
                '<rect x="6" y="44" width="52" height="7" rx="3" fill="#f97316"/><path d="M22 32l4-3M27 33l4-3M32 34l4-3" stroke="#334155" stroke-width="1.5"/>'),
    "sandal": ("Sandal", "clothing", ["slippers", "flip flops", "patapata"],
               '<path d="M10 46c0-6 6-10 22-10s22 4 22 10-6 6-22 6-22 0-22-6z" fill="#a16207"/><path d="M24 40c2-8 6-12 8-12s6 4 8 12" fill="none" stroke="#1c1917" stroke-width="3"/>'),
    "cap": ("Cap", "clothing", ["hat", "baseball cap"],
            '<path d="M12 38c0-14 10-22 22-22s20 8 20 22z" fill="#dc2626"/><path d="M4 38h50c4 0 5 5 1 7H8c-4 0-6-5-4-7z" fill="#991b1b"/><circle cx="34" cy="16" r="2" fill="#991b1b"/>'),
    "socks": ("Socks", "clothing", [],
              '<path d="M22 6h14v30l12 8c4 3 2 10-3 10H30c-6 0-8-4-8-8z" fill="#e2e8f0" stroke="#94a3b8" stroke-width="1.5"/><path d="M22 12h14" stroke="#0ea5e9" stroke-width="3"/>'),
    "handbag": ("Handbag", "clothing", ["bag", "purse", "accessories"],
                '<path d="M24 22c0-10 16-10 16 0" fill="none" stroke="#7c2d12" stroke-width="3"/><path d="M12 22h40l-4 32H16z" fill="#c2410c"/><rect x="28" y="30" width="8" height="5" rx="1" fill="#fde68a"/>'),
    "belt": ("Belt", "clothing", [],
             '<rect x="4" y="27" width="56" height="10" rx="3" fill="#78350f"/><rect x="22" y="24" width="14" height="16" rx="2" fill="none" stroke="#facc15" stroke-width="3"/>'),
    "watch": ("Watch", "clothing", ["wrist watch"],
              '<rect x="25" y="4" width="14" height="56" rx="4" fill="#475569"/><circle cx="32" cy="32" r="13" fill="#f8fafc" stroke="#334155" stroke-width="3"/><path d="M32 24v8l5 3" stroke="#334155" stroke-width="2" fill="none"/>'),
    # ---------------------------------------------------------- electronics
    "smartphone": ("Smartphone", "electronics", ["phone", "mobile phone", "cellphone", "android", "iphone"],
                   '<rect x="19" y="4" width="26" height="56" rx="5" fill="#1e293b"/><rect x="22" y="10" width="20" height="42" rx="2" fill="#38bdf8"/>'
                   '<circle cx="32" cy="56" r="1.5" fill="#64748b"/><rect x="29" y="6.5" width="6" height="1.5" rx=".75" fill="#64748b"/>'),
    "feature-phone": ("Feature phone", "electronics", ["button phone", "basic phone", "kabudula"],
                      '<rect x="20" y="4" width="24" height="56" rx="5" fill="#334155"/><rect x="23" y="9" width="18" height="16" rx="2" fill="#a5f3fc"/>'
                      + "".join(f'<rect x="{24 + c * 6}" y="{30 + r * 7}" width="4" height="4" rx="1" fill="#cbd5e1"/>' for r in range(4) for c in range(3))),
    "tablet": ("Tablet", "electronics", ["ipad", "tab"],
               '<rect x="9" y="8" width="46" height="48" rx="5" fill="#1e293b"/><rect x="13" y="12" width="38" height="40" rx="2" fill="#818cf8"/>'),
    "laptop": ("Laptop", "electronics", ["notebook", "computer"],
               '<rect x="12" y="12" width="40" height="28" rx="3" fill="#1e293b"/><rect x="15" y="15" width="34" height="22" fill="#38bdf8"/>'
               '<path d="M4 44h56l-4 7H8z" fill="#94a3b8"/>'),
    "desktop-computer": ("Desktop computer", "electronics", ["pc", "monitor"],
                         '<rect x="6" y="8" width="52" height="34" rx="3" fill="#1e293b"/><rect x="9" y="11" width="46" height="28" fill="#60a5fa"/>'
                         '<path d="M26 42h12l2 10H24z" fill="#94a3b8"/><rect x="18" y="52" width="28" height="4" rx="2" fill="#64748b"/>'),
    "television": ("Television", "electronics", ["tv", "smart tv", "flat screen"],
                   '<rect x="4" y="10" width="56" height="36" rx="3" fill="#0f172a"/><rect x="7" y="13" width="50" height="30" fill="#6366f1"/>'
                   '<path d="M22 46l-4 8M42 46l4 8" stroke="#334155" stroke-width="3" stroke-linecap="round"/>'),
    "speaker": ("Speaker", "electronics", ["sound system", "bluetooth speaker", "woofer"],
                '<rect x="17" y="5" width="30" height="54" rx="6" fill="#1f2937"/><circle cx="32" cy="18" r="6" fill="#4b5563"/><circle cx="32" cy="18" r="2.5" fill="#9ca3af"/>'
                '<circle cx="32" cy="40" r="11" fill="#4b5563"/><circle cx="32" cy="40" r="4" fill="#9ca3af"/>'),
    "headphones": ("Headphones", "electronics", ["headset"],
                   '<path d="M12 38V30a20 20 0 0 1 40 0v8" fill="none" stroke="#334155" stroke-width="4"/>'
                   '<rect x="7" y="34" width="12" height="20" rx="4" fill="#ef4444"/><rect x="45" y="34" width="12" height="20" rx="4" fill="#ef4444"/>'),
    "earphones": ("Earphones", "electronics", ["earbuds", "earpods", "handsfree"],
                  '<path d="M20 22c0 16 6 22 12 26s12-10 12-26" fill="none" stroke="#94a3b8" stroke-width="2"/>'
                  '<circle cx="20" cy="16" r="7" fill="#f8fafc" stroke="#64748b" stroke-width="2"/><circle cx="44" cy="16" r="7" fill="#f8fafc" stroke="#64748b" stroke-width="2"/>'
                  '<rect x="29" y="46" width="6" height="12" rx="2" fill="#64748b"/>'),
    "charger": ("Charger", "electronics", ["phone charger", "plug"],
                '<rect x="18" y="16" width="28" height="26" rx="5" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/>'
                '<rect x="24" y="6" width="4" height="10" fill="#64748b"/><rect x="36" y="6" width="4" height="10" fill="#64748b"/>'
                '<path d="M32 42v8c0 6 8 6 14 6" fill="none" stroke="#334155" stroke-width="3"/>'),
    "cable": ("Cable", "electronics", ["usb cable", "charging cable", "data cable", "type-c"],
              '<path d="M14 14c0 20 36 16 36 36" fill="none" stroke="#334155" stroke-width="3"/>'
              '<rect x="9" y="4" width="10" height="12" rx="2" fill="#64748b"/><rect x="45" y="48" width="10" height="12" rx="2" fill="#64748b"/>'),
    "adapter": ("Adapter", "electronics", ["multi plug", "extension", "socket"],
                '<rect x="8" y="22" width="48" height="22" rx="5" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/>'
                + "".join(f'<g fill="#334155"><rect x="{14 + i * 14}" y="28" width="3" height="5"/><rect x="{20 + i * 14}" y="28" width="3" height="5"/><rect x="{17 + i * 14}" y="36" width="3" height="4"/></g>' for i in range(3))),
    "power-bank": ("Power bank", "electronics", ["powerbank", "portable charger"],
                   '<rect x="16" y="6" width="32" height="52" rx="6" fill="#0f766e"/><path d="M34 16l-8 16h7l-3 14 9-18h-7z" fill="#fde047"/>'),
    "battery": ("Battery", "electronics", ["cell", "phone battery", "AA battery"],
                '<rect x="6" y="20" width="46" height="24" rx="4" fill="none" stroke="#334155" stroke-width="3"/>'
                '<rect x="52" y="27" width="5" height="10" rx="1" fill="#334155"/><rect x="10" y="24" width="28" height="16" rx="2" fill="#22c55e"/>'),
    "smartwatch": ("Smartwatch", "electronics", ["fitness band"],
                   '<rect x="24" y="4" width="16" height="56" rx="4" fill="#334155"/><rect x="19" y="18" width="26" height="28" rx="6" fill="#0f172a"/><rect x="22" y="21" width="20" height="22" rx="4" fill="#22d3ee"/>'),
    "memory-card": ("Memory card", "electronics", ["sd card", "micro sd", "flash disk", "storage"],
                    '<path d="M18 6h22l8 8v44H18z" fill="#1e40af"/>' + "".join(f'<rect x="{22 + i * 5}" y="9" width="3" height="8" fill="#facc15"/>' for i in range(4))
                    + '<rect x="22" y="30" width="20" height="12" rx="2" fill="#93c5fd"/>'),
    "phone-case": ("Phone case", "electronics", ["cover", "pouch", "back cover"],
                   '<rect x="18" y="4" width="28" height="56" rx="7" fill="#f472b6"/><rect x="22" y="8" width="20" height="48" rx="4" fill="#fbcfe8"/><rect x="34" y="11" width="6" height="9" rx="2" fill="#831843"/>'),
    "screen-protector": ("Screen protector", "electronics", ["tempered glass", "glass protector"],
                         '<rect x="20" y="4" width="26" height="56" rx="5" fill="#bae6fd" opacity=".7" stroke="#0284c7" stroke-width="2"/>'
                         '<path d="M26 14l10-6M26 26l16-10" stroke="#f8fafc" stroke-width="2"/>'),
    "router": ("Router / MiFi", "electronics", ["mifi", "wifi", "modem"],
               '<rect x="8" y="34" width="48" height="16" rx="4" fill="#334155"/><circle cx="18" cy="42" r="2" fill="#22c55e"/><circle cx="26" cy="42" r="2" fill="#22c55e"/>'
               '<path d="M22 24a14 14 0 0 1 20 0M26 29a8 8 0 0 1 12 0" fill="none" stroke="#0ea5e9" stroke-width="3" stroke-linecap="round"/>'),
    "fridge": ("Fridge", "electronics", ["refrigerator", "freezer"],
               '<rect x="16" y="4" width="32" height="56" rx="4" fill="#e2e8f0" stroke="#94a3b8" stroke-width="2"/><path d="M16 24h32" stroke="#94a3b8" stroke-width="2"/>'
               '<rect x="20" y="12" width="3" height="8" rx="1" fill="#64748b"/><rect x="20" y="30" width="3" height="12" rx="1" fill="#64748b"/>'),
    # --------------------------------------------------- hardware / building
    "cement-bag": ("Cement bag", "hardware", ["cement", "bag of cement", "50kg bag"],
                   '<path d="M14 8h36l4 48H10z" fill="#d6d3d1"/><rect x="12" y="24" width="40" height="14" fill="#78716c"/>'
                   '<path d="M20 31h24" stroke="#f5f5f4" stroke-width="3"/><path d="M14 8l-2 4M50 8l2 4" stroke="#a8a29e" stroke-width="2"/>'),
    "bricks": ("Bricks", "hardware", ["brick", "blocks"],
               '<g fill="#c2410c" stroke="#7c2d12" stroke-width="1.5"><rect x="6" y="38" width="24" height="12"/><rect x="34" y="38" width="24" height="12"/><rect x="18" y="24" width="28" height="12"/></g>'),
    "nails": ("Nails", "hardware", ["nail", "screws", "fasteners"],
              '<g fill="#64748b"><rect x="14" y="10" width="12" height="4" rx="1"/><path d="M18 14h4v34l-2 6-2-6z"/><rect x="38" y="14" width="12" height="4" rx="1"/><path d="M42 18h4v30l-2 6-2-6z"/></g>'),
    "hammer": ("Hammer", "hardware", ["tool"],
               '<rect x="29" y="22" width="6" height="36" rx="2" fill="#a16207"/><path d="M14 10h28l8 6v8H42l-2-4H14z" fill="#475569"/>'),
    "paint-bucket": ("Paint", "hardware", ["paint tin", "paint bucket", "emulsion", "primer", "undercoat"],
                     '<path d="M14 18h36l-3 38H17z" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><path d="M14 18h36v8c-6 0-6 8-12 8s-6-8-12-8-6 0-12 0z" fill="#2563eb"/>'
                     '<path d="M14 18c0-8 36-8 36 0" fill="none" stroke="#64748b" stroke-width="2"/>'),
    "pipe": ("Pipe", "hardware", ["pvc pipe", "plumbing", "fittings"],
             '<rect x="6" y="26" width="52" height="12" fill="#94a3b8"/><rect x="4" y="22" width="8" height="20" rx="2" fill="#64748b"/><rect x="52" y="22" width="8" height="20" rx="2" fill="#64748b"/>'),
    "wheelbarrow": ("Wheelbarrow", "hardware", ["barrow"],
                    '<path d="M8 22h40l-8 18H14z" fill="#16a34a"/><path d="M40 40l14-16h6" fill="none" stroke="#334155" stroke-width="3"/>'
                    '<circle cx="20" cy="48" r="7" fill="#334155"/><circle cx="20" cy="48" r="2.5" fill="#cbd5e1"/><path d="M14 40l-2 14M30 40l2 14" stroke="#334155" stroke-width="2"/>'),
    "roofing-sheet": ("Roofing sheet", "hardware", ["iron sheet", "malata", "corrugated iron"],
                      '<path d="M6 18q4-6 8 0t8 0 8 0 8 0 8 0 8 0 8 0v28q-4-6-8 0t-8 0-8 0-8 0-8 0-8 0-8 0z" fill="#94a3b8" stroke="#475569" stroke-width="1.5"/>'),
    "drill": ("Drill", "hardware", ["power tool", "drilling machine"],
              '<path d="M10 16h30l6 6v6H10z" fill="#f59e0b"/><rect x="46" y="20" width="12" height="4" fill="#64748b"/><path d="M20 28h12l-2 26H22z" fill="#334155"/>'),
    "padlock": ("Padlock", "hardware", ["lock"],
                '<path d="M22 28v-8a10 10 0 0 1 20 0v8" fill="none" stroke="#64748b" stroke-width="5"/><rect x="14" y="28" width="36" height="28" rx="4" fill="#ca8a04"/><circle cx="32" cy="40" r="3" fill="#422006"/>'),
    "wire": ("Wire / cable roll", "hardware", ["electric cable", "wire coil"],
             '<circle cx="32" cy="32" r="22" fill="#dc2626"/><circle cx="32" cy="32" r="15" fill="#b91c1c"/><circle cx="32" cy="32" r="6" fill="#f8fafc"/>'),
    "timber": ("Timber", "hardware", ["wood", "planks", "poles"],
               '<g fill="#d97706" stroke="#78350f" stroke-width="1.5"><rect x="6" y="18" width="52" height="8" rx="1"/><rect x="6" y="28" width="52" height="8" rx="1"/><rect x="6" y="38" width="52" height="8" rx="1"/></g>'),
    "welding-torch": ("Welding", "hardware", ["welder", "fabrication", "welding rods"],
                      '<path d="M8 48l26-26 6 6-26 26z" fill="#475569"/><path d="M34 22l6-6 6 6-6 6z" fill="#f97316"/>'
                      '<path d="M48 12l6-4M50 18l8-1M44 8l2-6" stroke="#facc15" stroke-width="2.5" stroke-linecap="round"/>'),
    "steel-bar": ("Steel bars", "hardware", ["rebar", "iron bars", "metal"],
                  '<g stroke="#475569" stroke-width="4" stroke-linecap="round"><path d="M10 50 54 14"/><path d="M10 40 46 10"/><path d="M18 54 56 24"/></g>'),
    # --------------------------------------------------------------- energy
    "solar-panel": ("Solar panel", "energy", ["solar", "pv panel", "solar module"],
                    '<path d="M12 12h40l6 30H6z" fill="#1d4ed8"/><path d="M25 12l-2 30M39 12l2 30M9 27h46" stroke="#93c5fd" stroke-width="1.5"/>'
                    '<rect x="29" y="42" width="6" height="12" fill="#64748b"/><rect x="20" y="54" width="24" height="4" rx="2" fill="#64748b"/>'),
    "inverter": ("Inverter", "energy", ["power inverter", "ups"],
                 '<rect x="10" y="10" width="44" height="44" rx="5" fill="#e2e8f0" stroke="#64748b" stroke-width="2"/>'
                 '<path d="M18 30q4-10 8 0t8 0 8 0" fill="none" stroke="#2563eb" stroke-width="3"/><circle cx="20" cy="44" r="2" fill="#22c55e"/><rect x="28" y="42" width="18" height="4" rx="1" fill="#64748b"/>'),
    "solar-battery": ("Deep-cycle battery", "energy", ["solar battery", "car battery", "lithium battery"],
                      '<rect x="8" y="18" width="48" height="36" rx="4" fill="#1f2937"/><rect x="14" y="12" width="8" height="6" fill="#dc2626"/><rect x="42" y="12" width="8" height="6" fill="#334155"/>'
                      '<path d="M15 34h6M18 31v6M43 34h6" stroke="#f8fafc" stroke-width="2"/>'),
    "light-bulb": ("Bulb", "energy", ["light", "led bulb", "lamp"],
                   '<path d="M32 6a16 16 0 0 0-9 29c2 2 3 4 3 7h12c0-3 1-5 3-7A16 16 0 0 0 32 6z" fill="#fde047"/><rect x="26" y="44" width="12" height="8" rx="2" fill="#94a3b8"/><rect x="28" y="52" width="8" height="4" rx="2" fill="#64748b"/>'),
    "solar-lantern": ("Solar lantern", "energy", ["lantern", "solar light", "torch"],
                      '<path d="M24 10a8 8 0 0 1 16 0" fill="none" stroke="#334155" stroke-width="3"/><rect x="18" y="14" width="28" height="8" rx="2" fill="#1d4ed8"/>'
                      '<rect x="20" y="22" width="24" height="26" fill="#fef08a" stroke="#ca8a04" stroke-width="2"/><rect x="16" y="48" width="32" height="8" rx="2" fill="#334155"/>'),
    "generator": ("Generator", "energy", ["genset"],
                  '<rect x="8" y="18" width="48" height="30" rx="4" fill="#dc2626"/><path d="M8 18h48" stroke="#334155" stroke-width="3"/><rect x="14" y="26" width="18" height="14" rx="2" fill="#334155"/>'
                  '<circle cx="44" cy="33" r="5" fill="#fca5a5"/><rect x="10" y="48" width="8" height="6" fill="#334155"/><rect x="46" y="48" width="8" height="6" fill="#334155"/>'),
    "gas-cylinder": ("Gas cylinder", "energy", ["lpg", "cooking gas"],
                     '<rect x="20" y="4" width="24" height="8" rx="2" fill="#64748b"/><rect x="16" y="12" width="32" height="46" rx="12" fill="#2563eb"/><rect x="16" y="30" width="32" height="6" fill="#f8fafc"/>'),
    # ---------------------------------------------------------------- motor
    "motor-oil": ("Motor oil", "motor", ["engine oil", "lubricant", "oil can", "gear oil"],
                  '<path d="M14 18h30l6 8v30H14z" fill="#ca8a04"/><rect x="34" y="8" width="10" height="10" rx="1" fill="#334155"/>'
                  '<path d="M18 26h22v18H18z" fill="#fef3c7"/><path d="M29 30c-3 4-4 6-4 8a4 4 0 0 0 8 0c0-2-1-4-4-8z" fill="#92400e"/>'),
    "tyre": ("Tyre", "motor", ["tire", "wheel"],
             '<circle cx="32" cy="32" r="26" fill="#1f2937"/><circle cx="32" cy="32" r="13" fill="#94a3b8"/><circle cx="32" cy="32" r="4" fill="#475569"/>'
             '<circle cx="32" cy="32" r="22" fill="none" stroke="#374151" stroke-width="2" stroke-dasharray="4 4"/>'),
    "car": ("Car", "motor", ["vehicle", "sedan", "saloon"],
            '<path d="M6 40v-8l6-2 8-10h22l10 10 6 2v8z" fill="#0f766e"/><path d="M22 22h8v8H15zM34 22h7l7 8H34z" fill="#a5f3fc"/>'
            '<circle cx="18" cy="42" r="6" fill="#1f2937"/><circle cx="46" cy="42" r="6" fill="#1f2937"/><circle cx="18" cy="42" r="2" fill="#cbd5e1"/><circle cx="46" cy="42" r="2" fill="#cbd5e1"/>'),
    "pickup": ("Pickup / truck", "motor", ["bakkie", "pick-up", "lorry"],
               '<path d="M4 40V28h28V18h14l8 10h6v12z" fill="#b91c1c"/><path d="M36 21h8l5 7H36z" fill="#a5f3fc"/>'
               '<circle cx="16" cy="42" r="6" fill="#1f2937"/><circle cx="48" cy="42" r="6" fill="#1f2937"/>'),
    "minibus": ("Minibus", "motor", ["bus", "van", "matola"],
                '<rect x="4" y="16" width="56" height="26" rx="5" fill="#f8fafc" stroke="#475569" stroke-width="2"/>'
                + "".join(f'<rect x="{8 + i * 12}" y="20" width="9" height="9" rx="1" fill="#7dd3fc"/>' for i in range(4))
                + '<rect x="4" y="32" width="56" height="3" fill="#0ea5e9"/><circle cx="16" cy="44" r="6" fill="#1f2937"/><circle cx="48" cy="44" r="6" fill="#1f2937"/>'),
    "motorbike": ("Motorbike", "motor", ["motorcycle", "kabaza"],
                  '<circle cx="14" cy="44" r="9" fill="none" stroke="#1f2937" stroke-width="4"/><circle cx="50" cy="44" r="9" fill="none" stroke="#1f2937" stroke-width="4"/>'
                  '<path d="M14 44l12-14h14l10 14M40 30l-4-10h-6" fill="none" stroke="#dc2626" stroke-width="4" stroke-linejoin="round"/><path d="M24 26h12" stroke="#1f2937" stroke-width="5"/>'),
    "bicycle": ("Bicycle", "motor", ["bike", "njinga"],
                '<circle cx="14" cy="42" r="10" fill="none" stroke="#334155" stroke-width="3"/><circle cx="50" cy="42" r="10" fill="none" stroke="#334155" stroke-width="3"/>'
                '<path d="M14 42l10-18h18l8 18M24 24l8 18h10M40 18h6" fill="none" stroke="#16a34a" stroke-width="3" stroke-linejoin="round"/>'),
    "spark-plug": ("Spark plug", "motor", ["spare parts", "auto parts"],
                   '<rect x="28" y="4" width="8" height="10" fill="#64748b"/><rect x="24" y="14" width="16" height="20" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/>'
                   '<path d="M24 34h16v8H24z" fill="#64748b"/><rect x="29" y="42" width="6" height="10" fill="#94a3b8"/><path d="M32 52v6h6" fill="none" stroke="#475569" stroke-width="2"/>'),
    "car-key": ("Car key", "motor", ["key", "car hire", "rental"],
                '<circle cx="20" cy="32" r="12" fill="#334155"/><circle cx="20" cy="32" r="4" fill="#f8fafc"/><path d="M32 30h24v6h-4v6h-6v-6H32z" fill="#94a3b8"/>'),
    "fuel-pump": ("Fuel", "motor", ["petrol", "diesel", "filling station"],
                  '<rect x="12" y="10" width="26" height="46" rx="3" fill="#16a34a"/><rect x="16" y="14" width="18" height="12" rx="1" fill="#dcfce7"/>'
                  '<path d="M38 22h6l6 8v18a3 3 0 0 1-6 0V36h-6" fill="none" stroke="#334155" stroke-width="3"/>'),
    # --------------------------------------------------------------- drinks
    "beer-bottle": ("Beer bottle", "drinks", ["beer", "lager", "bottle"],
                    '<path d="M28 4h8v12c0 3 6 6 6 14v26a4 4 0 0 1-4 4H26a4 4 0 0 1-4-4V30c0-8 6-11 6-14z" fill="#92400e"/>'
                    '<rect x="22" y="32" width="20" height="14" fill="#fde68a"/><rect x="28" y="4" width="8" height="3" fill="#facc15"/>'),
    "beer-can": ("Can", "drinks", ["canned beer", "soda can", "soft drink can"],
                 '<path d="M20 10h24l2 4v36l-2 4H20l-2-4V14z" fill="#dc2626"/><path d="M18 22h28v18H18z" fill="#f8fafc"/><rect x="22" y="6" width="20" height="4" rx="1" fill="#94a3b8"/>'),
    "wine-bottle": ("Wine", "drinks", ["wine bottle", "red wine"],
                    '<path d="M28 4h8v16c0 4 6 6 6 12v24a4 4 0 0 1-4 4H26a4 4 0 0 1-4-4V32c0-6 6-8 6-12z" fill="#7f1d1d"/><rect x="24" y="36" width="16" height="12" fill="#fef3c7"/>'),
    "spirit-bottle": ("Spirits", "drinks", ["whisky", "gin", "vodka", "brandy", "spirit"],
                      '<rect x="28" y="4" width="8" height="10" fill="#1f2937"/><path d="M24 14h16l4 6v36a3 3 0 0 1-3 3H23a3 3 0 0 1-3-3V20z" fill="#b45309" opacity=".9"/>'
                      '<rect x="22" y="30" width="20" height="16" fill="#f8fafc"/><path d="M26 36h12M28 40h8" stroke="#334155" stroke-width="1.5"/>'),
    "sachet": ("Sachet", "drinks", ["satchet", "spirit sachet", "jilijili"],
               '<path d="M16 8h32v48H16z" fill="#0ea5e9"/><path d="M16 8l4 4 4-4 4 4 4-4 4 4 4-4 4 4 4-4M16 56l4-4 4 4 4-4 4 4 4-4 4 4 4-4 4 4" fill="none" stroke="#f8fafc" stroke-width="1.5"/>'
               '<rect x="22" y="24" width="20" height="14" rx="2" fill="#f8fafc"/>'),
    "crate": ("Crate", "drinks", ["beer crate", "case"],
              '<rect x="6" y="20" width="52" height="34" rx="3" fill="#dc2626"/><rect x="12" y="26" width="40" height="8" rx="3" fill="#7f1d1d"/>'
              + "".join(f'<circle cx="{14 + i * 9}" cy="16" r="4" fill="#92400e"/>' for i in range(5))),
    "glass": ("Glass", "drinks", ["mug", "tot", "shot", "drink"],
              '<path d="M16 10h32l-4 44H20z" fill="#e0f2fe" stroke="#64748b" stroke-width="2"/><path d="M18 24h28l-3 30H21z" fill="#f59e0b"/><path d="M18 24h28" stroke="#fef3c7" stroke-width="4"/>'),
    "soft-drink": ("Soft drink", "drinks", ["soda", "fizzy drink", "minerals"],
                   '<path d="M27 4h10v8c0 2 5 4 5 10v4c-2 2-2 6 0 8v20a4 4 0 0 1-4 4H26a4 4 0 0 1-4-4V34c2-2 2-6 0-8v-4c0-6 5-8 5-10z" fill="#16a34a" opacity=".85"/>'
                   '<rect x="22" y="36" width="20" height="10" fill="#f8fafc"/>'),
    "water-bottle": ("Water", "drinks", ["bottled water", "mineral water"],
                     '<rect x="27" y="4" width="10" height="6" fill="#2563eb"/><path d="M26 10h12c4 4 6 6 6 12v32a4 4 0 0 1-4 4H24a4 4 0 0 1-4-4V22c0-6 2-8 6-12z" fill="#bfdbfe" stroke="#60a5fa" stroke-width="2"/>'
                     '<rect x="20" y="30" width="24" height="10" fill="#2563eb"/>'),
    # ------------------------------------------------------------- pharmacy
    "pills": ("Tablets", "pharmacy", ["pills", "blister pack", "medicine", "tablets"],
              '<rect x="10" y="10" width="44" height="44" rx="6" fill="#e2e8f0" stroke="#94a3b8" stroke-width="2"/>'
              + "".join(f'<circle cx="{20 + c * 12}" cy="{20 + r * 12}" r="4" fill="#f8fafc" stroke="#38bdf8" stroke-width="2"/>' for r in range(3) for c in range(3))),
    "capsule": ("Capsule", "pharmacy", ["capsules", "antibiotic"],
                '<g transform="rotate(-40 32 32)"><rect x="12" y="23" width="40" height="18" rx="9" fill="#f8fafc" stroke="#475569" stroke-width="2"/><path d="M32 23h11a9 9 0 0 1 0 18H32z" fill="#ef4444"/></g>'),
    "syrup": ("Syrup", "pharmacy", ["cough syrup", "mixture", "suspension"],
              '<rect x="26" y="4" width="12" height="8" rx="1" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><path d="M22 12h20l4 8v34a4 4 0 0 1-4 4H22a4 4 0 0 1-4-4V20z" fill="#92400e" opacity=".85"/>'
              '<rect x="20" y="28" width="24" height="16" fill="#f8fafc"/><path d="M30 32h4v3h3v4h-3v3h-4v-3h-3v-4h3z" fill="#16a34a"/>'),
    "cream-tube": ("Cream / ointment", "pharmacy", ["ointment", "lotion", "cosmetics", "cream"],
                   '<path d="M20 6h24l-2 40H22z" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><rect x="26" y="46" width="12" height="12" rx="2" fill="#ec4899"/><rect x="20" y="18" width="24" height="10" fill="#fbcfe8"/>'),
    "first-aid": ("First aid", "pharmacy", ["bandage", "first aid kit", "plaster"],
                  '<rect x="8" y="16" width="48" height="38" rx="5" fill="#f8fafc" stroke="#dc2626" stroke-width="3"/><path d="M26 10h12v6H26z" fill="none" stroke="#dc2626" stroke-width="3"/>'
                  '<path d="M28 24h8v8h8v8h-8v8h-8v-8h-8v-8h8z" fill="#dc2626"/>'),
    "thermometer": ("Thermometer", "pharmacy", ["medical device"],
                    '<rect x="27" y="6" width="10" height="38" rx="5" fill="#f8fafc" stroke="#64748b" stroke-width="2"/><circle cx="32" cy="48" r="9" fill="#ef4444"/><rect x="30" y="20" width="4" height="26" fill="#ef4444"/>'),
    "perfume": ("Perfume", "pharmacy", ["fragrance", "body spray", "cologne"],
                '<rect x="27" y="6" width="10" height="8" fill="#a16207"/><rect x="16" y="14" width="32" height="42" rx="8" fill="#c4b5fd" opacity=".9"/><rect x="22" y="28" width="20" height="12" rx="2" fill="#f8fafc"/>'),
    # -------------------------------------------------------------- grocery
    "bread": ("Bread", "grocery", ["loaf", "buns"],
              '<path d="M8 30c0-12 10-16 24-16s24 4 24 16c0 3-2 4-4 4v18H12V34c-2 0-4-1-4-4z" fill="#d97706"/><path d="M20 22l4 8M30 20l3 9M40 22l3 8" stroke="#fde68a" stroke-width="2.5" stroke-linecap="round"/>'),
    "cooking-oil": ("Cooking oil", "grocery", ["oil", "vegetable oil", "sunflower oil"],
                    '<rect x="27" y="4" width="10" height="6" fill="#dc2626"/><path d="M24 10h16l4 10v34a4 4 0 0 1-4 4H24a4 4 0 0 1-4-4V20z" fill="#facc15" opacity=".9"/><rect x="20" y="30" width="24" height="12" fill="#f8fafc"/>'),
    "flour-bag": ("Flour / maize meal", "grocery", ["ufa", "flour", "maize meal", "sugar", "rice bag"],
                  '<path d="M16 10h32l3 46H13z" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><path d="M16 10l4-4 4 4 4-4 4 4 4-4 4 4 4-4 4 4" fill="none" stroke="#94a3b8" stroke-width="1.5"/>'
                  '<rect x="18" y="24" width="28" height="16" rx="2" fill="#16a34a"/><circle cx="32" cy="32" r="5" fill="#facc15"/>'),
    "soap": ("Soap", "grocery", ["bar soap", "detergent", "washing powder"],
             '<rect x="10" y="22" width="44" height="26" rx="8" fill="#a5f3fc" stroke="#0891b2" stroke-width="2"/><circle cx="46" cy="16" r="4" fill="none" stroke="#0891b2" stroke-width="2"/><circle cx="38" cy="10" r="2.5" fill="none" stroke="#0891b2" stroke-width="1.5"/>'),
    "tea": ("Tea / coffee", "grocery", ["tea leaves", "coffee", "teabags"],
            '<path d="M12 22h34v14a17 17 0 0 1-34 0z" fill="#f8fafc" stroke="#64748b" stroke-width="2"/><path d="M46 26h4a6 6 0 0 1 0 12h-4" fill="none" stroke="#64748b" stroke-width="3"/>'
            '<path d="M22 8c-2 4 2 6 0 10M32 8c-2 4 2 6 0 10" fill="none" stroke="#94a3b8" stroke-width="2"/><rect x="14" y="24" width="30" height="6" fill="#92400e"/>'),
    "salt": ("Salt / spices", "grocery", ["spices", "seasoning", "salt"],
             '<path d="M22 14h20l-2-6H24z" fill="#94a3b8"/><path d="M22 14h20v40a4 4 0 0 1-4 4H26a4 4 0 0 1-4-4z" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/>'
             '<circle cx="28" cy="11" r="1" fill="#334155"/><circle cx="32" cy="11" r="1" fill="#334155"/><circle cx="36" cy="11" r="1" fill="#334155"/><rect x="22" y="28" width="20" height="12" fill="#ef4444"/>'),
    "milk": ("Milk", "grocery", ["dairy", "chambiko", "yoghurt"],
             '<path d="M22 6h20v8l4 8v34H18V22l4-8z" fill="#f8fafc" stroke="#60a5fa" stroke-width="2"/><path d="M18 34h28v12H18z" fill="#60a5fa"/>'),
    "meat-cut": ("Meat", "grocery", ["beef", "steak", "meat", "nyama"],
                 '<path d="M14 26c4-14 30-16 38-4 6 10-2 26-16 28-14 2-26-8-22-24z" fill="#dc2626"/><path d="M20 30c4-8 22-10 28-2" fill="none" stroke="#fecaca" stroke-width="3"/><circle cx="40" cy="36" r="4" fill="#fef2f2"/>'),
    "sausage": ("Sausages", "grocery", ["boerewors", "russians", "processed meat"],
                '<path d="M8 40c10 6 22 6 34-2s14-16 14-16" fill="none" stroke="#b45309" stroke-width="10" stroke-linecap="round"/><path d="M14 30c8 4 18 4 26-2" fill="none" stroke="#c2410c" stroke-width="8" stroke-linecap="round"/>'),
    "fish": ("Fish", "grocery", ["chambo", "usipa", "kapenta", "dried fish"],
             '<path d="M8 32c10-14 30-14 40 0-10 14-30 14-40 0z" fill="#38bdf8"/><path d="M48 32l10-10v20z" fill="#0284c7"/><circle cx="18" cy="30" r="2.5" fill="#0f172a"/>'),
    "eggs": ("Eggs", "grocery", ["egg tray", "mazira"],
             '<rect x="6" y="36" width="52" height="16" rx="3" fill="#d6d3d1"/>' + "".join(f'<ellipse cx="{15 + i * 11}" cy="34" rx="5" ry="7" fill="#fef3c7" stroke="#d97706" stroke-width="1.5"/>' for i in range(4))),
    # ------------------------------------------------------------------ gym
    "dumbbell": ("Dumbbell", "fitness", ["weights", "gym equipment"],
                 '<rect x="20" y="29" width="24" height="6" fill="#475569"/><rect x="8" y="18" width="8" height="28" rx="2" fill="#1f2937"/><rect x="16" y="22" width="5" height="20" rx="1" fill="#334155"/>'
                 '<rect x="48" y="18" width="8" height="28" rx="2" fill="#1f2937"/><rect x="43" y="22" width="5" height="20" rx="1" fill="#334155"/>'),
    "kettlebell": ("Kettlebell", "fitness", [],
                   '<path d="M24 22v-6a8 8 0 0 1 16 0v6" fill="none" stroke="#1f2937" stroke-width="5"/><circle cx="32" cy="38" r="18" fill="#1f2937"/><rect x="28" y="34" width="8" height="8" rx="1" fill="#f97316"/>'),
    "membership-card": ("Membership", "fitness", ["membership card", "subscription", "pass"],
                        '<rect x="6" y="14" width="52" height="36" rx="5" fill="#dc2626"/><rect x="6" y="22" width="52" height="6" fill="#7f1d1d"/>'
                        '<circle cx="18" cy="40" r="5" fill="#fecaca"/><path d="M28 38h20M28 43h14" stroke="#fecaca" stroke-width="2.5"/>'),
    "football": ("Football", "fitness", ["soccer ball", "ball", "netball"],
                 '<circle cx="32" cy="32" r="24" fill="#f8fafc" stroke="#1f2937" stroke-width="2.5"/><path d="M32 22l9 7-3 11h-12l-3-11z" fill="#1f2937"/>'
                 '<path d="M32 22V9M41 29l12-4M38 40l7 10M26 40l-7 10M23 29l-12-4" stroke="#1f2937" stroke-width="2"/>'),
    # ------------------------------------------------------------- services
    "consultancy": ("Consultancy", "services", ["consulting", "advisory", "professional services", "briefcase"],
                    '<rect x="8" y="20" width="48" height="34" rx="4" fill="#2563eb"/><path d="M24 20v-6a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v6" fill="none" stroke="#1e3a8a" stroke-width="3"/>'
                    '<rect x="8" y="32" width="48" height="4" fill="#1e3a8a"/><rect x="28" y="30" width="8" height="8" rx="1" fill="#fbbf24"/>'),
    "haircut": ("Salon / barber", "services", ["barber", "salon", "hair", "scissors"],
                '<circle cx="18" cy="46" r="7" fill="none" stroke="#334155" stroke-width="3"/><circle cx="34" cy="50" r="7" fill="none" stroke="#334155" stroke-width="3"/>'
                '<path d="M22 40 48 8M30 44 46 14" stroke="#94a3b8" stroke-width="4" stroke-linecap="round"/><rect x="44" y="30" width="6" height="28" rx="2" fill="#ec4899"/>'),
    "repair": ("Repairs", "services", ["repair", "fixing", "maintenance", "technician", "phone repair"],
               '<path d="M40 8a12 12 0 0 0-11 16L10 43a5 5 0 0 0 7 7l19-19A12 12 0 0 0 52 20l-7 7-6-2-2-6 7-7c-1-2-3-4-4-4z" fill="#64748b"/>'),
    "cleaning": ("Cleaning", "services", ["cleaning services", "laundry", "spray"],
                 '<path d="M24 22h16l4 10v24H20V32z" fill="#22d3ee"/><path d="M26 10h10v12H26z" fill="#0891b2"/><path d="M36 12h10l-4 6h-6" fill="#0891b2"/>'
                 '<circle cx="52" cy="10" r="2" fill="#67e8f9"/><circle cx="54" cy="18" r="1.5" fill="#67e8f9"/>'),
    "tailoring": ("Tailoring", "services", ["tailor", "sewing", "needle and thread"],
                  '<path d="M14 50 50 14" stroke="#64748b" stroke-width="3" stroke-linecap="round"/><ellipse cx="48" cy="16" rx="2" ry="4" transform="rotate(45 48 16)" fill="#f8fafc" stroke="#64748b" stroke-width="1.5"/>'
                  '<path d="M48 16c-14 2-6 20-22 22s-12 14-12 14" fill="none" stroke="#dc2626" stroke-width="2.5"/>'),
    "car-wash": ("Car wash", "services", ["carwash", "valet"],
                 '<path d="M6 46v-6l6-2 6-8h22l8 8 6 2v6z" fill="#0ea5e9"/><circle cx="18" cy="48" r="5" fill="#1f2937"/><circle cx="46" cy="48" r="5" fill="#1f2937"/>'
                 '<path d="M18 10c-3 5-4 7-4 9a4 4 0 0 0 8 0c0-2-1-4-4-9zM34 6c-3 5-4 7-4 9a4 4 0 0 0 8 0c0-2-1-4-4-9zM48 12c-3 5-4 7-4 9a4 4 0 0 0 8 0c0-2-1-4-4-9z" fill="#38bdf8"/>'),
    "printing": ("Printing", "services", ["printer", "photocopy", "stationery"],
                 '<rect x="18" y="6" width="28" height="16" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><rect x="8" y="22" width="48" height="22" rx="4" fill="#475569"/>'
                 '<rect x="18" y="38" width="28" height="20" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><circle cx="48" cy="30" r="2" fill="#22c55e"/>'),
    "training": ("Training", "services", ["school", "lessons", "tuition", "education"],
                 '<path d="M4 24 32 12l28 12-28 12z" fill="#1e3a8a"/><path d="M16 30v12c0 4 8 8 16 8s16-4 16-8V30l-16 7z" fill="#2563eb"/><path d="M56 26v16" stroke="#fbbf24" stroke-width="3"/>'),
    "photography": ("Photography", "services", ["camera", "photo studio"],
                    '<path d="M6 20h12l4-6h20l4 6h12v32H6z" fill="#334155"/><circle cx="32" cy="35" r="11" fill="#94a3b8"/><circle cx="32" cy="35" r="6" fill="#1f2937"/>'),
    "delivery": ("Delivery", "services", ["transport", "courier", "logistics"],
                 '<rect x="4" y="18" width="34" height="24" rx="2" fill="#f97316"/><path d="M38 24h12l8 10v8H38z" fill="#c2410c"/><path d="M42 27h7l5 7H42z" fill="#fed7aa"/>'
                 '<circle cx="16" cy="44" r="6" fill="#1f2937"/><circle cx="48" cy="44" r="6" fill="#1f2937"/>'),
    "farm-produce": ("Farm produce", "services", ["farming", "agriculture", "harvest", "crops"],
                     '<path d="M8 40h48l-6 16H14z" fill="#a16207"/><circle cx="20" cy="36" r="7" fill="#ef4444"/><circle cx="32" cy="32" r="8" fill="#facc15"/><circle cx="44" cy="36" r="7" fill="#22c55e"/>'
                     '<path d="M32 24v-8M32 18c4-4 8-4 10-2" fill="none" stroke="#15803d" stroke-width="2.5"/>'),
    # ------------------------------------------------------------ payments
    "cash": ("Cash", "payments", ["banknote", "kwacha", "money", "notes"],
             '<rect x="4" y="16" width="56" height="32" rx="4" fill="#16a34a"/><rect x="8" y="20" width="48" height="24" rx="2" fill="none" stroke="#bbf7d0" stroke-width="1.5"/>'
             '<circle cx="32" cy="32" r="8" fill="#bbf7d0"/><path d="M32 27v10M29 30h5a2 2 0 0 1 0 4h-4" fill="none" stroke="#15803d" stroke-width="2"/>'),
    "coins": ("Coins", "payments", ["change", "coin"],
              '<ellipse cx="26" cy="44" rx="16" ry="6" fill="#ca8a04"/><rect x="10" y="34" width="32" height="10" fill="#ca8a04"/><ellipse cx="26" cy="34" rx="16" ry="6" fill="#facc15"/>'
              '<ellipse cx="40" cy="26" rx="16" ry="6" fill="#facc15" stroke="#ca8a04" stroke-width="2"/>'),
    "bank": ("Bank", "payments", ["bank transfer", "bank deposit", "eft"],
             '<path d="M6 24 32 8l26 16z" fill="#1e3a8a"/><rect x="8" y="24" width="48" height="4" fill="#1e3a8a"/>'
             + "".join(f'<rect x="{12 + i * 11}" y="30" width="6" height="18" fill="#3b82f6"/>' for i in range(4))
             + '<rect x="6" y="50" width="52" height="6" rx="1" fill="#1e3a8a"/>'),
    "card": ("Card", "payments", ["debit card", "visa", "mastercard", "pos"],
             '<rect x="4" y="14" width="56" height="36" rx="5" fill="#334155"/><rect x="4" y="22" width="56" height="7" fill="#0f172a"/><rect x="10" y="36" width="10" height="7" rx="1" fill="#fbbf24"/>'),
    "mobile-money": ("Mobile money", "payments", ["momo", "mobile wallet", "send money"],
                     '<rect x="14" y="4" width="26" height="56" rx="5" fill="#1e293b"/><rect x="17" y="10" width="20" height="42" rx="2" fill="#a78bfa"/>'
                     '<circle cx="44" cy="40" r="12" fill="#facc15" stroke="#ca8a04" stroke-width="2"/><path d="M44 34v12M41 37h5a2 2 0 0 1 0 4h-4" fill="none" stroke="#854d0e" stroke-width="2"/>'),
    "wallet": ("Wallet", "payments", ["purse", "cash box", "till"],
               '<path d="M8 18h42a6 6 0 0 1 6 6v26a6 6 0 0 1-6 6H8z" fill="#7c2d12"/><path d="M8 18l34-8 4 8" fill="#c2410c"/><rect x="40" y="30" width="16" height="12" rx="3" fill="#c2410c"/><circle cx="47" cy="36" r="2" fill="#fde68a"/>'),
    "credit": ("Credit / owing", "payments", ["debt", "on account", "ngongole", "credit sale"],
               '<rect x="12" y="6" width="40" height="52" rx="4" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><path d="M20 18h24M20 26h24M20 34h14" stroke="#94a3b8" stroke-width="2.5"/>'
               '<circle cx="42" cy="46" r="9" fill="#f59e0b"/><path d="M42 41v6l3 2" fill="none" stroke="#f8fafc" stroke-width="2"/>'),
    "layby": ("Layby", "payments", ["lay-by", "deposit", "pay later", "installments"],
              '<rect x="8" y="12" width="48" height="44" rx="4" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/><rect x="8" y="12" width="48" height="10" fill="#7c3aed"/>'
              '<rect x="14" y="30" width="10" height="8" rx="1" fill="#22c55e"/><rect x="27" y="30" width="10" height="8" rx="1" fill="#22c55e"/><rect x="40" y="30" width="10" height="8" rx="1" fill="#e2e8f0"/>'
              '<rect x="14" y="42" width="10" height="8" rx="1" fill="#e2e8f0"/>'),
    # ---------------------------------------------------------- app icons (line style, currentColor)
    "app-dashboard": ("Dashboard", "app", ["home", "overview"],
                      '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round"><rect x="8" y="8" width="20" height="24" rx="3"/><rect x="36" y="8" width="20" height="14" rx="3"/><rect x="8" y="40" width="20" height="16" rx="3"/><rect x="36" y="30" width="20" height="26" rx="3"/></g>'),
    "app-stock-in": ("Stock in", "app", ["receive stock", "scan in", "purchases"],
                     '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 24 32 12l24 12v24L32 60 8 48z"/><path d="M8 24l24 12 24-12M32 36v24"/><path d="M32 4v14M26 12l6 6 6-6"/></g>'),
    "app-sell": ("Sell", "app", ["sale", "checkout", "point of sale", "pos"],
                 '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8h8l6 34h32l6-24H16"/><circle cx="22" cy="52" r="4"/><circle cx="46" cy="52" r="4"/></g>'),
    "app-reports": ("Reports", "app", ["analytics", "statistics", "charts"],
                    '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round"><path d="M8 8v48h48"/><path d="M18 44V32M30 44V20M42 44V28M54 44V14"/></g>'),
    "app-customers": ("Customers", "app", ["clients", "debtors", "contacts"],
                      '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round"><circle cx="24" cy="22" r="9"/><path d="M8 54c0-10 7-16 16-16s16 6 16 16"/><circle cx="46" cy="24" r="7"/><path d="M44 38c8 0 12 6 12 14"/></g>'),
    "app-staff": ("Staff / team", "app", ["employees", "agents", "team", "users"],
                  '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round"><circle cx="32" cy="18" r="9"/><path d="M14 56c0-12 8-20 18-20s18 8 18 20"/><path d="M26 36l6 8 6-8"/></g>'),
    "app-settings": ("Settings", "app", ["preferences", "configuration", "make it yours"],
                     '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round"><circle cx="32" cy="32" r="9"/><path d="M32 6v8M32 50v8M6 32h8M50 32h8M13.6 13.6l5.6 5.6M44.8 44.8l5.6 5.6M13.6 50.4l5.6-5.6M44.8 19.2l5.6-5.6"/></g>'),
    "app-wallet": ("Cash & Bank", "app", ["money", "wallet", "accounts"],
                   '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round"><path d="M8 16h44a4 4 0 0 1 4 4v32a4 4 0 0 1-4 4H8z"/><path d="M8 16l36-8v8"/><path d="M40 30h16v12H40z"/></g>'),
    "app-expenses": ("Expenses", "app", ["costs", "spending", "bills"],
                     '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h36v56l-6-4-6 4-6-4-6 4-6-4-6 4z"/><path d="M22 18h20M22 28h20M22 38h12"/></g>'),
    "app-receipt": ("Receipt", "app", ["invoice", "slip"],
                    '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h36v56l-6-4-6 4-6-4-6 4-6-4-6 4z"/><path d="M24 20h16M24 30h16M30 40h10"/></g>'),
    "app-target": ("Targets", "app", ["goal", "milestone", "progress"],
                   '<g fill="none" stroke="currentColor" stroke-width="4"><circle cx="32" cy="32" r="24"/><circle cx="32" cy="32" r="14"/><circle cx="32" cy="32" r="4" fill="currentColor"/></g>'),
    "app-credit-readiness": ("Financial readiness", "app", ["credit readiness", "loan readiness", "financing"],
                             '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M32 4 8 14v16c0 14 10 24 24 30 14-6 24-16 24-30V14z"/><path d="M22 32l7 7 13-14"/></g>'),
    "store-awning": ("Corner shop", "app", [],
                     '<ellipse cx="32" cy="56" rx="30" ry="4" fill="#131632" opacity=".4"/>'
                     '<circle cx="35" cy="30" r="26" fill="#ffc876"/>'
                     '<path fill="#fff4be" d="M7 7l1.4 4.6L13 13l-4.6 1.4L7 19l-1.4-4.6L1 13l4.6-1.4zM57 5l1 3 3 1-3 1-1 3-1-3-3-1 3-1z"/>'
                     '<rect x="10" y="20" width="44" height="35" rx="2" fill="#ffe1b4"/>'
                     '<path fill="#ffba74" d="M10 23h44v10H10z"/><rect x="15" y="33" width="20" height="14" rx="1.5" fill="#283052"/>'
                     '<path d="M17 35h16v10H17z" fill="#78e3da"/><path d="M22 35h4l-6 10h-3zm7 0h2l-6 10h-2z" fill="#d5fff6"/>'
                     '<rect x="38" y="33" width="12" height="22" rx="1" fill="#20575f"/><path fill="#53c9be" d="M40 35h8v11h-8z"/>'
                     '<circle cx="41" cy="49" r="1" fill="#ffdb8e"/><rect x="13" y="46" width="24" height="2.5" rx="1" fill="#fa7532"/>'
                     '<path d="M8 54h48v2H8z" fill="#ee9761"/><path fill="#fff9dc" d="M12 14h40l5 10H7z"/>'
                     '<path fill="#ff762d" d="M12 14h8l-3 10H7zm16 0h8l1 10H27zm16 0h8l5 10H47z"/>'
                     '<path fill="#f14516" d="M7 24h10v2a5 5 0 0 1-10 0zm20 0h10v2a5 5 0 0 1-10 0zm20 0h10v2a5 5 0 0 1-10 0z"/>'
                     '<path fill="#fff5d3" d="M17 24h10v2a5 5 0 0 1-10 0zm20 0h10v2a5 5 0 0 1-10 0z"/>'
                     '<rect x="11" y="12" width="42" height="3" rx="1.5" fill="#fff5d3"/>'
                     '<path fill="#169383" d="M7 48Q-1 42 3 39q4 0 5 6 0-13 4-10 3 2-2 10 8-7 6-1l-6 5z"/>'
                     '<path d="M4 47h10l-1 9H5z" fill="#ff864a"/><path fill="#ffc546" d="M49 44h12v12H49z"/>'
                     '<path fill="#ffedb4" d="M53 44h4v5h-4z"/><path fill="#f08d17" d="M49 53h12v3H49z"/>'),
    "app-marketplace": ("Marketplace", "app", ["shop", "storefront", "online store"],
                        '<g fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round"><path d="M6 24 12 8h40l6 16"/><path d="M6 24c0 5 4 8 9 8s9-3 9-8c0 5 4 8 8 8s8-3 8-8c0 5 4 8 9 8s9-3 9-8"/><path d="M10 32v24h44V32M26 56V42h12v14"/></g>'),
}

from .svg_sources_more import MORE as _MORE  # noqa: E402

ILLUSTRATIONS.update(_MORE)

from .svg_clothing_types import CLOTHING_TYPES as _CLOTHING_TYPES  # noqa: E402

ILLUSTRATIONS.update(_CLOTHING_TYPES)

# Household goods used in the General Store catalogue, till and stock lists.
ILLUSTRATIONS.update({
    "bed-frame": ("Bed frame", "furniture", ["bed", "bunk bed", "headboard"],
        '<rect x="9" y="8" width="46" height="32" rx="7" fill="#92462d"/>'
        '<rect x="13" y="12" width="38" height="20" rx="4" fill="#d28857"/>'
        '<path d="M10 25h44l7 18H3z" fill="#9ed5fe"/>'
        '<g fill="#fffbec"><rect x="14" y="19" width="17" height="10" rx="3"/>'
        '<rect x="33" y="19" width="17" height="10" rx="3"/></g>'
        '<path d="M9 31h46l6 13H3z" fill="#4274d8"/><path d="M8 33h48" stroke="#719dff" stroke-width="4"/>'
        '<path d="M4 42h56v15h-5v-6H9v6H4z" fill="#874425"/><rect x="2" y="40" width="60" height="9" rx="3" fill="#ce7648"/>'),
    "sofa": ("Sofa", "furniture", ["couch", "sofa set", "lounge suite", "settee"],
        '<path d="M10 46v9m44-9v9" stroke="#793a20" stroke-width="5"/>'
        '<rect x="8" y="11" width="48" height="32" rx="10" fill="#075862"/>'
        '<rect x="11" y="14" width="20" height="23" rx="6" fill="#169b95"/>'
        '<rect x="33" y="14" width="20" height="23" rx="6" fill="#169b95"/>'
        '<rect x="9" y="34" width="46" height="10" rx="5" fill="#52c9b9"/>'
        '<path d="M3 33a6 6 0 0112 0v10h34V33a6 6 0 0112 0v12q0 6-6 6H9q-6 0-6-6z" fill="#087773"/>'
        '<path d="M15 25l11-3 3 12-11 2z" fill="#ffca61"/>'),
    "wood-chair": ("Chair", "furniture", ["dining chair", "office chair", "stool", "plastic chair"],
        '<path d="M15 7v49m32-49v49M15 12h32M25 12v25m12-25v25" stroke="#8a4328" stroke-width="5" stroke-linecap="round"/>'
        '<path d="M13 34h38l4 9H9z" fill="#f5bd79"/><rect x="9" y="40" width="46" height="6" rx="2" fill="#bc672f"/>'
        '<rect x="12" y="6" width="38" height="17" rx="4" fill="#d88849"/>'),
    "wood-table": ("Dining table", "furniture", ["table", "dining set", "desk", "reception counter"],
        '<path d="M10 30v23m44-23v23M18 21v24m28-24v24" stroke="#733b27" stroke-width="6" stroke-linecap="round"/>'
        '<path d="M4 28h56v8H4z" fill="#a04f2b"/><path d="M4 28l8-15h40l8 15z" fill="#eda66c"/>'
        '<path d="M12 23h40" stroke="#db8854" stroke-width="2"/>'),
    "wardrobe": ("Wardrobe", "furniture", ["cupboard", "cabinet", "chest of drawers", "bookshelf", "shoe rack"],
        '<path fill="#7d3d25" d="M11 6h42v53h-6v-4H17v4h-6z"/>'
        '<path fill="#ca7843" d="M13 9h18v42H13zM33 9h18v42H33z"/>'
        '<path fill="#edab6c" d="M16 12h12v36H16zM36 12h12v36H36z"/>'
        '<path d="M27 26v8m10-8v8M10 6h44" stroke="#793c20" stroke-width="3" stroke-linecap="round"/>'),
    "mattress": ("Mattress", "furniture", ["foam mattress", "spring mattress"],
        '<rect x="4" y="28" width="56" height="19" rx="5" fill="#4468c5"/>'
        '<path d="M5 29l10-15h34l10 15v6H5z" fill="#c6dbff"/>'
        '<path d="M12 25h40M16 19h32M5 37h54" stroke="#fff" stroke-width="3"/>'),
})


# Business-category tiles: (label, colour, glyph id). Colours follow
# inventory.templatetags.identity_tags.VERTICAL_STYLE so a vertical looks the same everywhere.
BUSINESS_TILES = {
    "phones": ("Phones & Electronics", "#4f46e5", "smartphone"),
    "clothing": ("Clothing & Fashion", "#0ea5e9", "tshirt"),
    "liquor": ("Liquor & Bar", "#db2777", "beer-bottle"),
    "pharmacy": ("Pharmacy & Cosmetics", "#059669", "capsule"),
    "grocery": ("Grocery", "#16a34a", "flour-bag"),
    "mixed_retail": ("General Store", "#f97316", "crate"),
    "gym": ("Gym & Fitness", "#dc2626", "dumbbell"),
    "butchery": ("Butchery", "#b91c1c", "meat-cut"),
    "energy": ("Renewable Energy", "#ca8a04", "solar-panel"),
    "farm": ("Farm", "#65a30d", "farm-produce"),
    "car_hire": ("Car Hire", "#0f766e", "car-key"),
    "car_dealer": ("Car Dealer", "#334155", "car"),
    "welding": ("Welding & Fabrication", "#ea580c", "welding-torch"),
    "hardware": ("Hardware", "#78716c", "hammer"),
    "cement": ("Building Materials", "#78716c", "cement-bag"),
    "mobile_money": ("Mobile Money", "#7c3aed", "mobile-money"),
    "consultancy": ("Consultancy", "#2563eb", "consultancy"),
    "jerseys": ("Jerseys & Sportswear", "#0ea5e9", "football"),
    "motor_oils": ("Motor Oils & Spares", "#ca8a04", "motor-oil"),
    "salon": ("Salon & Barber", "#db2777", "haircut"),
    "repairs": ("Repairs", "#64748b", "repair"),
    "transport": ("Transport & Delivery", "#f97316", "delivery"),
    "restaurant": ("Restaurant & Takeaway", "#ea580c", "bread"),
    "stationery": ("Printing & Stationery", "#475569", "stationery-ream"),
    "lubricants": ("Oils & Lubricants", "#ca8a04", "lube-container"),
    "auto_parts": ("Spare Parts", "#475569", "part-brake-disc"),
    "electrical": ("Electrical", "#ca8a04", "wire"),
    "furniture": ("Furniture", "#a16207", "timber"),
    "cleaning": ("Cleaning", "#0891b2", "cleaning"),
    "beauty": ("Cosmetics & Beauty", "#db2777", "perfume"),
    "bakery": ("Cakes & Baking", "#d97706", "bread"),
}


def wrap(inner: str, title: str) -> str:
    from xml.sax.saxutils import escape
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img">'
            f"<title>{escape(title)}</title>{inner}</svg>\n")


def business_tile(kind: str) -> str:
    label, colour, glyph = BUSINESS_TILES[kind]
    inner = ILLUSTRATIONS[glyph][3]
    return wrap(f'<rect width="64" height="64" rx="16" fill="{colour}" opacity=".14"/>'
                f'<g transform="translate(11.2 11.2) scale(.65)">{inner}</g>', label)
