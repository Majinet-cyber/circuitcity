# Landing page: what is on the homepage and where everything else lives (5 Dec 2026)

The owner rejected the short minimalist homepage (commit 03544ef1). The homepage
(`/landing/`, `staticpages/templates/staticpages/home.html`) is the original
Emajinet design again, restored from commit 8d2e8a6d, then refined:

- Hero (12 Dec 2026 brief, see `docs/landing/README.md`): "Stop losing money
  blindly. Know your real profit every day.", one supporting sentence,
  "Start free trial" (manager signup) and "See how it works" (#how-it-works),
  the trial line, and a straight-on laptop showing one example jersey sale
  (demo data, no requests) with a Shop / Energy switch and Replay. Below it,
  one line with the active business count (only above the existing
  threshold). The aggregate revenue and margin averages are no longer shown.
- Marketplace section: one compact "Majinet Phone Financing" row linking to
  Tenga's phone plans (`id="financing"`, the nav target). The solar PayGo link
  sits in the renewable energy band.
- Design layer (end of the main `<style>` block, also in `explore.html`): one
  typeface (Schibsted Grotesk), one warm neutral palette plus Emajinet orange,
  flat solid buttons, hairline borders instead of card shadows, open ruled
  columns instead of boxed card grids, quiet sentence-case section labels, and
  charcoal bands for the product video, renewable energy and developers.
- No stock indigo/violet accents, gradient text, glows, rainbow cards or emoji
  (tested in `tests/test_landing_owner_direction.py`).
- Four-card sections lay out 2 x 2 on tablets and 4 across on wide screens.

## Section order on the homepage

Hero and live counts, product video, the problem, features, how it works,
recommendations, Business Simulator, marketplace (with phone financing), renewable energy, energy
simulation, pricing, team, mission, quote, developers, final call to action.

## Removed from the homepage at the owner's request (5 Dec 2026)

| Section | Where it is now |
| --- | --- |
| Testimonials (Yohane Kajanga, Zaina) | Not on the homepage. Originals in git history (8d2e8a6d) |
| Industry verticals strip ("Built for your industry") | `/landing/solutions/` |
| Business Health Score | `/landing/product/#business-health` |
| MSME statistic (FinScope 2019) | Removed |
| Customer stories ("Real businesses. Real proof.") | `/landing/stories/` only |
| Trusted Infrastructure (PayChangu, Twilio, SendGrid) | Removed from the homepage and the product page |

## Explore pages

`/landing/product/`, `/landing/energy/`, `/landing/solutions/`,
`/landing/stories/`, `/landing/team/` and `/landing/demo/` remain. They render
`staticpages/templates/staticpages/explore.html` (`EXPLORE_PAGES` in
`staticpages/views.py`) with the shared navigation and footer partials, and
follow the same colour and no-emoji rules.

## Search (SEO)

- Homepage title and description name what Emajinet is and where
  ("Inventory, Sales & Business Management Software in Malawi").
- Each explore page has its own description (`meta_description` in
  `EXPLORE_PAGES`).
- Share image: `static/img/og-emajinet.png` (1200 x 630).
- Structured data: Organization, SoftwareApplication, WebSite.
- `robots.txt` no longer blocks `/static/` (Google must load CSS, JS and
  images). `/media/` uploads stay blocked.
- `sitemap.xml` lists only final URLs (not `/`, which redirects) and now
  includes the explore pages, developers and the marketplace.
- Owner step: verify the domain in Google Search Console and submit
  `https://www.emajinet.africa/sitemap.xml`.
