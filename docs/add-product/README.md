# Add product: Pick item → Set prices → Done (General Store)

Route: `/mixed-retail/products/add/`. Replaces the four stacked sections ("Product details",
"Pricing & stock"...) with one task at a time.

## What the merchant does
1. **Pick item.** The department opens with recognisable items. Jerseys lead Clothing & Fashion
   and Sports & Fitness; a shop that chose jerseys (onboarding activity or My catalog focus)
   lands straight on the team grid (Malawi Flames, Nyasa Big Bullets, Mighty Wanderers, Silver
   Strikers, Arsenal, Manchester United, Liverpool, Chelsea first; filters for Malawi clubs,
   International clubs, National teams; aliases such as Bullets, Nomads, Man Utd; **Other team**).
2. **Set prices.** Kit and size (or pack, grade, storage...) are tappable chips; the name builds
   itself ("Arsenal · Home jersey · L"). Two large price inputs, live gross profit and margin,
   a below-cost warning. Season, print and version sit under **More options**; brand, SKU,
   supplier, reorder level and notes under **More details**; **Add opening stock** is optional.
3. **Done.** Check animation, **Add another** (same department and filters) and **Stock in**
   (opens Stock In with that exact product selected). Same prices for more sizes: only the
   sizes the merchant ticks are added. A real count of products added this session.

## Rules kept
- Browsing creates nothing. The only write is Save (`api_save`), locked per business,
  idempotent per save token; an exact match offers Update prices / Stock in instead of a duplicate.
- Unknown cost is not zero cost: goods need a buying price (services need only a fee).
- Price suggestions come only from the merchant's own exact match. Nothing is seeded.
- A different kit or size is a different product (`RetailProduct.catalog_template` + `variant`).
- Departments are only switched on when the merchant taps one; a new store starts neutral.
- Validation answers are HTTP 200 `{"ok": false, "fields": {...}}` because the security
  middleware blanks 4xx JSON bodies in production.

## Turning it on (pilot)
It shows when `catalog.flags.catalog_enabled(business)` is true:
- `EMAJINET_CATALOG=1` (everyone), or
- `EMAJINET_PILOT_BUSINESS_IDS=<id>,<id>` (named businesses only).

The catalog reference data must be seeded once (`python manage.py seed_catalog`, idempotent),
and migration `inventory.1106_retailproduct_catalog_variant` (two additive nullable fields) applied.
Everyone else keeps the classic form; `?classic=1` also opens it.

## Department sources
`catalog/pick.py` `RETAIL_SOURCES` maps each General Store department explicitly to catalog
departments/categories; `FEATURED` lists the lead items. Kitchenware and pharmacy medicines use
the department's own suggestions (no catalog pack yet); mobile money offers only Airtime and SIM
cards (cash in/out is not a sale); Other / Custom offers **Add my own**.

## Known gaps
- Phones: models come from the existing flagship list; storage is a chip, IMEIs are recorded
  at Stock In as before.
- Stock In's own "new product" path links here (`?from=stock_in`) rather than embedding the picker.
- Malawi club jersey colours are unverified, so those shirts render neutral grey.
- Screens: `docs/add-product/screens/`.
