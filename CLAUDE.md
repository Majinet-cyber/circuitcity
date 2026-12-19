# Emajinet — Engineering Constitution

Emajinet is the business operating system for African businesses. Real merchants,
including paying ones, run their day on it. Read this before changing anything.
`AGENTS.md` points here; keep one copy of the rules.

## The rule above all rules

**Refine. Consolidate. Extend. Preserve. Never destroy.**
Existing businesses must experience every change as an upgrade, not a restart.

## Permanent principles

1. Existing businesses come first. No change may lose or alter their stock,
   prices, sales, money records, debts, laybys, memberships, staff, roles,
   settings, branches, subscriptions or history.
2. Refine, never destroy. Never replace a better existing component with a
   worse generic one.
3. Reuse before creating. Search the repo (and `git log -S`) before writing a
   new component, icon, service or flow.
4. Inspect git history before replacing valuable functionality; recover lost
   gains where it doesn't undo later fixes.
5. Improvements should compound across every business that can use them.
6. Shared capabilities beat per-vertical copies. Don't add a new vertical stack
   when a capability combination will do.
7. Merchants own their configuration. Business identity (`business_kind`) is a
   description and a default, not a restriction.
8. Separate businesses stay isolated (tenant = `tenants.Business`). Departments
   and activities live *inside* one business; never confuse the two.
9. Businesses expand through settings, without developers.
10. Product and service attributes decide operational behaviour (IMEI, sizes,
    units, expiry), not the business label.
11. Advanced capabilities stay available but never compulsory.
12. One design language, one canonical asset registry, one shared sales flow,
    one shared stock-in flow, one shared success experience — where the
    business rules allow it.
13. Specialized intelligence stays specialized: a gym is not a grocery, a mobile
    money withdrawal is not a sale, consultancy is not a stock movement.
14. Financial accuracy beats visual polish. Money is `Decimal`, never `float`.
    Money writes are atomic, locked where they race, and idempotent.
    Transfers are not revenue; stock purchases are not COGS; a mobile money
    principal is not commission.
15. Security and tenant isolation are foundational. Use `tenants.scoping`
    helpers; cross-tenant access returns 404.
16. No fictitious business records. Seeded catalogs are suggestions/templates:
    no invented stock, prices, barcodes, sales, reviews or listings.
17. No unvalidated credit decisions. Financial readiness ≠ credit risk.
18. No destructive migrations without explicit owner authorization. Migrations
    are additive; new columns are nullable or defaulted.
19. No production deployment without the owner's approval (see below).
20. No knowingly unresolved critical regression. Don't weaken or skip tests to
    get green. Report pre-existing failures separately from new ones.
21. Every significant change is verified (tests + the rendered screen).
22. No unnecessary complexity: no microservices, no premature frameworks.
23. Keep Opportunities and Tenga as separate products with explicit consent
    boundaries; no automatic sharing of merchant financial data.
24. One global user identity, many business memberships. An invite adds a
    membership; it never overwrites the account, resets the password, changes
    roles elsewhere or reveals other memberships. Memberships never leak data
    across tenants; removing one leaves the person and their other stores intact.
25. Business names never break layouts. Avatar, notifications, profile menu,
    logout and the workspace switcher stay reachable at 320–1440px
    (`static/css/em-shell.css`). Fix layout constraints; don't hide overflow.
26. Merchants can expand an existing business (departments, activities) or
    create an independent workspace — their choice.
27. One shared product and service catalog (`catalog/`), alongside the one
    asset registry.
28. Inspect real rendered interfaces and complete the functional workflow
    (setup → product → stock in → sale → report) before declaring success.
29. Keep the experience premium, mature and enjoyable: credible engineering
    tools, no toy simulations or random numbers posing as results.
30. Exercise independent engineering judgment within these safeguards; future
    agents must not need the founder to repeat these principles.

### Unification rules (owner mandate, 2026-12-11)

Binding register: `docs/EMAJINET_UNIFICATION_STATUS.md`. Read it before each task;
work the first unfinished milestone; don't divert into unrelated features.

31. One of each: dashboard framework, chart system, product picker, stock-in,
    sell, success component, catalog, asset registry, business configuration.
    Extend the shared one; never add a per-vertical copy of these.
32. Identity describes; capabilities decide functionality; product attributes
    decide behaviour (units, variants, IMEI); permissions decide access. Which
    screens a business uses is decided only in `tenants/services/engine.py`.
33. Configuration is not inventory: choosing activities never creates products,
    stock, prices or barcodes. Available never means compulsory.
34. No unwanted defaults: a General Store starts with zero departments; nothing
    the merchant didn't choose is switched on; nothing they switched off is
    switched back on. Unknown or blank kinds never become Phones.
35. No fake numbers in merchant workspaces: no sample revenue, mixes, insights or
    trend bars. Show real zeros, or say the data isn't recorded.
36. Unknown cost is not zero cost: never let missing costs inflate profit.
37. Don't expose inferior legacy screens as the ordinary path; keep their
    backends and their existing users working.
38. Statuses are evidence-based: implemented ≠ integrated ≠ verified ≠ released.
    Passing tests are not proof of a finished merchant experience; local is not
    production. Never declare incomplete integration done.

## Deploy and branch safety

- Render service `circuitcity` auto-deploys **`mobile-layout-v1`**. Never push,
  merge or force-push to it without the owner's explicit go-ahead.
- Work on a feature branch. New behaviour ships behind a feature flag
  (`cc/settings.py`, `EMAJINET_*` env flags, default off) until verified.
- Never touch PayChangu / Airtel Money integration code without being asked.
- Never run destructive commands against production data.

## Architecture map (where things live)

| Concern | Where |
| --- | --- |
| Tenant / business | `tenants/models.py` `Business` (`business_kind`, `has_*_section`), `Membership` (roles) |
| Active business resolution | `tenants/resolution.py`, `tenants/middleware.py`; scoping in `tenants/scoping.py` |
| Vertical codes | `inventory/business_kinds.py` (`BusinessKind`) |
| **Capabilities (2.0)** | `capabilities/` — registry of activities + capabilities, `resolve_capabilities(business)`; see `docs/emajinet-2.0/ARCHITECTURE.md` |
| Vertical dashboards / views | `inventory/verticals/*.py`, `inventory/views_*.py` |
| General Store (unified-engine prototype) | `inventory/models_mixed_retail.py`, `inventory/mixed_retail_seed.py`, `inventory/services/mixed_retail.py` |
| Stock-in category registry | `inventory/catalog/registry.py` |
| **Visual assets (2.0)** | `assetlib/registry.py` — the one place for icons, logos, jerseys, illustrations. Look here before drawing anything; add new art to `assetlib/svg_sources.py` / `jerseys.py` and run `manage.py build_assets`. Tags: `{% load assets %}` |
| **Universal catalog (2.0)** | `catalog/` — departments, brands, product/service templates, units, vehicle library lookups (`catalog/services.py`); seed data in `catalog/data/`; picker partial `catalog/_picker.html`. Templates are suggestions only: never prices, stock or barcodes |
| Settings hub | `/accounts/settings/` → `circuitcity/accounts/services/settings_hub.py`, `templates/inventory/settings.html` |
| Tests | `pytest.ini` testpaths; Postgres via `TEST_DATABASE_URL`; Cypress in `cypress/` |

## Working notes

- Run tests on Postgres: start `%LOCALAPPDATA%\emajinet-pg` on port 5433 and set
  `TEST_DATABASE_URL=postgres://emajinet_test@127.0.0.1:5433/emajinet_test`.
  `pytest -m critical` is the release gate.
- 2.0 transformation state, audit and roadmap: `docs/emajinet-2.0/`.
  Update `docs/emajinet-2.0/PROGRESS.md` at the end of every stage.
- `docs/` holds hundreds of historical `*_SUMMARY.md` files; prefer the
  `docs/emajinet-2.0/` set and `docs/ENGINEERING_CHECKLIST.md` for current truth.
