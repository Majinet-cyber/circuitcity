# Outstanding work (live list)

Branch `improve/production-hardening` → production `mobile-layout-v1` (Render auto-deploy).
Update this file with each shipped batch: what is done, what is left, commit, test result.

## Done (2026-12-04 batch)
- Liquor product edit: duplicate name (prod IntegrityError, `/liquor/products/39/edit/`) is now a clear
  form error with a link to the existing product; name field no longer browser-autofilled. Test:
  `test_product_edit_duplicate_name_is_a_form_error_not_a_crash`.
- Merchant prices: new `/liquor/prices/` bulk screen (bottle/shot/glass/six-pack prices, crate size);
  stock-in takes and remembers the selling price per bottle, keeps cost decimals (50,420.17), shows
  potential revenue/gross profit; picker grouped by category. Past sales never changed.
- CSRF: fetch shim always sends the current cookie token (stale `{{ csrf_token }}` in pages caused 403s);
  HQ read a non-existent `csrftoken` cookie (prod: "incorrect length" on set-plan/activate); stale
  sign-in/invite pages recover with a fresh GET (never replay); bfcache pages reload.
- Stuck "Processing": same-origin unsafe fetches time out after 45 s with a "check before retrying" error,
  so every page's error handler restores its button.
- Notifications: sale/agent/low-stock/milestone notifications are saved with their business; header,
  list, dropdown and mark-all-read show only the active workspace (legacy NULL-business sale rows hidden
  from other businesses).
- HQ: real data only (see commit cbbdb5aa).
- Liquor credit: no approval queue, part-payments, reversals (dafed0fa).

## Done (2026-12-04 batch 2)
- Liquor sell starts on category tiles (products + bottles per category); payment methods in a 3-column
  grid (all reachable); one restrained "Sale recorded · MK x · items · method" confirmation.
- Drink groups: water, soft drinks, energy, mixers, juice, snacks (MerchProduct.category_group; counted,
  case of N or single). Beer can be received as loose bottles.
- Public "active businesses" counter is the real DB count (was hard-coded 34).

## Done (2026-12-04 batch 3)
- Price editable during the sale: tap the price on any cart line (or a unit with no price) -> bottom
  sheet with quantity, price, line total, below-cost warning, "Save as my price" (managers). Recorded
  price is what is charged/received; defaults change only when saved; history untouched. Credit/split too.
- Sell screen lists products that cannot be sold yet (no bottle/serving size) with links to fix them.
  Prod finding (read-only): Amarula and 11 other spirits/whisky/wine rows have no bottle/shot size and
  round-number prices that look seeded (e.g. whisky "20 bottles per crate"). Merchant must confirm.
- Prices screen: search, collapsible categories, Save at top and bottom (never covers inputs), only
  changed fields posted.
- Identity card (greeting + name + role + business + vertical + quote of the hour) on every vertical
  dashboard; liquor/phones order: identity, quote, banner+actions, money, target.
- tests/test_dashboard_context_normalization.py selected businesses by subdomain (not supported); now by session.

## Done (2026-12-04 batch 4)
- Sell: product rows with drawn bottle/can thumbnail in brand colour, size, stock, tappable price and
  - qty + stepper; extra units (bottle of a spirit, six-pack) as chips.
- Products page: grouped by category, search, Available/Low/Out filter, price per main unit, Receive/Stock/Edit.
- Liquor dashboard trend: revenue and gross profit (profit only from sales with a recorded cost).
- Mobile Stock In opens the receiving screen. Inventory hub counts from the stock ledger (was 0 bottles from
  old shift snapshots); invented 100-bottle "capacity" bars removed.
- Payment buttons: Airtel/TNM logos (existing repo assets), cash/bank/credit/split icons.
- Below-cost warnings on Prices screen and product form (never blocking).

## Next (priority order)
1. Merchant product photos: needs MerchProduct.photo (additive migration) -> take a production DB backup first
   (owner action on Render), then add upload + use in POS/products.
2. Recently sold / favourites shortcuts on the sell screen.
4. Dashboard: personalised identity card + pink banner + quote, revenue vs gross-profit chart, low stock,
   top sellers (reference image 2). Verify "today revenue vs today sales" consistency.
5. Analytics: compact Today | 7 days | Month + Filter drawer; vertical-relevant filters only.
6. Cash & Bank: tap balance → transactions; transfers/capital/repayments clearly separated.
7. HQ: contract upload investigation (R2, private, signed URLs), Bug Monitor mobile cards, subscriptions
   lifecycle audit (PayChangu/Airtel untouched).
8. Phones: restore brand cards + Sell/Scan/Stock/Rollback card; IMEI checksum; custom RAM/ROM; resale
   after return; shared scanner (torch, camera select, release on close).
9. Mobile forms: shared field component audit at 320/360/390/414.
10. Other verticals (pharmacy, clothing, general store, butchery, gym, energy, farm, car hire, welding,
    simulator, attendance, layby, marketplace, wallets) — see earlier briefs.
11. CI: full suite, Cypress, Playwright workflows still red.
