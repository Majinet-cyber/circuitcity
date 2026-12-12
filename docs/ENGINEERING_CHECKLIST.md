# Emajinet production-hardening checklist

Source of truth for the Phase 2/3 directives (`EMAJINET_Phase_3_Full_Engineering_Prompt.md`, 38 sections).
Branch: `improve/production-hardening`. Production rollback tag: `prod-2026-12-02-restore` (= `mobile-layout-v1` @ 05533d1c).
Render auto-deploys **only** `mobile-layout-v1`; pushing this branch does not deploy.

Status: `done` = implemented and verified by tests; `partial` = some work landed, gaps listed; `todo` = not started.

| # | Section | Status | Notes / evidence |
|---|---|---|---|
| 1 | GitHub checkpoint, all CI green | partial | tests.yml was invalid YAML (fixed); CI critical gate green on GitHub since d790e5f0; full suite still red (backlog, see 27). Failures now surface as public annotations. |
| 2 | Design system (Upya/Yellow, no cards/emojis/gradients) | partial | `static/css/em-ui.css` + `em-theme.css`; liquor, butchery till, store till, clothing till rebuilt. Rest of app pending. |
| 3 | Liquor rules, conversions, selection, dashboard, gamification, credit | partial | Rules/volume ledger/credit/splits done + tests (308). Selection ordering, dashboard redesign, gamification pending. |
| 4 | Phones: custom specs, stock page, IMEI edit, sales/rollback, graphs, alerts | partial | Resale, splits, rollback money done. Custom RAM/ROM, stock filters, IMEI correction, graphs, alerts pending. |
| 5 | Agents / staff / barmen | partial | Agent wallet tables created (were missing); commission without agent fixed. Onboarding, barman flows pending. |
| 6 | Mixed payments everywhere | partial | Shared `wallet/payment_allocation.py`: liquor, phones, butchery, general store, clothing. Pharmacy, gym, others pending. Double posting fixed (`test_cash_posted_once`). |
| 7 | Cash & Bank redesign + accuracy | todo | |
| 8 | General Store | done | Service, serials, mixed carts, splits, reversal; 12 tests + browser 58/58. Barcode scan by IMEI/SKU in search. |
| 9 | Clothing & footwear | partial | One sales path (search + scan), variants, units, returns (real cancellation), discounts, free sizes/colours/shoe sizes, weighted restock; 11 tests + Cypress journey. Dashboard valuation wiring pending. |
| 10 | Butchery | done | Service, g/kg, carcass no double count, wastage, reversal; 23 tests + browser 41/41. Analytics/targets pending (see 22). |
| 11 | Pharmacy incl. data correction | partial | One checkout: base units, expiry/FIFO, prescription rule, splits, undo/delete/rollback, correction posts money, stock-in fixes; 9 tests, pharmacy suites green on PG. Damaged/expired write-off UI pending. |
| 12 | Gym | todo | |
| 13 | Renewable energy | todo | |
| 14 | Farm | todo | |
| 15 | Car hire | todo | |
| 16 | Welding + quotations | todo | Quote PDF tests error on PostgreSQL. |
| 17 | 3D fabrication simulator | todo | |
| 18 | Marketplace | todo | |
| 19 | Data correction app-wide | todo | |
| 20 | Alerts & notifications | todo | |
| 21 | Login/logout, dashboard-first | partial | CSRF/cookie fix; single-business users now land on dashboard (were sent to chooser); open redirect on ?next fixed; Cypress smoke covers login/logout per vertical. |
| 22 | Gamification app-wide | todo | |
| 23 | Graphs never broken/overflowing | partial | Liquor/phones charts fixed (no fabricated data). Others pending. |
| 24 | Mobile-first 320-1440 | partial | Playwright overflow checks for liquor, butchery, store. Others pending. |
| 25 | Landing page | todo | |
| 26 | Financial integrity | partial | See 6; agent wallet tables; recurring cost bug; cost access. |
| 27 | Full pytest + PostgreSQL | partial | Local PostgreSQL 16 (127.0.0.1:5433, `TEST_DATABASE_URL`). Full run on PG: 5559 passed / 604 failed / 13 errors (before clothing work). Triage ongoing. |
| 28 | Cypress E2E all verticals | partial | seed_e2e + strict support; smoke spec for all 17 verticals; journeys: butchery, general store, clothing. Remaining journeys per vertical as audited. Runs locally in Edge (scripts/run_cypress_each.ps1). |
| 29 | GitHub Actions green | todo | |
| 30 | No pre-existing bugs accepted | ongoing | |
| 31 | Checkpoints, sensitive files | partial | Keys/DB backups untracked (still in history; rotation recommended). |
| 32 | Infra scope, R2 | partial | R2 storage wired via env; verification pending credentials in Render. |
| 33 | Time logs & attendance | todo | |
| 34 | Analytics app-wide | todo | |
| 35 | Layby | todo | |
| 36 | Admin/manager/agent wallets | partial | Agent wallet tables; cost views fixed. Payout/pending states pending. |
| 37 | Execution order | - | Following section 37 order. |
| 38 | Final report | todo | |

## Commits on this branch (newest first)
- 515d72cc Cypress groundwork, CI seeding, annotations
- bd4dcd10 Pharmacy overhaul; dashboard-first; open redirect
- d790e5f0 CI repairs; liquor stock 500; Product.code; wallet manager checks
- 860f5797 Clothing: one sales path, real returns, free sizes/colours
- 45b457e6 Fix liquor double posting to Cash & Bank; shoe sizes
- 9df2bc46 Wallet: agent wallet tables; recurring costs; cost access
- a0a0270f Tests: TEST_DATABASE_URL for local PostgreSQL
- cf050731 General Store
- 28d58a17 Butchery
- (earlier) phones, payments, liquor, auth, UI, R2, security untracking

## How to run
- SQLite: `python -m pytest -p no:cacheprovider -q`
- PostgreSQL: start the local cluster, then `TEST_DATABASE_URL=postgres://emajinet_test@127.0.0.1:5433/emajinet_test python -m pytest ...`
- Browser (Playwright, Edge): `python tests/e2e/<vertical>_workflow_browser.py http://127.0.0.1:8765 artifacts/e2e-<vertical>` after the matching `scripts/dev_seed_*_demo.py`.
