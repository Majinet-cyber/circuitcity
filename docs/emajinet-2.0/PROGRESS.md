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
| Electronics catalogue | General Store electronics: every canonical phone variant (Brand > Model > Variant), laptops, desktops, accessories, from the one phone/laptop seed; no prices | `catalog/tests/test_general_store_electronics_coverage.py` |
| Catalogue expansion | Malawi expansion pack (fertilisers, irrigation, groceries, drinks, cleaning, hardware, beauty, auto, stationery); reseeding never overwrites reviewed/archived templates; `seed_catalog --dry-run` | `catalog/tests/test_catalog_expansion.py` |
| Offline mode | `offline/`: one shared sync engine (IndexedDB queue, exactly-once ledger, conflicts kept for managers, cash/credit only offline), General Store till + expenses, Sync page, HQ `/hq/offline-sync/` (`EMAJINET_OFFLINE`, pilot ids). Browser-verified: real offline sale, offline reload, reconnect sync once, flag-off cleanup. See `docs/offline/README.md` | `offline/tests` (23) |
| Store dashboard | Period filter, sales/transactions/average, gross + net profit (stock purchases not expenses, uncosted sales excluded), receivables, recent sales (Money panel added to the v2.0.3 dashboard). Reports no longer subtract stock purchases twice | `tests/test_store_dashboard_period.py` |
| Update notice | Merchants see "A new version of Emajinet is available. Refresh to update."; version and notes for staff only | `tests/test_app_version.py` |

### December 12 2026

- Unification M1 finished for phone defaults: blank or unknown kinds use `analytics_kind` (generic), never Phones.
- Unification M2: the real signup (step 2) asks what the merchant sells (searchable activities plus their own words), how they earn and whether they keep stock. It saves a profile and switches on only the General Store departments they ticked (none ticked = none). It creates no products, stock or prices. Behind `EMAJINET_ONBOARDING_V2`. Tests: `tests/test_unification_m2_signup.py`.
- Tenga financing links on the landing page, navigation, Marketplace and the energy page (`docs/tenga/`). Not pushed.
- Marketplace rebuilt: shared header/footer/card, real counts, categories from live listings, native enquiry dialog (`docs/marketplace/`). Not pushed.
- General Store Add product rebuilt as Pick item → Set prices → Done behind `EMAJINET_CATALOG` / pilot ids (`docs/add-product/`). Migration 1106 adds `RetailProduct.catalog_template` and `variant` (nullable/defaulted). Tests: `catalog/tests/test_add_product_pick.py`. Not pushed.
- Landing hero refined (`docs/landing/README.md`): copy and "Start free trial", straight-on laptop showing one example jersey sale (sale → 7 left → MWK 12,000 gross profit, 40% margin) with a Shop/Energy switch, one verified business count instead of the aggregate averages, Majinet Phone Financing row inside Marketplace. Tests: `tests/test_landing_hero_demo.py`. Not pushed.
- Versions and updates (`docs/RELEASES.md`, flag `EMAJINET_UPDATES`, default off): one release record (`releases.json`, first entry 2.0.0), `manage.py release patch|minor|major --note`, `release check`; `/api/version/` adds build, date and notes with `Cache-Control: no-store`; one build ID for page, endpoint and asset URLs (deployed commit, never a time). Shared notice "Emajinet vX.Y.Z is ready" with Refresh to update / Later / What's new, held back while a sale basket, unsaved form, upload, in-flight save or payment, camera scan or dialog is active; version shown in the sidebar, HQ sidebar, account menu, sign-in footer and Settings → About Emajinet (history, copyable build, Check for updates). Two-build demo screenshots in `docs/releases/screens/`. Tests: `tests/test_app_version.py`. Not pushed.

### December 11 2026

- General Store: no department setup barrier. Departments are added inline on Add Product (seeded or custom); picking a catalog item suggests its department and adds it only on the merchant's click (`mixed_retail:api_department_enable`, enable-only). New seeded departments: Motor Oils & Lubricants, Vehicle & Motorcycle Parts, Electrical & Solar. More units: sheet, ream, carton, dozen, bag, bottle, tin, container, drum (choices only, migration 1105). Tests: `tests/test_general_store_inline_department.py`.
- Africa's Talking (flag `EMAJINET_AFRICASTALKING`, off): bulk SMS, airtime (per-person and daily caps, one-time key), data bundles, USSD menu and SMS delivery callbacks (`/api/webhooks/at/<token>/ussd/`, `/sms-delivery/`, token in `AFRICASTALKING_CALLBACK_TOKEN`), bulk email over Django mail (AT has no email API). Every send logs an `integrations.OutboundMessage`. HQ page: `/hq/messaging/`. Live check: `manage.py at_check --sms <number>`. Tests: `integrations/tests/test_africastalking.py` (HTTP mocked; no live calls in CI).
- Shared header: long business names truncate with ellipsis in the pill (full name in tooltip and at the top of the workspace menu, with role and business type); sidebar name clamps to two lines; menus stay inside the viewport; 44px touch targets; workspace search past 6 workspaces. Verified rendered at 320/360/375/390/414/430/768/1024/1280/1440 with a 71-character and an unbroken 63-character name: no horizontal scroll, bell and avatar always visible. Add Product stepper is compact on phones (no sideways scroll). `static/css/em-shell.css`.
- Bottom bar: General Store, butchery and consultancy now get their own bar (previously fell back to the phones bar). `inventory/mobile_nav.py` `_OWN_KIND_NAV`.
- Multi-store agents: accepting an invite keeps any existing active membership in that store untouched (no demotion or re-role), never touches memberships in other stores, and only forces a password change for a brand-new identity. A signed-in user can no longer redeem an invite addressed to a different email (403). Switching and removal were already membership-checked; now covered by `tests/test_multistore_agents.py`.

- Car dealer profit uses landed cost (owner decision 2026-12-11): sale price minus purchase + import + clearing + transport + repair + other costs. Vehicles with no extra costs recorded keep the same profit. `CarDealerVehicle.cost_basis`.

- Africa's Talking stays HQ-only (owner decision 2026-12-11): merchants do not send SMS, airtime or data from their workspaces, and there is no merchant SMS pricing. Costs come from the Emajinet Africa's Talking wallet.

- Unification mandate (2026-12-11) adopted. Binding register: `docs/EMAJINET_UNIFICATION_STATUS.md`
  (milestones, route matrix, root causes). HQ redesign work paused under its scope freeze (HQ command
  centre, search palette, comms readiness and financial readiness are committed and kept).
- M1 routing: one engine resolver `tenants/services/engine.py`. New Hardware businesses (no legacy
  items, bulk products or bulk sales) run on the shared store: dashboard, products, stock-in, sell,
  sidebar and bottom bar; legacy IMEI pages redirect there on GET. Hardware with legacy records is
  unchanged. General Store starts with zero departments and never re-enables one the merchant
  switched off (`ensure_mixed_retail_defaults` used to). Groceries dashboard: all fabricated figures
  removed (sample revenue, payment mix, expiry count, basket, insight, trend and mover lists).
  Tests: `tests/test_unification_m1_routing.py`; old tests that required sample values rewritten.

## Not done yet (next, in order)

0. Platform upgrade (owner brief 2026-12-18): **released** (b82b6635, 2026-12-18; offline still off, pilot with `EMAJINET_OFFLINE_BUSINESS_IDS`). Offline next: products/stock-in offline, encrypted local store, offline page that isn't General Store-only.
   **Welding transformation** (`docs/welding/BRIEF_2026-12-18.md`), branch `welding/transformation`, local only (not pushed):
   - Phase 1 audit, done and tested: own header on all 21 pages; `.quick-actions` CSS no longer pins page buttons over the header (welding, liquor, HQ); materials search no longer goes blank (no-match message, live count, code/category match); seeded prices marked "Suggested" until confirmed (`price_confirmed`, migration 1109, no prices changed); material edit validates; stock-in picker text readable; no-JS stock-in fallback works; dashboard pipeline uses real job statuses (the "Fabrication" tile showed active jobs − 1), cancelled jobs not outstanding, tiles open matching job filters; low-stock link filters.
   - Phase 2 started: money panel from real records (`inventory/services/welding_money.py`: money in, materials bought, running costs, cash left, owed/overdue, open quotes, stock value; job profit shown as "not recorded yet" until jobs record material use); removed the invented MWK 500,000 target and "Workshop Level"; chart uses the same money-in definition; jobs list shows payment separately from stage; guided 4-step quote builder (customer → project → payment → review) behind `EMAJINET_WELDING_QUOTE_STEPS` (off by default; classic form stays); a typed payment split must total 100% (was silently replaced by 50/25/25); accepting a quote creates its job exactly once (locked) and refuses empty, rejected or expired quotes.
   - Job money (`docs/welding/JOB_MONEY_AND_CAD_BRIEF_2026-12-18.md`, `inventory/services/welding_jobs.py`): job page offers only stage moves that work (the live page showed all five and refused most; a small job can be delivered in one step); payments recorded per job on its invoice (`WeldingPayment`, migration 1110: each payment keeps its own date and method, overpaying refused instead of silently capped, locked); accepted jobs count as "Owed to you", never as money in; materials used on a job come out of stock at their purchase cost (unknown cost flagged, not free) and job costs link to the job; job profit per job and "Profit on delivered jobs" on the dashboard. Fixed: the job page's "Generate invoice" link was a GET to a POST-only view (405); opening it twice no longer makes two invoices.
   - Design studio (`inventory/services/welding_cad.py`, `/verticals/welding/simulations/`): bed frame (3D view), window grille and swing gate drawn from the real dimensions; cut list; first-fit stock plan on 5.8 m / 6 m lengths with kerf and offcuts; welds, rods, discs, primer/paint/thinner, sheets by panel, hinges; labour from work content; priced from the workshop's own costs (suggested/unknown flagged); live update while typing; "Make quote" creates an editable draft (lines linked to materials, labour, markup). Replaces the old estimator page (which used the wrong page block).
   - Next: quote versions/statuses + PDF preview step, job kanban/calendar, then phases 3–8.
   **Farm transformation** (`docs/farm/BRIEF_2026-12-18.md`), phase 1 audit started on `welding/transformation` (local):
   own header on all farm pages; profit change no longer an invented ±100% when last month is empty; an empty
   farm gets no score/rank (was ~34/100 from "neutral" points); Smart Agronomy saves the fertiliser plan on the
   season instead of MWK 0 expense records; livestock events can't exceed the head count, be negative or race
   (locked); achievements compact and hidden until there's a score. Tests: `tests/critical/test_farm_audit_dec2026.py`.
   Next: phase 2 dashboard (actual vs projected), then 3–12.
0b. Owner requests 2026-12-18, after Welding and alongside Farm: **clothing stock-in as short picture steps** — built behind `EMAJINET_CLOTHING_STOCK_STEPS` (off by default): item tiles → style with its own drawing + size counters + colour/brand → price (blank cost stays unknown) → saved as one product with size variants through `clothing_sales.receive`; 23 new clothing drawings in `assetlib/svg_clothing_types.py`; the clothing success page was unreachable (route order) and is fixed; tests `tests/critical/test_clothing_stock_steps.py`. Still to do: (`docs/clothing/STOCK_IN_STEPS_BRIEF_2026-12-18.md`) and **creative sale emails** (`docs/emails/SALE_EMAILS_BRIEF_2026-12-18.md`). Also: General Store picker extras on top of v2.0.3's `device_models` (brand grouping, desktops, accessories collection).
0b2. **Shared stock receiving + clothing variants/scanner** (owner briefs 2026-12-18: `docs/clothing/SCANNER_AND_VARIANTS_BRIEF_2026-12-18.md`, `docs/emajinet-2.0/UNIVERSAL_STOCK_RECEIVING_BRIEF_2026-12-18.md`):
   built — `inventory/services/stock_receiving.py` (one engine: `StockReceipt` + lines with supplier, date, invoice
   ref, location, employee, notes, extra costs, unknown cost kept unknown; all-or-nothing; `client_key` stops double
   saves; adapters apply stock through each vertical's own service) with **clothing** and **General Store** adapters;
   `stock_in_variants` (one parent product, many colour/size rows, shared price + per-row overrides, restock adds to
   existing variants and new colours/sizes, same name never makes a second product); `ClothingVariant.barcode` (text,
   leading zeros kept, migration 1111 additive); till lookup: one barcode match picks that variant, a shared barcode asks
   which; clothing steps page (flag `EMAJINET_CLOTHING_STOCK_STEPS`): restock search/scan, several colours with per-colour
   size counters, per-colour price, barcodes per row, delivery details, live pieces/cost/revenue/gross profit;
   after-save actions; success page showed 0 stock for sized products (fixed). Scanner: shared `static/js/em-scan.js`
   barcode mode (no IMEI rule) + new `EmScan.listenWedge` for USB/Bluetooth scanners; phones' IMEI mode unchanged.
   Tests: `tests/critical/test_stock_receiving.py`. **Released** in a9cb5f1 (2026-12-18).
   Then: adapters for liquor (crates/cases/bottles via liquor_rules, cost required), pharmacy (batch + expiry, expired
   refused), grocery (packs → base units), butchery (bought-in kg / g / whole pieces; carcasses stay on intake),
   energy (new `services/energy_stock.py`: re-averaged cost, blank cost no longer wipes the known cost — the old view
   overwrote it with 0), welding materials (`welding_jobs.receive_material`, view uses it). Phones keep their own IMEI
   scan-in (no bulk path around the 15-digit rule). Farm has no stock-on-hand model yet (inputs are expenses): needs a
   farm store first (Farm phases). Receiving history `/inventory/receiving/` (managers only, search, 404 across
   businesses). Tests: `tests/critical/test_stock_receiving_verticals.py`.
   Still to do: multi-product picker UI shared by all verticals, hardware (cement screens), offline queueing.
   Pre-existing, not from this work: 16 non-critical pharmacy tests fail on clean HEAD too
   (`tests/test_pharmacy_sale_edit.py`, `tests/test_pharmacy_scan_in.py`, pharmacy routing).
0b5. **Time logs, scheduled payments / PayChangu withdrawals, customer invoices** (owner, 2026-12-18;
   `docs/emajinet-2.0/TIME_PAYMENTS_INVOICES_BRIEF_2026-12-18.md`). Order: Time Logs first (one check-in, GPS
   fences with 15 m proposed radius, automatic away/return, manager "Team today", exit alerts, penalties off by
   default, month-end reconciliation), then Payments (scheduler, durable idempotent payouts, no live disbursement
   by default), then Invoices (/inventory/docs/ to a real A4 PDF). Own feature branch, flags off.
   **Stage 1 (branch `timelogs/one-checkin`, 52200b6, local only):** root causes of "checked in but Present Today /
   Active Shifts = 0" fixed (totals rendered once and never refreshed after the action; people without an ACTIVE
   membership row dropped; errors swallowed into zeros). New "Team today" (At shop / Away / On break / Needs
   review, per-person status, since, worked, last location check, timeline, events) refreshed live every 20 s and
   after any check-in; load failures shown with Retry; compact My shift; manual "Leaving premises" demoted to a
   fallback; raw events in an audit trail. Verified in the browser at 390 px. Tests:
   `tests/critical/test_time_logs_live.py`, `inventory/tests/test_time_logs_page.py`.
   **Stage 2, automatic check-in (flag `EMAJINET_TIME_AUTO`, default off):** owner asked for no manual check-ins.
   `inventory/services/auto_attendance.py`: check-in, away and return need two agreeing readings 10 s+ apart
   (accuracy <= 50 m, fresh, newer than the last; a band of uncertainty around the fence changes nothing);
   missing readings never mark anyone away or absent; ending the shift stays a tap; after "End shift" inside the
   shop no re-check-in until the person has been seen outside. The person's own store (membership, current shift,
   the fence they stand in), never the first store. Store setup at `/inventory/time/stores/` (managers): pin from
   the phone (<= 30 m accuracy), distance 10–150 m with 15 m suggested, old 150 m stores flagged "check distance"
   and never rewritten, who changed it and a version that bumps when the pin moves. Manual check-in and manual
   away/return are refused where a store is automatic. Watcher on every screen while Emajinet is open (never
   pops a location prompt outside Time Logs); "Location unavailable" after 90 s without a reading during a
   shift. Leaving during a shift: in-app note + email to managers, once per event, no deduction. New models
   `StoreAttendance`, `AttendanceEvidence`; TimeLog `source`, `verified`, `sample_id` (migration 1113, additive).
   Limit: a web page can only read GPS while it is open; checking in with the phone in a pocket needs the
   Android app. Tests: `tests/critical/test_time_auto_attendance.py` (14). Browser-checked with a simulated phone.
   Released and switched on 2026-12-18 (build ba5d789); each shop still needs its pin set by a manager.
   **Stage 3, policy + reports (flags `EMAJINET_TIME_REPORTS`, `EMAJINET_TIME_POLICY`, default off; not released):**
   `inventory/services/attendance_report.py` is the one source of figures for `/inventory/time/report/` (today, week,
   month, last month, custom; store and person), CSV, PDF, the saved month and payslips. Time is cut at the period's
   edges; a shift nobody closed counts to its last event; lateness only against hours the business set.
   `inventory/services/attendance_policy.py`: per-store versions that never reach back; only minutes GPS readings
   covered count (`TimeLog.confirmed_secs`), so a sleeping phone is never an absence; proposals go to
   `/inventory/time/reviews/` (explain, waive, approve, reverse); only `approve` writes to the wallet, once, by a
   manager who is not the person concerned, under a policy that states its basis. Month end: `AttendanceMonth`,
   versioned; saved by the daily Celery task, `manage.py close_attendance_month`, or opening Last month.
   Legacy audit: the hard-coded lateness fines were not reachable from the app, and are now behind
   `EMAJINET_LEGACY_ATTENDANCE_FINES` (off). The old check-in page claimed money was deducted when none was; removed.
   Payslips no longer pick up another business's wallet entries for the same person. Migration 1114 (additive).
   Tests: `tests/critical/test_time_policy_reports.py` (32, brief scenarios A and B).
   `wallet/tasks.py` imported functions that do not exist, so a worker would have crashed on start; it can start now, but
   `run_payout_schedules` still has no working body (Payments stage).
   Not done: Android screen-off tracking. Production (checked 2026-12-19) has web services only: no Celery worker, beat
   or cron, so no scheduled job runs there. The saved month still appears when Last month is opened. Scheduled payments
   need a worker or cron service first.
   Next: Payments, then Invoices.
0b4. **Welding parametric fabrication studio** (`docs/welding/PARAMETRIC_STUDIO_BRIEF_2026-12-18.md`): full window /
   furniture / gates & doors / architectural library, parametric engine, views, multi-product quotes, saved designs,
   PDFs. Builds on `welding_cad.py`.
   **Stage 1 built (local, 2026-12-18):** new families `steel_window` (rows × columns of glass panes, mullions /
   transoms, casement / awning / sliding sashes with fittings, arched fanlight, clear / frosted glass, glass m² and
   silicone from the real pane sizes; panes too small are refused, never drawn), `table` (coffee / dining / console /
   side / desk / bench / workshop / dressing: legs, apron, lower shelf, wood / glass / steel top) and `shelf`
   (bookshelf, TV stand, shoe rack, kitchen, display, storage racks; boards or open support bars, cross-brace).
   43-design picture catalogue in 4 categories with search; pictures are drawn from the same geometry as the cut
   list. Units mm / cm / m. Finishes (matte black … galvanised) change the drawing and the paint lines
   (galvanising / lacquer). Views: finished look, technical, front / side / top; zoom and full screen; dimension
   labels always inside the frame. **Quote list**: several designs × quantities → one quote with one shared cutting
   plan (e.g. 6 nine-pane + 10 four-pane windows: 15 lengths of 25×25 instead of one plan each); whole items
   (tubes, hinges) rounded once on the total. Tests: `tests/critical/test_welding_parametric_studio.py` (68).
   **Stage 2 built (branch `welding/studio-2`, local only):** ten more families: `bunk_bed` (two decks, ladder,
   guard rails), `wardrobe` (wardrobes, lockers, cabinets: doors, shelves, hanging rail, sheet cladding), `chair`
   (chairs, stools, bar stools with footrest), `sliding_gate` (track: ground rail + V-wheels; cantilever: 40% tail,
   rollers; optional gear rack), `door` (security / solid / half / glazed French, 1–2 leaves, hinges, lock, tower
   bolts), `railing` (balcony and sloped stair rails; warns over 100 mm gaps), `fence` (bars / mesh / palisade,
   posts with footings), `tank_stand` (1,000–10,000 L, bracing rings and X-braces, full-load weight), `solar_mount`
   (tilted rafters, rails, mid/end clamps), `shelter` (carport / wall canopy / pergola, roof fall, sheeting,
   gutter). Structural notice on bunk beds, railings, tank stands, solar frames and shelters. Distinct codes for
   bolt and plate sizes so prices never mix. Catalogue: 75 designs in 6 categories; "coming next" is empty.
   **My designs**: save, star, delete, compare 2–4 side by side (price, materials, hours, steel, offcut; lowest
   complete price marked; missing prices shown as "+"). **Quote versions**: "New version in the studio" reopens a
   studio quote (single or list); the new quote is v2, v3… of the first, the original is untouched; versions
   listed on the quote. **Cutting sheet PDF** (A4, reportlab) for the design on screen or a studio quote: drawing,
   dimensions, cut list, a bar per stock length, sheets, hardware. Migration `1112_welding_saved_designs_versions`
   (additive). Tests: `tests/critical/test_welding_studio_families.py` (32).
0b3. **Sports jerseys** (`docs/clothing/SPORTS_JERSEYS_BRIEF_2026-12-18.md`): 82 teams, distinct original jersey art,
   bulk team stocking via the engine above. Not started.
0c. **Master refinement directive** (owner, 2026-12-18): `docs/emajinet-2.0/MASTER_REFINEMENT_DIRECTIVE_2026-12-18.md` — one identity, green app icons, premium dashboard for every vertical, auth/MFA/Google, tenant + store isolation audit, audit trails, demo reset, HQ security centre. Not started.
1. Catalog follow-ons: put the shared picker on the remaining stock-in forms (hardware, groceries, clothing, spares), quotations and marketplace; reservation expiry job; merge `liquor_images` and phone brand dicts into `assetlib`.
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

### December 16 2026 · General Store

- One shop header with a storefront SVG, quick actions, colour-coded metrics,
  illustrated best sellers, payment shares, badges and product-specific restock links.
- Products, stock in, checkout and sales history share catalogue artwork. Checkout
  adds department filters, quantity controls and a receipt confirmation. The same
  Airtel Money, TNM Mpamba and cash assets appear in checkout and payment reports.
- Read-only payment summaries use live receipt allocations once per basket.
  Historical rows without an allocation keep their original payment method.
  Daily counts group sale lines by receipt. No migration or payment API changes.
- A new shop can save its first product after enabling a department inline. The
  department test checks both the neutral start and the explicitly selected list.
- Local Chromium checks covered the first sale, a mixed basket with an IMEI and
  fractional units, split payments, credit, validation, reversal and responsive
  layouts. Revert the release commit to restore the previous interface.

### December 16 2026 · Grocery and General Store, owner emails

- Applied the store layout to the live Grocery dashboard, Stock In, Stock
  and Sell routes. Kept each store's own inventory and checkout service.
  Chromium checks covered 320, 390 and 1440 px, empty and stocked shops,
  adding a product, restocking, serial entry, a sale and its daily totals.
- Sale receipts now read final stock and allocations after commit. Notification
  events retain each receipt for dispatch. No historical sales are replayed.
  Local checks in tests/critical/test_owner_sale_emails.py and
  tests/critical/test_grocery_workspace.py include split and credit receipts,
  stock after sale, rollback, repeat submission, isolation and backend failures.
- Reverting this release restores the previous screens and email handling.
  Keep the additive columns from inventory 1107 on rollback. Django's previous
  migration state already expects them.

## 17 December 2026 — v2.0.3 local verification

- General Store includes 183 phone and 42 laptop configurations. The catalogue
  check found 575 additional unique suggestions across 22 departments on the
  local seeded database. Both pickers preserved zero opening stock and the
  shared picker saved a serial-tracked Dell Latitude 5420 at the chosen price.
  The existing catalogue flag and department selections are unchanged.
- The workspace menu links to a personal invitation inbox. Managers enter the
  agent's normal sign-in address and share the private link for first signup.
  Link-only invitations work by explicit acceptance. Only email-addressed
  invitations appear in an account. Closed invitations cannot reactivate a
  suspended membership. The members API now queues invitations for consent.
- Chromium covered dashboard, stock, receiving, till and history at 320, 390,
  768 and 1440 pixels. The agent run used one password across three test shops
  and confirmed a stale tab returned HTTP 409 after a switch. Automated checks
  live in tests/critical/test_agent_store_inbox.py, tests/critical/test_general_store_integrity.py
  and catalog/tests/test_add_product_pick.py.
- Apply tenants 0038 and inventory 1108 during deployment. The former adds a
  nullable recipient reference. The latter appends shared choices. Keep both
  on rollback. Original products, memberships and credentials need no conversion.


### Clothing stock-in entrypoint — 2026-12-18

Production Render flag `EMAJINET_CLOTHING_STOCK_STEPS=1` was enabled and redeploy of `a9cb5f18` became live. The legacy sidebar `/verticals/clothing/scan-in/` bypasses that flag. Proposed fix on `fix/clothing-stock-in-entrypoint`: redirect ordinary GETs to the guided flow when enabled, retain legacy POSTs and an explicit individual-barcode link (`?classic=1`), and add regression coverage. Not released: awaiting CI and owner approval. Existing full-suite CI on the base revision has failures; critical reliability and OTP gates passed.

- Clothing till follow-up (2026-12-18): premium visual products, category and variant selection, shared camera/barcode scanner in barcode mode, quick quantity controls and icon-led payment cards. Accounting, stock locking, receipt references and payment allocation remain on the existing clothing sales service. Added critical regression coverage; production release requires the gate.

- Clothing checkout visual correction (2026-12-18): replaced generic payment glyphs with canonical Airtel Money and TNM SVG logos and existing cash, bank and credit SVG artwork. Split remains a neutral functional icon. Existing payment fields, allocation, and stock writes are unchanged. Added regression assertions for the asset paths.

- Guided jersey stock-in now consumes the existing canonical team registry (51 club and national team SVG shirt illustrations), with search/group filters and existing team names preserved. This first connection did not add official crests; expanded league coverage follows below. Test covers all registered team SVG paths, Chelsea stock-in and the same team's till art.

- Sports catalogue expansion: 20 Premier League (2026/27), 30 NBA, 32 NFL teams, alongside retained Malawi, national and other club entries. 75 new original locally stored SVGs generated from the canonical registry, with football, basketball and American football silhouettes and plain team abbreviations, not official crests or season-specific kit art. References: https://www.premierleague.com/en/news/4365156 ; https://www.nba.com/teams ; https://www.nfl.com/sitemap/html/rosters/2026/ ; colour references https://basketballloop.com/nba-team-colors/ and https://www.eggradients.com/palettes/nfl-team-colors . All 75 generated SVGs parsed as XML, and names/slug uniqueness and league counts checked. Multi-team batch stock-in and licensed crest packs remain separate.

### 2026-12-18 · Clothing sales trend gross profit

Extended the existing Chart.js sales trend and tenant-scoped JSON endpoint with an orange gross-profit line on the revenue axis; existing revenue and sales count bars remain. Uses sale-time COGS, excludes voids, preserves losses, and leaves a gap on days with any zero/unknown cost. No financial records or schema changed. Behind `EMAJINET_CLOTHING_PROFIT_TREND` (off by default). Critical regression tests cover cost, losses, missing-cost days, tenant separation, voids and flag-off behavior. Verification pending CI and authenticated browser walkthrough; not released.

### Clothing More dropdown — 2026-12-18

Fixed the Clothing hero's clipping and stacking relative to the date-filter card. The highlight is contained within the rounded banner; the expanded hero is at layer 40, above the filter (30) and below the sticky shell header (60). Existing Bootstrap dropdown, links, and role-conditioned visibility unchanged. Added Cypress hit-test coverage at desktop and mobile widths. Local Chromium executable unavailable; rendered verification pending CI and release approval.

### December 19 2026 — responsive dashboard readability

- Fixed legacy KPI and amount ellipsis rules at source in `mobile-fixes.css`, `mobile-system.css`, and `numeric-display.css`. Welding uses separate currency/amount spans without changing its accounting data. Farm presets use existing registered colored animal SVG illustrations, separate label/hint rows, keyboard-operable selection, and no autofocus on the batch name. No data or schema changes.
- Regression spec: `cypress/e2e/regression/dashboard-money-livestock-presets.cy.js` covers six viewport widths and long signed amounts, livestock SVGs, layout and selection. Implemented; live browser and critical suite verification pending (local browser binary unavailable). Not released.
