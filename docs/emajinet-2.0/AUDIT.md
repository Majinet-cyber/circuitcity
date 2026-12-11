# Emajinet 2.0 — Repository audit and preservation matrix (11 Dec 2026)

Base: `mobile-layout-v1` @ `9a326fc4` (production). Work branch: `emajinet-2.0/foundation`.
Method: direct reading plus four parallel read-only audits (sales/stock-in/success,
financial architecture, design system/assets, onboarding/settings/navigation).
Findings marked **verified** were re-checked by hand; others are audit leads.

## 1. What exists

- Django 5.2 monolith, ~1,000 templates, 17 verticals in `inventory/business_kinds.py`
  (`phones, liquor, grocery, pharmacy, clothing, gym, hardware, cement, farm, welding,
  car_hire, car_dealer, energy, mobile_money, mixed_retail, consultancy, butchery`).
- Tenant = `tenants.Business`; `Membership` roles MANAGER / BAR_MANAGER / AGENT.
  Owners can already hold several businesses (`/tenants/create/`, `/tenants/choose/`,
  topbar switcher). **No consolidated owner report exists.**
- Branch = `inventory.Location`. Departments exist **only** in General Store
  (`RetailDepartment` / `RetailCategory` / `RetailBusinessDepartment`, per-business toggle).
- Shared money step: `wallet/payment_allocation.py` (`validate / record / reverse`)
  writes `SalePayment` + `CashBankTransaction`. Used by phones, liquor, clothing,
  pharmacy, butchery, mixed_retail, gym. Signals post the rest after commit.
- No FloatField holds money (verified by audit). Only `simulator/` and `insights/` use floats.
- Marketplace is built and live (listings, storefronts, enquiries, leads, PayChangu checkout).

## 2. Genuinely excellent (preserve and extend)

| Asset | Where |
| --- | --- |
| Liquor POS + success card (cleanest pattern) | `templates/liquor_v3/pos.html`, `services/liquor_sale.py` |
| Phones POS success (confetti + manager-only profit) | `templates/verticals/phones/pos.html` |
| Shared sale service pattern (lines, payments, receipt_ref, row lock, PA.record, reverse) | `services/{butchery,mixed_retail,clothing_sales,pharmacy_sale,gym_payments}.py` |
| General Store departments + catalog templates | `models_mixed_retail.py`, `mixed_retail_seed.py` |
| Identity card (14 dashboards) | `partials/identity_card.html`, `identity_tags.py` |
| Sale game strip + dashboard game | `partials/sale_game_strip.html`, `partials/dashboard_game.html` |
| Brand icon tag with fallback | `core/templatetags/brand_icons.py` |
| Gym check-in success | `gym/checkin_success.html` |
| Tenant scoping helpers (404 on cross-tenant) | `tenants/scoping.py` |

## 3. Broken — fixed on this branch (verified, with tests)

| Defect | Fix | Commit |
| --- | --- | --- |
| `/inventory/api/mark-sold/` was `csrf_exempt` with session auth: any site could sell a signed-in merchant's stock. `sell_quick` sent no token; `scan_web` read the wrong cookie (`cc_csrftoken`) | Exemption removed; pages send the template token | `efef6a0b` |
| `AgentWalletTransaction.save` computed balance from a stale in-memory wallet; concurrent postings lost money; failed insert left balance changed | Locked fresh read, one atomic block | `09538a8b` |
| Pharmacy sell pages never sent `receipt_ref`: double tap = two sales, stock taken twice | Per-form / per-cart ref | `b9e29700` |
| Energy sell checked stock outside the transaction (oversell race); energy, cement, groceries, pharmacy stock-in `+=` without lock (lost stock-ins) | `select_for_update` inside the atomic block | stock-integrity commit |
| Welding stock-in not atomic, accepted 0 / negative quantities | Atomic + locked + validated | stock-integrity commit |
| Groceries rollback could be repeated: stock restored twice | Locked sale, refuse second rollback | stock-integrity commit |

## 4. Broken — needs the owner (not changed)

1. ~~**Hardware Sell records no sale and no money.**~~ **Fixed** (`6ece37cd`): a Sale row is
   created; payments post as cash until the quick-sell page offers a payment split. `api_views.api_mark_sold` only flips the
   item to SOLD: no Sale row, no SalePayment, no Cash & Bank. Hardware revenue is invisible.
   Fix = route hardware through the shared sale service (needs a product decision on
   which model hardware sales live in). Highest-value next engineering item.
2. ~~**Hardware Scan-In may save nothing**~~ **Confirmed and fixed**: no product picker and
   nothing saved; now runs the generic scan-in flow (`tests/test_hardware_scan_in.py`).
   Was: **Hardware Scan-In may save nothing** (form posts `action=""` into a branch that only
   re-renders). Needs a hands-on check with a hardware account.
3. **Rolled-back grocery sales still count as revenue** (rollback only adds a note).
   Fixing changes historical totals — owner decision.
4. **Liquor dashboard**: credit sales counted in revenue but excluded from COGS
   (`views_liquor.py` ~1869 vs ~1899) → profit overstated by the cost of credit sales.
5. **Six cost calculations disagree**: `wallet/utils.compute_business_costs` charges a
   recurring cost once per period whatever its length; `services_costs.period_cost_total`
   charges per month. A MK 100,000/month rent over a 90-day report shows MK 100,000 on
   some screens and MK 300,000 on others.
6. **HQ takings** (`hq/metrics.py:41`) count every Cash & Bank row with a reference,
   including opening capital, cost and payslip rows. HQ-only, not merchant-facing.
7. Cash & Bank has **no DB-level uniqueness** on `related_sale_reference`, and signal
   posting swallows failures → a sale can exist without its cash row.
8. Mpamba payments are labelled Airtel (`payment_allocation.py:36`).
9. Phone sale wizard v1 writes `Sale` without atomic/lock (linked from POS).
10. Layby JSON API (`layby/api.py`) is **unrouted dead code** and references fields that
    don't exist (`provider_ref`, `note`, `agent`). No live risk; delete or rewrite later.
11. cfo app models are branch-scoped with no business FK; `cfo/services/forecast.py` sums
    all tenants. Confirm the cfo app is unused by merchants.

## 5. Duplicated / unnecessarily complicated

- Dashboard routing in ≥7 maps (`tenants/services/business_kind.py`, `views_dispatch.py`,
  `url_home.py`, `post_auth_redirect.py`, `utils_verticals.py`, `views_router.py`,
  `accounts/views.py`).
- Mobile nav: 500-line if/elif in `inventory/mobile_nav.py`; 6 verticals fall back to phones nav.
- Stock-in: clothing ×4, liquor ×3, groceries v1+v2, pharmacy ×2.
- Phone selling: 6 paths. `api_mark_sold` exists 3 times.
- Payment-split UI re-written in 6 templates; `showToast` re-implemented in 13 templates.
- CSS: ~20 stylesheets + 7 competing token sets (brand orange `#ff6a1a` vs `#e85d10`);
  117 templates define their own `:root`.
- Chart.js loaded from CDN per page in mixed versions (52 templates), no shared theme.
- 12 scanner JS files (3 unused).
- `has_*_section` flags are written but never read.
- Signup card grid lists 15 kinds; `mobile_money` and `consultancy` missing.
- Dead: `onboarding/` app, `circuitcity/templates/base.html`, `templates/includes/_sidebar_vertical.html`.

## 6. Must stay specialized

Gym (memberships, renewals, check-in, trainers), Mobile Money (float, cash, commission,
reconciliation — principal is never revenue), Car Hire (fleet, trips), Car Dealer
(individual vehicles), Farm (crops/livestock ledger), Welding (quotes, 3D simulator,
materials), Butchery (intake/yield), Pharmacy (batches/expiry), Liquor (shots/bottles/crates).

## 7. Preservation matrix

| Critical workflow | Protected by | Status on this branch |
| --- | --- | --- |
| Liquor POS sale + credit | `services/liquor_sale.py` untouched; liquor tests | Unchanged |
| Phones POS / IMEI sale | `services/sales.py` untouched; `tests/critical/` | Unchanged |
| Pharmacy sale | receipt_ref now sent; double-submit test | Improved |
| Clothing till / fast sell | untouched | Unchanged |
| Gym payments, check-in, renewals | untouched; gym tests | Unchanged |
| Mobile money transactions & float | untouched | Unchanged |
| General Store sell / stock-in | untouched | Unchanged |
| Energy sell / stock-in | locks added; guard tests | Improved |
| Cement / groceries / welding stock-in | locks + validation; tests | Improved |
| Agent wallet commissions/payouts | atomic + lock; wallet tests | Improved |
| Hardware sell | CSRF enforced; callers send token; tests | Improved (still no Sale row — §4.1) |
| Business settings & switching | Make It Yours is flag-gated (off); no business_kind change | Unchanged when flag off |
| Subscriptions / billing / PayChangu | untouched | Unchanged |
| Data model | one additive table (`capabilities_businessprofile`), one nullable column + index (`inventory_inventoryitem.sku`) | Additive only |

## 8. Test baseline

See `PROGRESS.md` → "Test results" for the baseline (production commit) vs branch run.
