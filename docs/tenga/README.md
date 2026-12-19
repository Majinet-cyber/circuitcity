# Tenga financing on Emajinet (12 Dec 2026)

Emajinet handles discovery; Tenga owns financing terms, applications, approval
and repayments. Emajinet only links to Tenga's public site. No lending, KYC,
checkout, iframe, login sharing or application form lives in Emajinet.

## Where it appears

| Place | What | File |
| --- | --- | --- |
| Homepage `/landing/` | One compact section `#financing`, after `#marketplace`, before `#renewable-energy` | `staticpages/templates/staticpages/home.html` |
| Homepage nav (desktop + mobile) | **Financing** → `#financing` (76px sticky-header offset) | same |
| Homepage footer | **Financing with Tenga** → Tenga | same |
| Other public pages | Nav **Financing** → `/landing/#financing`; footer **Financing with Tenga** → Tenga | `partials/site_nav.html`, `partials/site_footer.html` |
| `/landing/energy/` | One quiet solar line at the end of the solar section | `staticpages/templates/staticpages/explore.html` |
| `/marketplace/` (no filters) | One "Pay over time with Tenga" row before the results, both options | `templates/marketplace/public_home.html` |
| `/marketplace/?vertical=phones` | Phones row only | same |
| `/marketplace/?vertical=energy` | Solar row only | same |
| Other categories, searches, price/area filters | Nothing | rule: `staticpages/tenga.py` `marketplace_variant` |
| Listing page | "Explore Tenga phone plans" under the seller's price, checkout and contact actions, only for a reliably identified handset | `templates/marketplace/listing_detail.html`, rule: `listing_kind` |
| Checkout, receipt, payment return, storefront cards | Nothing | — |

One shared helper (`staticpages/tenga.py`), template tags (`staticpages/templatetags/tenga.py`:
`{% tenga_financing %}`, `{% tenga_url %}`) and one partial
(`staticpages/templates/staticpages/partials/tenga_financing.html`).

## Destinations

| Purpose | Link | URL |
| --- | --- | --- |
| General | Financing with Tenga | `https://tenga.emajinet.africa/` |
| Smartphones | Explore phone plans | `https://tenga.emajinet.africa/#phones` |
| Solar | Learn about solar PayGo | `https://tenga.emajinet.africa/#solar` |

Plain same-tab HTTPS links: no query strings, no customer, search, listing, merchant,
price, IMEI or session data. `referrerpolicy="strict-origin"` sends only Emajinet's
origin (so Tenga can count referrals). No redirect endpoint; the base URL must be
plain `https` or it falls back to the default.

## Changing availability later

- `TENGA_SOLAR_STATUS` (Render environment variable): `available` (default, owner
  decision 12 Dec 2026) or `coming_soon`. One change updates every placement.
- `TENGA_BASE_URL`: defaults to `https://tenga.emajinet.africa`.

Note: on 12 Dec 2026 Tenga's own `#solar` section still read "Solar PayGo · Coming soon"
with no enquiry form. Update Tenga's page so the two sites agree.

## Item classification (what qualifies for a listing-level link)

A listing gets the phone-plans link only when it is in the `phones` category AND
linked to an in-stock unit of the same business whose identifier is a valid 15-digit
IMEI (Luhn). Titles, keywords and the seller's business type alone never qualify;
accessories, chargers, laptops and barcoded items don't.

Known gaps:
- An IMEI identifies a mobile handset, not specifically a smartphone (a feature phone
  would also qualify). The link wording ("Explore Tenga phone plans", "Models and
  prices on Tenga may differ") makes no claim about the item itself.
- Solar home systems have no structured type on listings (the energy "category" is
  free text), so no listing-level solar link is shown. Adding a structured product
  type for energy listings would allow it.
- No "Finance this phone" exact-item action: there is no authoritative Tenga offer
  mapping (merchant + model + variant + verified URL).
- Click analytics: Emajinet has no event-tracking system for public pages, so no
  `tenga_financing_click` is recorded. Referrals are visible to Tenga via the referrer
  origin. Applications and financed sales need confirmation from Tenga.

## Verification

- `tests/test_tenga_financing.py` (31 tests).
- Screens: `docs/tenga/screens/` (before/after homepage, Marketplace, listing at 390
  and 1366 px; financing blocks at 320/360/390/768/1366).
