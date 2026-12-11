# Emajinet 2.0 — Progress (resume here)

Branch: `emajinet-2.0/foundation` (from production `9a326fc4`).
All 2.0 behaviour is **off in production** until `EMAJINET_MAKE_IT_YOURS=1`
or a business id is listed in `EMAJINET_PILOT_BUSINESS_IDS`.

## Done (tested)

| Stage | What | Tests |
| --- | --- | --- |
| A Audit | `AUDIT.md` (findings, preservation matrix), `ARCHITECTURE.md`, `CLAUDE.md`/`AGENTS.md` constitution | — |
| B Capabilities | `capabilities/` registry (34 capabilities, 30 activities, revenue models), rules-based recommender, resolver, `BusinessProfile` (1 additive table) | `capabilities/tests` (31) |
| C Make It Yours | Settings → Make it yours (flag-gated, manager-only, audited, records untouched) | `test_make_it_yours.py` |
| Signup | Mobile Money + Consultancy cards; Energy card route fixed | `test_signup_offers_every_business_kind` |
| Security | CSRF enforced on `/inventory/api/mark-sold/`; callers send token | `tests/test_mark_sold_csrf.py` |
| Money | Agent wallet posting locked + atomic | `tests/test_agent_wallet.py` |
| Sales | Pharmacy double-submit → one sale | `tests/test_pharmacy_double_submit.py` |
| Stock | Energy sell/stock-in, cement, groceries, pharmacy, welding locks; groceries single rollback; welding validation | `EnergySellStockGuardTest`, `tests/test_stock_integrity_dec2026.py` |
| Hardware sales | mark-sold creates a `Sale` (cash + commission via existing signals); item locked; commission overflow guarded | `tests/test_mark_sold_records_sale.py` |
| Nav | Tools switched off in Make it yours leave the sidebar / bottom bar (credits & layby never hidden) | `capabilities/tests/test_nav.py` |
| Hardware money | Paid by Cash / Bank / Airtel Money / TNM Mpamba on scan-sold + quick-sell, booked via the shared payment step | `tests/test_mark_sold_records_sale.py` |
| Hardware stock | Scan In saves again (generic flow); barcode / SKU with quantity; sell by exact code (`InventoryItem.sku`, additive migration 1102) | `tests/test_hardware_scan_in.py` |
| Signup profile | Describe text + implied activities saved to the new business (flagged) | `capabilities/tests/test_signup_profile.py` |
| Onboarding | Signup step 2 "What do you sell or do?" suggests a type (`EMAJINET_ONBOARDING_V2`) | `capabilities/tests/test_capabilities.py` |
| Asset library | `assetlib/`: one registry for illustrations, business tiles, brand monograms, 51 team jerseys + jersey maker, safe merchant uploads (`EMAJINET_ASSET_LIBRARY`) | `assetlib/tests` |
| Jerseys | Clothing stock-in narrows to jerseys for jersey shops; team subtypes; product pictures | `tests/test_jersey_catalog.py` |
| Universal catalog | `catalog/`: 18 departments, ~130 categories, ~235 brands, 784 product/service templates (stationery, lubricants, car + motorcycle parts, clothing, electronics, energy, drinks, groceries, butchery, beauty, food service, cleaning, furniture, fitness, hardware, welding, farming, services), units (piece/packet/box, sheet/ream/carton, litre/container/drum), attribute options; shared vehicle library (30 makes, 270 models, aliases, `CarModel.aliases`); "My catalog" focus; shared picker on General Store add-product; HQ admin + JSON import/export; merchant suggestions (`EMAJINET_CATALOG`) | `catalog/tests` |
| Vehicles | Optional registration, generation, import/clearing/transport/repair/other costs, reservation fields; `landed_cost`; reference body-style illustration (migration 1104, additive) | `catalog/tests/test_vehicle_fields.py` |

## Not done yet (next, in order)

1. Catalog follow-ons: put the shared picker on the remaining stock-in forms (hardware, groceries, clothing, spares), quotations and marketplace; show `landed_cost` in car dealer profit (owner decision: today profit uses `buying_price`); reservation expiry job; merge `liquor_images` and phone brand dicts into `assetlib`.
2. Known data issues, left untouched: `seed_car_dealer_data` lists "Sorento" under Mazda and, if re-run after the catalog seed, can add near-duplicates ("Land Cruiser 200" next to "Land Cruiser"); `seed_clothing_jerseys` creates priced products (do not run for merchants); Malawi club kit colours are unverified and render neutral.
5. One design token set (brand orange conflict `#ff6a1a` vs `#e85d10`); vendored Chart.js with shared theme.
6. Shared success component (from `liquor_v3/pos.html` + phones POS).
7. Owner consolidated report across businesses.
8. Finance owner decisions: AUDIT §4.3–4.8.
9. Gamification, credit readiness, marketplace rebuild, agents/teams: not started.

## Rollback

- Feature: unset the flag. Profiles are ignored when off.
- Code: redeploy tag `prod-2026-12-02-restore` or the previous production sha.
- Schema: `capabilities_businessprofile` is standalone; leaving it in place is harmless.
- Catalog: tables are standalone reference data; `catalog.0002` and the vehicle seed only add rows (never update merchant data). Reversing is a no-op: the rows stay and are ignored when the flag is off.

## Test results

See the ship notes in the commit that merges this branch.
