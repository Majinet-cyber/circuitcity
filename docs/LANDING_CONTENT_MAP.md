# Landing page: content inventory and new locations (5 Dec 2026)

The homepage (`/landing/`) was one 6,600-line page with 20 sections. It is now a
short page built on the brief's architecture (navigation, hero, credibility,
four outcomes, marketplace, customer story, explore, final call to action).
Detailed sections moved, unchanged and with their scripts, to their own pages,
rendered by `staticpages/templates/staticpages/explore.html`
(`EXPLORE_PAGES` in `staticpages/views.py`).

| Former homepage section | Now |
| --- | --- |
| Hero ("Stop losing money blindly") with laptop mock-ups and live platform averages | Replaced by the new hero: one promise, one action, one demo labelled "Example figures". The mock-ups were removed (the brief rules them out). The live averages are no longer shown publicly; their API `/landing/api/landing-metrics/` is unchanged |
| Credibility strip | Replaced by three facts: real active-business count (shown only above the threshold, as before), number of industries, runs in the browser |
| Watch Emajinet in action (video) | `/landing/demo/` |
| Most businesses operate blind (problem) | `/landing/product/#problem` |
| MSME statistic (FinScope 2019) | Removed at the owner's request (5 Dec 2026) |
| Visibility. Intelligence. Control. (features) | `/landing/product/#features`; summarised as the four outcomes on the homepage |
| Trusted Infrastructure | `/landing/product/#trusted-infrastructure` |
| How It Works | `/landing/product/#how-it-works` |
| Operations + Marketplace | Homepage marketplace section, rewritten (search box, steps, browse and list links) |
| Business Health Score | `/landing/product/#business-health`; outcome 04 on the homepage |
| Renewable energy (engineering) | `/landing/energy/` |
| Energy demo simulation | `/landing/energy/#energy-demo-simulation` (works as before) |
| Smart recommendations | `/landing/product/#smart-recommendations` |
| Business Simulator | `/landing/product/#business-simulator`; advanced simulator unchanged at `/landing/simulator/` |
| Built for your industry | `/landing/solutions/` |
| Pricing snapshot (30-day trial) | `/landing/pricing/` (unchanged); trial terms repeated in the hero and final call to action |
| Team | `/landing/team/` |
| Impact stories (Promise Fitness & Gym, pharmacy) | `/landing/stories/`; the gym story leads on the homepage with its real dashboard screenshot |
| Testimonials (Yohane Kajanga, Zaina) | Removed at the owner's request (5 Dec 2026); originals in git history (commit 31c821f9's parent) |
| Mission and T.S. Eliot quote | `/landing/team/` |
| Developers & integrations | `/landing/product/#developers` and `/landing/developers/` |
| Final call to action | New final call to action on the homepage |
| Footer | New footer: Product, Solutions, Resources, Company, Legal, support email |

Old links keep working: `/landing/#renewable-energy`, `#business-simulator`,
`#industry-solutions`, `#impact-stories`, `#team`, `#product-demo`, `#features`
and the rest forward to the section's new page (script at the end of `home.html`).
