# Clothing: scanner + create once, stock many variants (owner, 2026-12-18)

Adds to the master refinement directive. Condensed:

1. **Scanner** — reuse the Phones scanner engine, camera handling and UX (don't build a worse one), but no
   15-digit IMEI rule for clothing. Formats: EAN-13, EAN-8, UPC, Code 128, Code 39, QR, alphanumeric codes,
   merchant SKUs, manual entry, USB/Bluetooth (keyboard-wedge) scanners. Keep leading zeros. Autofocus,
   torch, continuous scan, beep/vibrate, duplicate-scan guard, fast lookup. Green icons. Works in product
   creation, stock-in, sell, returns and inventory search. Phones' strict IMEI validation must not change.
2. **Parent product + variants** — enter shared details once, add all colour/size rows on one screen, save
   together (e.g. Leather boots: Brown 42 ×10, Red 42 ×5, Black 42 ×5 = 20). Per variant: colour, size, qty,
   cost, price, barcode, SKU; shared prices with optional per-variant overrides.
3. **Bulk stocking modes** — single, multiple colours, multiple sizes, colours × sizes (optional matrix),
   continuous scanning. Duplicate rows, apply price to all, add colours/sizes without restarting. Live total
   quantity, inventory cost, potential revenue, gross profit. Atomic save (no partial or duplicate stock).
4. **Restocking** — scanning/selecting an existing product finds the parent and its variants, shows current
   stock, adds stock and new colours/sizes; history kept; never a duplicate product. After save: add another
   variant · restock another · scan next · view inventory · start selling.
5. **Selling** — unique variant barcode selects that exact variant; a shared barcode asks for colour/size;
   stock deducted from the exact variant; returns restore the exact variant; quantities never merged wrongly.
6. **Visual** — keep the clothing dashboard, jerseys, illustrations, gamified flows; green app icons, swatches,
   premium cards, clear size selectors, big touch targets, mobile first. Not a spreadsheet.
7. **Tests** — 20 boots in 3 colours in one save; colours × sizes; non-IMEI barcodes; continuous scan;
   restock existing; shared vs per-variant prices; duplicate prevention; barcode ambiguity; exact deduction;
   returns; concurrency; merchant/store isolation; mobile; offline where supported. Existing clothing stock
   preserved through migrations. Release through the authorised process.

Starting point: `stock_in_style` (inventory/services/clothing_service.py) already saves one style in several
sizes as size variants through `clothing_sales.receive`; `ClothingVariant` has a unique (product, size, colour).
