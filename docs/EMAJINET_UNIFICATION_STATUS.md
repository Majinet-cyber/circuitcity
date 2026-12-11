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
| Old signup | New onboarding exists but is behind `EMAJINET_ONBOARDING_V2` (off) | Open (M2) |
| Unknown kind → phones | Context processor maps unknown kinds to `generic` (setup menu); `_raw_vertical_sidebar_items` `else` branch and several `or "phones"` defaults remain | Partly: resolver returns '' for blank; remaining defaults listed in M1 |

## Milestone register

| # | Requirement | Status | Evidence / files | Remaining |
| --- | --- | --- | --- | --- |
| 0 | Audit, matrix, root causes | Verified locally | this file | Deployed revision check at ship |
| 1 | One engine decision; no phone defaults; correct routing | In progress (verified locally for hardware, General Store, groceries data) | `tenants/services/engine.py`; `inventory/urls.py` `_shared_store_redirect`; `inventory/urls_cement.py`; `tenants/context_processors.py`; `inventory/mobile_nav.py`; `inventory/mixed_retail_seed.py`; tests `tests/test_unification_m1_routing.py`; rendered: new hardware Products/Sell/Dashboard/Add Product, empty grocery dashboard (desktop + 375px) | Consultancy-without-inventory check; remaining `or "phones"` defaults (`core/templatetags/roles.py`, `wallet/views_costs.py`, `simulator/views.py`, `inventory/urls.py` product-create); legacy hardware businesses: offer an opt-in move to the shared store |
| 2 | Merchant-aware registration in the real signup | Implemented but not integrated (flag off) | `capabilities/`, signup step 2 | Make it the default signup; zero-department General Store; 7 acceptance signups |
| 3 | Settings → Make it yours, non-destructive | Implemented but not integrated (flag off) | `capabilities/views.py` | Enable; expansion scenarios |
| 4 | One shell, titles, no duplicates | In progress | `em-shell.css`, long names verified 320–1440 | Duplicate trial/logout audit; titles on legacy pages |
| 5 | One dashboard framework | Not started | — | Extract from mixed_retail + identity card; groceries first |
| 6 | Catalog + one picker in real flows | Implemented but not integrated (General Store add-product only, flag) | `catalog/` | Stock-in, sell, groceries, clothing |
| 7 | One product-aware stock-in | Not started | — | Unknown vs zero cost |
| 8 | One product-aware sell | Not started | — | |
| 9 | One success component | Not started | — | From liquor/phones POS |
| 10 | Inventory, sales history, reporting | Not started | — | AUDIT §4 owner decisions |
| 11 | Multi-store agents | Verified locally | `tests/test_multistore_agents.py` | Commission/sales isolation scenario |
| 12 | Specialised businesses on shared parts | Not started | — | |

## Deployment

Production (`mobile-layout-v1`) runs `367eff2b` (verified live, build stamp). Commits after it
are local on `emajinet-2.0/foundation` until the owner approves a ship.
