# Emajinet 2.0 unification: status and acceptance register

Binding register for the owner's "Strict architectural unification" mandate
(2026-12-11). Consult before each task; update with evidence at the end of each stage.
Statuses: Not started · In progress · Implemented but not integrated ·
Integrated but not verified · Verified locally · Verified in staging · Released ·
Verified in production · Blocked. Branch: `emajinet-2.0/foundation`.

## Milestone 0: the truth (2026-12-11)

### Route-to-component matrix (from `get_vertical_sidebar_items` / `get_vertical_dashboard_url`)

| Kind | Dashboard | Products | Stock in | Sell | Engine |
| --- | --- | --- | --- | --- | --- |
| phones | `dashboard.views.home` | `/inventory/list/` | `/inventory/scan-in/` | `/inventory/phones/sell/` | serialised items (IMEI): correct |
| liquor | `/verticals/liquor/dashboard/` | `/liquor/stock/` | `/liquor/scan-in/` | `/liquor/sell/` | own (shots/bottles/crates) |
| grocery | `/groceries/dashboard/` | `/groceries/stock/` | `/groceries/stock-in/` | `/groceries/sell/` | own (MerchProduct + GrocerySale) |
| pharmacy | `/verticals/pharmacy/dashboard/` | `/pharmacy/stock-in/custom/` | same | `/pharmacy/sell/` | own |
| clothing | `/verticals/clothing/dashboard/` | — | `/verticals/clothing/scan-in/` | `/verticals/clothing/sell/` | own (variants, jerseys) |
| hardware (new) | `/mixed-retail/dashboard/` | `/mixed-retail/products/` | `/mixed-retail/stock-in/` | `/mixed-retail/sell/` | **shared store** (since M1) |
| hardware (legacy stock) | `/cement/dashboard/` | `/inventory/products/` | `/inventory/scan-in/` | `/inventory/scan-sold/` | legacy item stack + bulk goods |
| cement | `/verticals/cement/dashboard/` | `/cement/products/` | `/cement/stock-in/` | `/cement/sell/` | own (bulk goods) |
| energy | `/verticals/energy/dashboard/` | `/verticals/energy/products/` | `/verticals/energy/stock-in/` | `/verticals/energy/sell/` | own |
| mixed_retail | `/mixed-retail/dashboard/` | `/mixed-retail/products/` | `/mixed-retail/stock-in/` | `/mixed-retail/sell/` | shared store (catalog picker, departments, units) |
| butchery | `/butchery/dashboard/` | `/butchery/products/` | `/butchery/intake/` | `/butchery/sell/` | own (yield, weight) |
| gym, farm, welding, car_hire, car_dealer, mobile_money, consultancy | own dashboards | — | — | — | specialised (no retail stock-in/sell) |

Shared and in use: payment step `wallet/payment_allocation.py` (phones, liquor, clothing,
pharmacy, butchery, mixed_retail, gym); identity card; shell (`static/css/em-shell.css`);
catalog picker (General Store add-product only); one engine resolver (`tenants/services/engine.py`, M1).
Duplicated: 17 dashboards, 6+ stock-in forms, 6 phone sell paths, ≥7 kind→dashboard maps.
Behind flags, **off in production**: `EMAJINET_ONBOARDING_V2`, `EMAJINET_MAKE_IT_YOURS`,
`EMAJINET_CATALOG`, `EMAJINET_ASSET_LIBRARY` (`cc/settings.py`).

### Root causes of the observed defects

| Observed | Root cause (evidence) | Status |
| --- | --- | --- |
| Hardware Products/Sell open IMEI pages | Hardware sidebar (`inventory/utils_verticals.py`, hardware branch) points at the phone item stack (`inventory:product_list`, `scan_in`, `scan_sold`); dashboard map sends hardware to `cement:dashboard`; `_legacy_sell_page` keeps scan-sold as hardware's "own" Sell | Fixed for new hardware (M1) |
| General Store shows Phones/Clothing on | `DEFAULT_ENABLED_DEPT_SLUGS` = electronics, clothing; `ensure_mixed_retail_defaults` re-enabled them on every Departments visit, undoing the merchant | Fixed (M1) |
| Groceries demo money | `inventory/verticals/groceries.py` injected 12,400 / 3,200 / 48,000 when empty, and always a 45/40/15 payment mix, 3 "expiry risk", 1,550 basket, a fixed "smart insight"; template `default:` filters repeated them | Fixed (M1, critical integrity) |
| Groceries own stock-in | Grocery engine is separate (`MerchProduct` + `GrocerySale`), not the shared store | Open (M7) |
| Old signup | Real signup step 2 now asks what you sell, how you earn, whether you keep stock; still behind `EMAJINET_ONBOARDING_V2` (off in production) | Verified locally (M2); owner switches flag on |
| Unknown kind → phones | Context processor maps unknown kinds to `generic` (setup menu); `_raw_vertical_sidebar_items` `else` branch and several `or "phones"` defaults remain | Fixed (M1, `analytics_kind`) except the product-create default in `inventory/urls.py` |

## Milestone register

| # | Requirement | Status | Evidence / files | Remaining |
| --- | --- | --- | --- | --- |
| 0 | Audit, matrix, root causes | Verified locally | this file | Deployed revision check at ship |
| 1 | One engine decision; no phone defaults; correct routing | In progress (verified locally for hardware, General Store, groceries data) | `tenants/services/engine.py`; `inventory/urls.py` `_shared_store_redirect`; `inventory/urls_cement.py`; `tenants/context_processors.py`; `inventory/mobile_nav.py`; `inventory/mixed_retail_seed.py`; tests `tests/test_unification_m1_routing.py`; rendered: new hardware Products/Sell/Dashboard/Add Product, empty grocery dashboard (desktop + 375px) | `inventory/urls.py` product-create default (`v or "phones"`); legacy hardware businesses: offer an opt-in move to the shared store. Done: consultancy has no stock/scanning; blank kinds use `analytics_kind` (generic) in costs, simulator, sales trend, stock overview, roles filter |
| 2 | Merchant-aware registration in the real signup | Verified locally (behind `EMAJINET_ONBOARDING_V2`, off in production) | `/accounts/signup/manager/` step 2 (activities search + chips, own-words "something else", revenue models, keeps-stock, live suggestion that never overrides the merchant's own type choice); `capabilities/services.py` `profile_from_onboarding` (profile only; departments only from ticked activities; never products/stock/prices); `inventory/mixed_retail_seed.py` `seed_department_choices` (only when no rows exist); tests `tests/test_unification_m2_signup.py` (7 acceptance signups through the real wizard + unknown keys + existing businesses untouched + API), Postgres 144 pass; rendered: jersey signup at desktop → Clothing dashboard, profile `jerseys`, 0 products; consultancy at 375px → consultancy dashboard, no stock words, no overflow | Owner turns the flag on in Render; then verify in production. Not yet rendered in a browser: neutral General Store, hardware, stationery, mixed, Other (covered by route tests) |
| 3 | Settings → Make it yours, non-destructive | Implemented but not integrated (flag off) | `capabilities/views.py` | Enable; expansion scenarios |
| 4 | One shell, titles, no duplicates | In progress | `em-shell.css`, long names verified 320–1440 | Duplicate trial/logout audit; titles on legacy pages |
| 5 | One dashboard framework | In progress (General Store verified locally) | `inventory/services/store_dashboard.py` (period figures), tests `tests/test_store_dashboard_period.py` | Reuse the period summary for groceries, hardware; then the other dashboards |
| 6 | Catalog + one picker in real flows | General Store Add product rebuilt as Pick item → Set prices → Done; verified locally (tests + rendered 320–1366), not released; behind `EMAJINET_CATALOG` / pilot ids | `catalog/pick.py`, `inventory/verticals/mixed_retail_pick.py`, `docs/add-product/` | Pilot on one real store; reuse the picker inside Stock In "new product", groceries, clothing |
| 7 | One product-aware stock-in | Not started | — | Unknown vs zero cost |
| 8 | One product-aware sell | Not started | — | |
| 9 | One success component | Not started | — | From liquor/phones POS |
| 10 | Inventory, sales history, reporting | Not started | — | AUDIT §4 owner decisions |
| 11 | Multi-store agents | Verified locally | `tests/test_multistore_agents.py` | Commission/sales isolation scenario |
| 12 | Specialised businesses on shared parts | Not started | — | |

## Deployment

Production (`mobile-layout-v1`) runs `0fc62a6e` (M2, pushed with the owner's approval; `origin/mobile-layout-v1`).
Local on `emajinet-2.0/foundation`, not pushed, each awaiting the owner's go-ahead: `b0563ebf` Tenga financing,
`9532bc50` Marketplace rebuild, `d232dd62` Add product (pick → prices), `2e88f291` Landing hero, and the
versioning/update release (`docs/RELEASES.md`, flag `EMAJINET_UPDATES` off by default).

### 2026-12-16 · Shared store screens for v2.0.1

Verified locally for the shared store, covering parts of milestones 4, 5, 7–10.
The dashboard uses a single greeting, the shared targets and badges, catalogue
art and receipt allocations. The till, products, stock in and sales history
use the same asset registry and mobile styles. A first department selected
inline now enables Save Product. Other engines keep their existing screens.

Evidence includes the PostgreSQL receipt and tenant checks in
`tests/critical/test_general_store_integrity.py`, a local Chromium walkthrough
from an empty General Store to a sale and report, and viewport checks at
320–1440 px including a Hardware shop with a long name. Payment integrations,
stock writes and schema are unchanged.

### 2026-12-16 · Store dashboards, deliveries and sale receipts for v2.0.2

Verified locally on the existing Grocery and Mixed Retail routes. Both dashboards
put the active shop, till links and today's revenue together. Stock in supports
search, preselection and a delivery preview. Grocery checkout records the two
named mobile networks as well as the historical generic mobile money method.
Inventory migration 1107 adds only columns missing after the state-only 1059
migration. PostgreSQL checks covered a fresh install, retained totals and
timestamps, and a second run against an existing schema.

Owner and manager receipts use committed sale data, with one event per checkout
and address. Stock is specific to the sold product, size, batch availability
or sale location where applicable. The receipt distinguishes credit from cash
and leaves profit unavailable when a cost is missing. No payment provider API
changes. Email verification used Django's in-memory outbox.

## 17 December 2026 — General Store and agent access

Verified locally on PostgreSQL and Chromium for v2.0.3. The shared and classic
General Store pickers use the Phones reference lists, including separate memory
configurations and laptop specifications. The seed adds choices to global
departments only. Running it again inserted zero rows. No merchant catalogue,
price or balance is used as a source. The dashboard links to stocked departments
and charts the last seven days of sales after reversals. Matched products show
their own artwork. The store illustration no longer stands in for a missing image.

The agent inbox accepts an invitation by POST for the intended login. A new
agent sets one password. Existing agents sign in normally, including when
opening an invitation from outside the app. Each membership retains its store
and location. Tests cover expired and revoked invitations, foreign locations,
cross-store reads and stale submissions, and suspension in one of two stores.
A three-store browser run covered General Store, Liquor, switching back, and
signing in again to accept the third invitation. Email delivery used a local
test outbox. Production checks are separate from these synthetic accounts.

### 2026-12-18 · Platform upgrade on top of v2.0.3

Added on top of production: catalogue expansion pack and protected reseeding (`seed_catalog --dry-run`);
offline mode (`offline/`, flag `EMAJINET_OFFLINE` off, pilot ids `EMAJINET_OFFLINE_BUSINESS_IDS`; see `docs/offline/README.md`);
HQ `/hq/offline-sync/`; plain update message for merchants; General Store dashboard Money panel (period filter,
expenses, net profit, receivables, recent sales) via `inventory/services/store_dashboard.py`; sales without a cost
price no longer count as profit on the dashboard; Reports no longer subtract stock purchases twice.

### Clothing dashboard profit overlay (M5)

Implemented on the existing clothing dashboard chart behind `EMAJINET_CLOTHING_PROFIT_TREND` (default off). Uses sale-time costs, tenant scope and active sale manager; missing-cost days have no plotted profit. Critical regression tests added; CI and rendered verification pending. Not released.

### Clothing dashboard More overlay (M4)

Fixed hero overflow and stacking above filter/KPI cards; existing dropdown shared partial and visual design preserved. Desktop/mobile Cypress regression added; rendered verification pending. Not released.


### 2026-12-18 — Clothing individually tagged jerseys and Fast Sell
- Guided stock-in validates distinct individual jersey labels and exact counts, transactionally creates tracked units and receipt lines, and preserves unlabelled bulk quantities. Historical stock is untouched.
- Fast Sell uses the shared EmScan camera/wedge and normal till variant resolver; ambiguous codes are refused instead of guessing. The same barcode cannot sell the same tracked unit twice.
- Added critical regression tests for invalid counts, case-insensitive duplicates, successful individual sales, and scanned variants. Release status: pending CI and production approval.
