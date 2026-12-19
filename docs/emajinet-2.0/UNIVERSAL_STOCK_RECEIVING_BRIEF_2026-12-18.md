# Universal stock receiving (owner, 2026-12-18)

Extends the clothing scanner + variants brief (`docs/clothing/SCANNER_AND_VARIANTS_BRIEF_2026-12-18.md`)
to every inventory vertical. **One shared, configurable stock-receiving engine; no per-vertical copies**
(CLAUDE.md 12, 31).

1. **Modes for every inventory vertical:** single product, multi-product bulk, multi-variant, continuous
   barcode scan, restock existing, create new product while stocking.
2. **Multi-select:** browse/search/filter the catalogue by department or category, select many products
   (selection kept across categories), enter quantity, purchase cost, selling price and the industry's own
   attributes per product, live receiving summary, save the whole batch in one operation.
3. **Industry-aware quantities** (existing rules kept, irrelevant fields never shown):
   liquor crates/bottles/multipacks/cases/shots; clothing colour/size/style variants; phones unique IMEIs
   (mandatory 15-digit IMEI for serialised phones stays), models, accessories; pharmacy batch + expiry +
   units; butchery kg/g; farm bags/kg/litres/tools/equipment; General Store items/packs/cartons/units;
   energy components and kits; others through their existing configuration.
4. **One scanner component** extracted from the Phones scanner (`static/js/em-scan.js` is already the shared
   engine): validation chosen by business + product type (IMEI only for serialised phones), continuous
   scan, autofocus, torch, manual entry, USB/Bluetooth scanners, duplicate detection; a recognised product
   joins the current batch and its quantity can be raised without rescanning; serialised items keep
   per-unit identifier checks.
5. **Stock-receiving record:** supplier, date, supplier invoice ref, products/variants and quantities,
   actual purchase costs, extra procurement costs (transport etc.), receiving employee, store/location,
   notes. Auditable history; no duplicate or partial batches; stock and valuation updated correctly.
6. **Premium mobile-first UI:** searchable product grids, selection ticks, swatches, compact quantity
   controls, persistent batch summary; Liquor/Phones/Clothing quality as the floor; green app icons.
7. **Security:** business and store isolation, backend validation of quantities, prices, identifiers and
   permissions; stock movement history preserved.

Order of work: shared receiving record + engine API (adapters per inventory model) → clothing adapter (the
variants work) → General Store / mixed retail → liquor, pharmacy, butchery, farm, energy, phones (IMEI path
unchanged) → shared UI with multi-select and scanner.
