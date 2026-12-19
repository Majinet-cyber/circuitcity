# Landing page hero, laptop demo and phone financing (12 Dec 2026)

Brief: `Emajinet_Landing_Claude_Prompt` (owner). Files: `staticpages/templates/staticpages/home.html`,
`staticpages/views.py`, tests in `tests/test_landing_hero_demo.py` (new), `tests/test_landing_page.py`,
`tests/test_tenga_financing.py`.

## What was wrong (observed, local = production build 0fc62a6)

1. Two bulky metric boxes between the buttons and the laptop. "Avg. daily revenue tracked" and
   "Avg. margin visibility" are platform aggregates (gross profit / revenue across qualifying sales),
   not what a merchant can expect. The refresh endpoint (`platform_stats_api`) counts every business,
   the page counts only ACTIVE ones, so a refresh could swap definitions.
2. At split-screen widths (≤900px) the laptop dropped below both boxes: the visitor saw headline,
   buttons, then two stat cards before any product.
3. The laptop was tilted (`perspective rotateY(-10deg)`), had an orange glow, a thick base,
   browser dots and a hover tilt. Its panels were tiny dashboards; the Business panel even showed
   live platform KPIs next to sample data.
4. A perpetual 5 s timer switched to the green Energy dashboard mid-read. The whole preview was
   `role="img"`, so nothing inside was readable or operable.
5. 769–1023px: the logo ran into the nav links and the "Get Started Free" button was clipped.
6. Buttons were centred while the copy was left-aligned on tablets.

## What it is now

- Copy: one H1 (unchanged), the supporting sentence, **Start free trial** (manager signup),
  **See how it works** (#how-it-works), trial line from `settings.BILLING_TRIAL_DAYS` (what signup grants).
- Laptop: straight-on, fine charcoal bezel, slim base, one soft contact shadow. Title **Emajinet Ops**,
  label **Example sale**. Shop storyboard (demo data): jersey from the asset registry (`jersey`),
  8 in stock, cost MWK 18,000, price MWK 30,000 → "Sale recorded · MWK 30,000" (row becomes a receipt)
  → "7 left in stock" → "MWK 12,000 gross profit · 40% margin". Holds; **Replay sale** replays.
  Caption: gross profit on one sale, before business expenses.
- Behaviour: starts when 45% visible, pauses offscreen and in background tabs, no network calls,
  no interval timers. Reduced motion and no-JS show the final result (server renders `data-step="3"`;
  an inline script sets step 0 before paint only when motion is allowed). Controls are real buttons
  outside the screen and only appear with JavaScript.
- Energy: same footprint, one bar chart (7-day generation forecast) and the outcome, labelled
  "Sample figures". The full energy simulation further down is unchanged.
- Narrow screens: container queries drop the cost/price row and the equation; the result stays ≥22px at 320px.
- Proof: one line, "N active businesses run on Emajinet" (ACTIVE status, existing threshold). The live
  averages are no longer fetched by the homepage (`landing_metrics_api` still exists).
- Nav: menu button below 1024px; primary nav action reads **Start free trial**.
- Marketplace: compact **Majinet Phone Financing** row beneath the shopping actions with the exact copy and
  `https://tenga.emajinet.africa/#phones` (via `tenga_url`). The separate financing section is gone; the solar
  PayGo line moved to the renewable energy band (shared `tenga_financing ... "line"` partial).

## Pricing check (no plan rules changed)

`billing/pricing.py` and `staticpages/pricing_config.py` agree: Starter 20,000, Growth 60,000, Pro 120,000 MWK
a month, 30-day trial. Signup asks for no card. Inconsistency flagged: signup grants
`settings.BILLING_TRIAL_DAYS` (env `BILLING_TRIAL_DAYS`, default 30) while `billing/pricing.TRIAL_DAYS` and
`pricing_config` hard-code 30, so an env override would make the pricing page wrong. The hero now reads the
setting; the pricing page and final call to action still say 30.

## Evidence

`screens/`: `before-{prod,local}-{1366,875,390}.png` (+ `-875-after-5s`), `after-local-{1366,875,390}.png`,
`demo-storyboard-875.png` (states and Energy), `sale-demo-1366.gif` (recording), `financing-{1366,875,390}.png`,
`energy-solar-line-1366.png`, `after-nojs-875.png`, `after-zoom200.png`.
Checked at 320, 360, 390, 430, 768, 854, 875, 1024, 1366, 1440: no horizontal overflow, no clipped text,
title clear of the sticky nav, targets ≥40px, no console errors; order headline → action → preview → proof
on single-column widths. Failed APIs (500) leave the page complete.

## Gaps

- Not measured: whether more visitors start trials. Needs analytics after release.
- The jersey is the registry's blank shirt; the demo is an illustration, not a screenshot of the product.
- "Financing" nav jump lands with the row mid-screen (content above loads late); the row is visible.
