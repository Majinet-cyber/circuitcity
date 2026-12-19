# Emajinet releases: versions, "Refresh to update", and how to ship one

## Where the version comes from

| Piece | Where |
| --- | --- |
| Version, date, up to 3 notes | `releases.json` (first entry = running release) |
| Build | deployed commit: `RENDER_GIT_COMMIT` → `GIT_SHA` / `GIT_COMMIT` → `git rev-parse`, 7 chars; without git, a hash of the record (never a time) |
| Reader | `core/release.py` (read once per process) |
| Settings | `APP_VERSION`, `BUILD_ID`, `APP_RELEASE_DATE` in `cc/settings.py`; a stale `APP_VERSION` env var is ignored and reported |
| Endpoint | `GET /api/version/` → `version`, `build`, `release_date`, `notes`, `environment`, `timestamp`; `Cache-Control: no-store` |
| Asset URLs | `?v={{ BUILD_ID }}` (same build as the page and endpoint) |
| Client | `static/js/emajinet-updates.js` + `static/css/emajinet-updates.css`, included by `templates/partials/em_updates.html` |
| Version badge | `templates/partials/em_version.html`: sidebar footer, HQ sidebar, account menu, Settings, About |
| About Emajinet | `/accounts/settings/about/` (`core/views_release.py`): version, copyable build, release history, Check for updates |

Rollout flag: `EMAJINET_UPDATES` (default off). Off = the original version-only checker in
`templates/base.html`, unchanged. On = the shared module, version badges and About.
The release record and endpoint work either way.

## Prepare a release (one command)

```
python manage.py release patch --note "Receipts print the shop phone number"
python manage.py release minor --note "..." --note "..."    # new features
python manage.py release major --note "..."                 # breaking changes
```

- `patch` = fixes (default choice), `minor` = new features, `major` = breaking changes.
- Writes the new version, today's date and 1–3 notes (≤120 characters, user-facing) to the top of
  `releases.json`. Refuses invalid records, duplicates and versions not above every released one.
- `--dry-run` prints the entry; `--date YYYY-MM-DD` overrides today.
- `python manage.py release show` lists the history.

## Before deploying

```
python manage.py release check
```

Reports: an invalid record, a stale `APP_VERSION` env var, and runtime code changed since the last
version bump (users would see "An Emajinet update is ready" without a number).

Then: commit `releases.json` with the change → tests (`pytest -m critical`) → push the feature branch →
merge/push to `mobile-layout-v1` **only with the owner's go-ahead** (it auto-deploys).

## Verify the deploy

1. `curl -s https://www.emajinet.africa/api/version/` shows the new `version` and the deployed commit as `build`.
2. Response header `Cache-Control: no-store`.
3. Open a signed-in page from before the deploy: within ~5 minutes (sooner on focus or reconnect) the
   notice "Emajinet vX.Y.Z is ready" appears once the same build is seen twice, 20 s apart.
4. Refresh to update → "Updated to Emajinet vX.Y.Z"; sidebar and About show the new number.

## Roll back

Redeploy the previous commit in Render (or revert and push with the owner's go-ahead). Tabs on the newer
build see one unnumbered "An Emajinet update is ready" (the server's version is lower) and no
alternating prompts; restarting the same build stays quiet.

## How the notice behaves

- Checks: on launch (4 s), on return to the tab, on reconnect, every 5 minutes while visible; 30 s debounce;
  failures back off up to 30 minutes. A new build must be seen twice ≥20 s apart (rolling deploys).
- Same build (restart, failed deploy): quiet. Code changed without a number: "An Emajinet update is ready".
- Work guard (`window.EmajinetWork`): the notice waits while a sale basket has items (7 sell pages register
  a watcher), Add product has prices typed or a save in flight, any non-GET request is in flight (saves,
  payments, uploads), a camera scanner is live, a visible POST-form field differs from what loaded, a file is
  chosen, or a dialog/modal is open. It re-checks on click: "Finish or save your work to update."
- Refresh to update = one GET navigation to the same address (never a reload, so no POST replay). Session,
  business, branch and role are kept (cookies untouched). No cache wipe, storage reset or logout.
- Confirms "Updated to Emajinet vX.Y.Z" only when the loaded build matches the target; otherwise offers
  "Try again" (at most 3 tries in 5 minutes; never automatic).
- Later hides this build for the browser session; "Update available" stays in the account menu.
- Other tabs keep their work: only the tab that was refreshed navigates.
- Public pages (landing, Marketplace, storefronts) don't load the module.

## Service worker

Registration stays disabled (stale layouts in April 2026). The head-script cleanup in `base.html` and the
no-op `/sw.js` still recover legacy installs. Updates never rely on a service worker.

## First rollout (1.1.0 → 2.0.0)

Production reports `1.1.0` (the old settings default) and build `local-dev`. Open tabs run the old checker,
which compares only `version` and shows "New version of Emajinet is available. Refresh". Because 2.0.0 ≠ 1.1.0
those tabs will see that old pill after the deploy; its button reloads immediately with no work guard, so
cashiers should finish the sale first. Once a tab loads the new page, the new guard applies.
Installed web apps behave like browser tabs (no service worker); not tested on a physical device.

## Two-build demonstration (local, 2026-12-12)

Same address (`127.0.0.1:8773`), build A = v2.0.0 `aaaa111`, build B = v2.0.1 `bbbb222` (scratch record, never
shipped), synthetic shop "Local Jersey Shop (test)" in local SQLite. Screens: `docs/releases/screens/`.

| Check | Result |
| --- | --- |
| Version shown | Sidebar, account menu (desktop and phone), sign-in footer, About with copyable build |
| Deploy B, first check | No notice until B was seen twice 20 s apart; then "Emajinet v2.0.1 is ready" |
| What's new | Release date and the two notes |
| Later | Notice hidden; "Update available" stays in the account menu; re-check does not prompt again |
| Sale basket open | No notice (`busy: sale-basket`); basket survived another tab updating |
| Unfinished stock entry | Held back; appeared once the field was cleared; Refresh while typing → "Finish or save your work to update." |
| Payment pending (held POST) | About → Check for updates: "An update is ready. Finish or save your work to update." |
| Refresh to update | One GET; toast "Updated to Emajinet v2.0.1"; sidebar v2.0.1; assets `?v=bbbb222`; no repeat prompt |
| Phone (390 px) | Notice above the bottom bar, What's new, update toast, account menu shows v2.0.1 |
| Failed update | "The update didn't finish loading." with Try again |
| Unchanged redeploy (B restarted) | Quiet |
| Server down / offline | About: "Couldn't check right now…" / "You're offline. Connect to check for updates." |
| Rollback to A | One unnumbered "An Emajinet update is ready", stable on re-check (no alternation) |
| Sale through the release | Exactly 1 sale (receipt FFD8E768D3, MWK 30,000, profit 12,000 on cost 18,000), stock 9 → 8 |
| Old checker vs new endpoint | Reads `version` 2.0.0 ≠ 1.1.0 and shows its old pill |
| Page errors | None |

Not tested: an installed home-screen web app on a real phone (it behaves as a browser tab, since no service worker).
