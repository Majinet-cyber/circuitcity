# Offline mode (shared sync engine)

Status 2026-12-18: implemented, tested, browser-verified locally. **Not released.** Off by default.

## Turning it on

| Env | Meaning |
| --- | --- |
| `EMAJINET_OFFLINE=1` | on for every business |
| `EMAJINET_OFFLINE_BUSINESS_IDS=12,40` | pilot: on only for these businesses |
| `EMAJINET_OFFLINE_SESSION_HOURS` | how long a phone may keep recording offline after the last time the server confirmed the sign-in (default 72) |

Rollback = unset the flag. On the next page load the `base.html` cleanup script unregisters
`/offline-sw.js` and deletes the `em-offline-*` caches (verified in a browser). Records still
waiting in a phone's IndexedDB stay there and sync when the flag is turned back on — so turn the
flag off only after HQ device monitoring shows phones at 0 waiting, or expect a delay, never loss.

## What works offline today

- General Store till (`/mixed-retail/sell/`): cash and on-credit sales, IMEI/serial items, split cash + credit.
- General Store expenses (`/mixed-retail/expenses/`).
- The till, expenses, dashboard and Sync pages open from the phone once they were visited online.

Airtel Money, TNM Mpamba, bank and PayChangu need the internet: offline the till refuses them with
a clear message, and the server refuses any record flagged as made offline with those methods.
Nothing is ever shown as "paid" without the provider confirming it.

## How it works

1. `static/js/offline/em-offline.js` intercepts forms marked `data-em-offline="<type>"`. Each record
   gets a client id (the sale's receipt number, `L…`) and is written to IndexedDB
   (`emajinet-offline`, scoped business + user) before the screen says "saved".
2. The sync loop (on load, reconnect, tab focus, every 30 s, "Sync now", Background Sync) posts up
   to 25 records to `/api/offline/sync/`. Backoff on failure: 5 s doubling to 10 min.
3. `offline/services.apply_operation` writes the ledger row (`SyncOperation`, unique
   `(business, client_op_id)`) and runs the handler **in one transaction**. A re-sent record
   returns the stored answer (`duplicate: true`); a race on the unique constraint returns the
   winner's answer. The phone deletes a record only after the server answered it.
4. Handlers (`offline/handlers.py`) call the normal services (`mixed_retail.sell()` etc.), so
   stock, IMEI, credit and money rules are revalidated on the server with row locks.
5. A record the server cannot apply (IMEI already sold, last item sold by another agent, product
   switched off) becomes a **conflict**: kept with its original payload, shown on `/offline/status/`;
   a manager retries (after fixing stock) or dismisses with a reason. Nothing is silently dropped.
6. `after` on an operation makes it wait for its parent (dependency order).

New verticals (Welding, Farm) add a handler to `REGISTRY` and `data-em-offline` to their form —
no second sync engine.

## Security limits (known, accepted for the pilot)

- IndexedDB is **not encrypted**. Anyone with the unlocked phone can read queued records.
- A revoked or removed account can keep recording offline until the session window ends; the
  server refuses its records on sync (they stay on the phone as "needs sign-in").
- Records made under another account or business on the same phone are never sent under the
  current one (`wrong_user` / `wrong_business`), and signing out warns if records are waiting.
- Prices are kept as sold offline (the server does not re-price); discounts follow the same
  permission rules as online once synced.

## Tests

`offline/tests/test_sync.py` (22 tests): exactly-once with lost acks, batch, preserved price,
duplicate IMEI across devices, last item, retry/dismiss, permissions, payments, cross-tenant
payloads, same id in two businesses, flag off / pilot, dependencies, expenses, device reports,
bootstrap scoping, SW/fallback, base template wiring.
