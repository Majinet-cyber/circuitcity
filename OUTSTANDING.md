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

## Next (priority order)
1. Product rows with thumbnails and -/qty/+ steppers (reference); recently sold; favourites.
2. Product imagery: licensed/self-made thumbnails stored locally; merchant photo upload; category fallback.
3. Products section as a light stockroom (image, stock, price, quick actions; detail screen for the rest).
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
