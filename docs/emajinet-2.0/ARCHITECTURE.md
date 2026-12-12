# Emajinet 2.0 — Architecture

## The model in one table

| Concept | What it is | Where |
| --- | --- | --- |
| Owner account | A Django user | `auth.User` |
| Business (workspace) | Independent tenant: own stock, money, staff, reports, subscription | `tenants.Business` |
| Branch | A location of one business | `inventory.Location` |
| Activity (department) | Something a business does *inside* one workspace (liquor, phones, salon) | `capabilities.registry.ACTIVITIES` |
| Capability | An operational tool (IMEI, layby, appointments) | `capabilities.registry.CAPABILITIES` |
| Revenue model | How money is made | `capabilities.registry.REVENUE_MODELS` |
| Permission | Who may do what | `Membership.role` (+ vertical decorators) |

Principles: identity is descriptive; capabilities decide functionality; product
attributes decide behaviour; permissions decide access; financial records decide truth.

## Two ways to grow (mandate §6)

- **Option A — separate business.** Already supported: `/tenants/create/` makes another
  workspace under the same user; switch with the topbar or `/tenants/choose/`.
  Records never mix. *Missing:* owner-level consolidated report (planned, Stage G).
- **Option B — add an activity.** `Settings → Make it yours` stores activities in
  `BusinessProfile.activities`. The business keeps its `business_kind` (home experience,
  routing, dashboards) and its records. Capabilities from the new activity become
  available to whatever reads `resolve_capabilities()`.

## Capabilities

```python
from capabilities.resolver import resolve_capabilities
caps = resolve_capabilities(request.business)
caps.has("imei"); caps.has_activity("phones_electronics"); "layby" in caps
```

Resolution: profile activities (else derived from `business_kind` + legacy section flags
+ General Store departments) → baseline + activity capabilities + `KIND_EXTRA_CAPABILITIES`
(what the legacy vertical already offers) → merchant overrides (core ones can't be
switched off) → drop capabilities whose prerequisites are off. Cached per request on the
business instance. Read-only; no DB writes.

Existing businesses have no profile and resolve to exactly what their vertical offers,
so there is no data migration and no repeated onboarding.

`BusinessProfile.capability_overrides` stores **only explicit merchant choices**, so better
defaults later still reach merchants who never touched a switch.

## Onboarding recommender

`capabilities.taxonomy.recommend(description, offerings, revenue_models, answers)` is a
rules engine (aliases, multi-word weighting, operating answers) returning activities, a
home `business_kind` and capabilities. No AI dependency. "Other" is first-class: unmatched
text still yields a complete setup. Mixed product activities → General Store home.

## Feature flags

| Flag | Default | Effect |
| --- | --- | --- |
| `EMAJINET_MAKE_IT_YOURS` | off | Settings → Make it yours page + link |
| `EMAJINET_ONBOARDING_V2` | off | Signup step 2 describe box + `/settings/make-it-yours/recommend/` |
| `EMAJINET_ASSET_LIBRARY` | off | `/assets/` library, jersey maker, merchant picture uploads |
| `EMAJINET_CATALOG` | off | `/catalog/` browse + "My catalog", shared picker in product forms, optional vehicle cost fields |
| `EMAJINET_PILOT_BUSINESS_IDS` | empty | Comma-separated business ids that get 2.0 features with the flags off |

Rollback = turn the flag off. Profiles stay in their own table and are ignored by every
legacy code path, so records created while on are harmless when off.

## Universal catalog

Layers, each separate (no Cartesian product rows):

| Layer | Where | Owned by |
| --- | --- | --- |
| Department / category tree | `catalog.Category` (parent FK) | HQ (seed + admin) |
| Brand | `catalog.Brand` | HQ |
| Template (product or service, attributes, units, picture) | `catalog.Template` | HQ; merchant suggestions via `CatalogContribution` |
| Vehicle make / model / aliases | `inventory.CarMake`, `CarModel` (shared with car dealer, hire, spares) | HQ |
| Merchant focus and history | `BusinessCatalogFocus`, `TemplateUse` | merchant |
| Merchant product, stock, price | existing vertical tables, unchanged | merchant |
| Picture | `assetlib` registry id on category/template | HQ; merchant uploads in `MerchantAsset` |

Seeds live in `catalog/data/*.py`, are validated (`catalog.seed.validate`), versioned
(`SEED_VERSION`) and idempotent: they create missing rows, refresh only unreviewed seed rows,
and never delete. Templates carry no prices, stock or barcodes. Lookups go through
`catalog/services.py` (`search`, `effective_focus`, `find_vehicle`), paginated, so the page
never loads the whole catalog. Forms include `catalog/_picker.html`, which only fills fields
the merchant can still edit.

## Rejected alternatives

- *New tables per department / a unified ledger now.* Rejected for this stage: the
  financial audit shows six cost calculators and per-vertical revenue queries; a new
  ledger without reconciliation tests would create a competing source of truth.
- *Rewriting `business_kind` into a many-to-many.* Rejected: 1,360 branches in 226 files
  read it. It stays as the home experience; activities layer on top.
- *AI classification in onboarding.* Optional later; the rules engine covers the
  mandate scenarios (see `capabilities/tests`).

## Next integration points (in order)

1. Done: nav hides switched-off tools (`capabilities/nav.py`, applied in
   `tenants/context_processors.py`); signup suggests a type (`recommend_api`).
2. Persist the signup description into `BusinessProfile` on business creation.
3. Department snapshot on sale lines
   (additive nullable column) for department P&L.
