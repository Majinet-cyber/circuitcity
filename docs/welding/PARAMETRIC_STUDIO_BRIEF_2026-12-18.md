# Welding: parametric fabrication studio (owner, 2026-12-18)

Owner sent reference photos (metal beds, bunk beds, console/coffee/dining tables, office desks, bookshelves,
TV stands, benches; swing gates, sliding slat gates, decorative security doors; 2/4/6/9/12-pane steel
windows, arched, sliding, decorative grille, floor-to-ceiling grid). Turn the design studio
(`inventory/services/welding_cad.py`, today: bed, window grille, gate) into a parametric fabrication platform.
Keep: material calculators, cutting plan, costing, quotes, jobs, money panel, payroll, marketplace.

1. **Library by category** — Windows: single, 2-pane (h/v), 3, 4 (2×2), 6 (2×3, 3×2), 8, 9 (3×3), 12, 16,
   fixed, casement, sliding, awning, arched, French, industrial grid, decorative, security grille, custom
   rows × columns; fixed vs opening sections, frame profiles, glazing, mullions, transoms. **Glass panes are
   not security bars.** Furniture: single/double/queen/king/bunk/platform beds, headboards, console, coffee,
   dining, side, nesting, dressing tables, office desks, TV stands, shoe racks, bookshelves, kitchen
   shelving, wardrobes, benches, chairs, stools, display racks, workshop tables (wood/glass tops, profiles,
   finishes). Gates & doors: single/double swing, sliding, pedestrian, decorative, horizontal slat, vertical
   bar, solid panel, security doors, double doors, French doors, shop grilles. Architectural: stair and
   balcony railings, fencing, carports, canopies, pergolas, tank stands, solar mounts, agricultural frames,
   storage racks, custom. **Load-bearing / overhead designs are marked preliminary, not verified structural
   designs.**
2. **Catalogue art** — original SVGs that look like the real product (not icons), searchable categories,
   steel / glass / wood / painted-metal treatments, green app icons.
3. **Parametric engine** — inputs per design (width, height, depth, length, panes, rows × columns, opening
   sections, profile, wall thickness, glass thickness, frame layout, pattern, supports, finish, material);
   mm / cm / m with correct conversion; editable presets; configurations generated from geometry, not one
   static drawing each.
4. **Views** — front, side, top where relevant, isometric, technical drawing, component view; live update;
   zoom, reset, full screen; finishes (matte black, charcoal, white, bronze, grey, natural steel,
   galvanised, wood, clear / frosted glass) never obscure dimension lines.
5. **Materials** — design-specific: square / rectangular / round tube, angle, flat bar, sheet, glass,
   timber, hinges, handles, locks, fasteners, rods, discs, primer, paint. Merchant's own stock and costs;
   missing prices flagged, never invented.
6. **Cutting plan** — 5.8 m / 6 m / custom lengths: cut list, kerf, waste, reusable offcuts, lengths per
   profile, joint method; visual plan; tested against known examples; weld counts / paint / strength are
   estimates, not guarantees.
7. **Quotes → jobs** — preview, customer, dimensions, materials, labour, transport, finishing,
   installation, margin, total, deposit, balance; **several products in one quote** (e.g. 10 four-pane
   windows + 6 nine-pane + 2 security doors); approved quote → job without re-entry; progress, materials,
   payments, profit; PDF quote and workshop cutting sheet.
8. **Saved designs** — save, duplicate, reuse dimensions, variants, favourites, compare, share customer
   preview, reopen old quotes, edit before approval; quote versions kept.
9. **UI** — Liquor / Phones quality as the floor; big previews, category navigation, clean drawings,
   professional cost summary, fast on mobile, little text.
10. **Tests** — every family: dimensions, panes, quantities, units, cutting, pricing, profit, stock, quote,
    multi-design quote, saved designs, job conversion, tenant isolation, mobile; custom designs say what
    needs manual input. Visual check of every major template. Release through the normal workflow.

Already built (live since a9cb5f1): `welding_cad.py` bed / window / gate with cut list, first-fit stock
plan (kerf 3 mm), sheets per panel, consumables, labour, priced from the workshop's own costs, "Make quote"
→ editable draft; job money (payments, materials used, costs, profit).
