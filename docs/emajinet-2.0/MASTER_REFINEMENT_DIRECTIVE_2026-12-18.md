# Master product refinement directive (owner, 2026-12-18) — condensed

Refinement, not rebuild. Preserve existing work and production data.

1. **Benchmarks:** Liquor, Phones and Clothing dashboards (cards, charts, financial summaries, illustrations,
   gamified flows). Extract their patterns into the shared design system; don't flatten them.
2. **One Emajinet identity** from the landing page: typography, nav, headers, sidebars, bottom nav, buttons,
   fields, corners, spacing, shadows, money displays, dialogs, toasts, loaders, empty/error states, charts,
   product picking, settings.
3. **Green application icons everywhere** (nav, sections, actions, sidebar, mobile nav). Semantic colours
   only for danger/warn/error. Not Tenga orange. Real product art, payment-provider brands and chart series
   keep their own colours.
4. **No colour chaos:** central tokens; brand green, white/neutral surfaces, charcoal text, coordinated
   pastel cards, soft pink money cards, mint/champagne accents, consistent status colours. Keep Liquor/Phones
   cards. No rainbow lines or random gradients.
5. **Premium dashboard for every vertical** (General Store, Phones, Liquor, Clothing, Gym, Pharmacy,
   Butchery, Farm, Car Hire, Car Dealer/Auto Parts, Welding, Energy, Hardware, Beauty, Bakery, Professional
   services, Custom) — inspect the real list, skip none.
6. **Financial cards** where relevant (sales, expenses, gross/net profit, cash, bank, Airtel Money, other
   methods, stock value, receivables, layby, commissions, quotes) — real records only.
7. **Keep vertical functions:** Phones (IMEI, devices, brands/models, accessories, returns, commissions),
   Liquor (bottles/shots/crates/packs/wine, conversions, editable prices), Clothing (sizes/colours, jerseys,
   gamified), General Store (mixed basket, barcode, departments; never preselect phones), Farm (inputs,
   tools, machinery catalogue; mature dashboard), Welding (materials, discs, rods, quotes, labour, jobs,
   profitability), Energy (solar sizing, quotes, projects), Beauty (appointments, services, commissions),
   Bakery (custom orders, ingredients, deposits, balances, delivery dates).
8. **Onboarding:** ask what they sell/provide and how they earn (products, services, labour, consultancy,
   projects, rentals, appointments, subscriptions, custom orders, mixed); suggest an editable configuration;
   custom identities; history preserved on change.
9. **Catalogue & illustrations:** recognisable art; Malawi-relevant catalogues (phones, clothing, groceries,
   oils, vehicle accessories, hardware, fertiliser, discs, welding kit, farm tools/machinery, beauty, baking,
   stationery, solar). Suggestions ≠ stock; no invented quantities or prices.
10–12. **Auth:** email+password, Google Sign-In (backend token verification, no unsafe linking, no
   privileges from an email), TOTP MFA (mandatory for HQ, owners, finance admins; encrypted secrets, hashed
   recovery codes, no replay, no code logging, controlled rollout, never lock owners out), invitations,
   recovery, sessions, suspension, revocation, rate limiting, suspicious-activity monitoring; fresh auth for
   sensitive actions. Maintained libraries, no costly subscriptions.
13. **Tenant + store isolation** audited on every endpoint, query, report and export; store permissions
   enforced on the backend (Area 25 manager ≠ Area 50/Salima); automated denial tests.
14. **Audit trails** for adjustments, returns, refunds, expenses, inventory, commissions, prices,
   reconciliation, permissions, settings (who, when, before, after, reason). No duplicate sales/payments.
   PayChangu/Airtel untouched except verified webhook authenticity + idempotency.
15. **Demo-data reset:** owner-only, preview, category selection, fresh auth, typed confirmation, backup,
   audit, tenant-scoped; real transactions archived / new period, never silently deleted.
16. **HQ Security Centre:** account health, staff status, MFA enrolment, sessions, suspicious and failed
   sign-ins, roles, incidents, integration health, errors, audit logs.
17. **PWA/mobile:** icons, install, splash, safe areas, nav, keyboard, scanner; fast checkout and stock-in;
   offline without duplicate sales or stock drift.
18. **Updates:** plain merchant notice; technical notes for admins only; never lose unsaved work.
19. **Bug + security audit** (OWASP): access control, IDOR, SQLi, XSS, CSRF, uploads, PII exposure,
   hardcoded secrets, sessions, payment/sale duplication, calculations, commissions, stock sync, broken
   buttons, layout, stale cache, dependencies. Safe environments only; never claim "unhackable".
20. **Visual QA of every vertical** against Liquor/Phones, mobile included; keep polishing until equal.
21. **Tests** for registration, Google, MFA, invites, roles, tenant/store isolation, sales, returns, stock,
   commissions, payments, quotes, reset auth, dashboard maths, switching, mobile, offline. Logical commits,
   version bump, correct branch, CI green, owner-approved deploy, honest report.
