"""
Butchery till in a real browser (Microsoft Edge via Playwright).

Runs against a LOCAL server seeded with scripts/dev_seed_butchery_demo.py:

    python tests/e2e/butchery_workflow_browser.py http://127.0.0.1:8765 artifacts/e2e-butchery

Checks: sign in; sell 750 g of beef (MK 9,000) at the till; sell a mixed cart
paid by split payment incl. credit; client-side guard for a split that does
not add up; no horizontal overflow on key pages at 320-1440 px; no JS errors.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "artifacts/e2e-butchery")
OUT.mkdir(parents=True, exist_ok=True)
CREDS = dict(line.split("=", 1) for line in Path(".env.demo-butchery-credentials").read_text().splitlines() if "=" in line)
WIDTHS = [320, 360, 375, 390, 414, 768, 1440]
results: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))


def overflow(page: Page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")


def fill_row(page: Page, idx: int, product: str, qty: str, unit: str) -> None:
    row = page.locator("#rows tr").nth(idx)
    row.locator("select[name=product_id]").select_option(label=next(
        o for o in row.locator("select[name=product_id] option").all_inner_texts() if o.startswith(product)))
    row.locator("input[name=quantity]").fill(qty)
    row.locator("select[name=qty_unit]").select_option(unit)


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(f"{BASE}/accounts/login/")
        page.get_by_label("Email or Username").fill(CREDS["DEMO_EMAIL"])
        page.fill("input[type=password]", CREDS["DEMO_PASSWORD"])
        page.get_by_role("button", name="Log In").click()
        page.wait_for_load_state("networkidle")
        check("login", "/accounts/login" not in page.url, page.url)

        # 1) 750 g of beef, cash
        page.goto(f"{BASE}/butchery/sell/")
        fill_row(page, 0, "Beef steak", "750", "g")
        total = page.inner_text("#total")
        check("till shows 750 g = MK 9,000", total.replace(" ", ",") == "MK 9,000", total)
        page.screenshot(path=str(OUT / "after-butchery-sell-375.png"), full_page=True)
        page.click("#submit")
        page.wait_for_load_state("networkidle")
        msg = page.inner_text(".em-alert")
        check("750 g sale recorded", "Sale recorded: MWK 9,000" in msg, msg)
        opt = [o for o in page.locator("#rows tr select[name=product_id] option").all_inner_texts() if o.startswith("Beef")]
        check("beef stock 19.25 kg", bool(opt) and "19.25 kg" in opt[0], str(opt))

        # 2) split that does not add up is blocked in the browser
        fill_row(page, 0, "Beef steak", "1", "kg")
        page.click("label:has(#split) span")
        page.fill("#pc", "5000")
        page.click("#submit")
        err = page.inner_text("#sell-error")
        check("split mismatch blocked", "must add up" in err, err)

        # 3) mixed cart, split incl. credit: 1 kg beef 12,000 + 4 boerewors 6,000 = 18,000
        page.click("#add-row")
        fill_row(page, 1, "Boerewors", "4", "pcs")
        page.fill("#pc", "8000")
        page.fill("#pa", "4000")
        page.fill("#pcr", "6000")
        status = page.inner_text("#split-status")
        check("split adds up", "match" in status, status)
        page.click("#submit")
        err = page.inner_text("#sell-error")
        check("credit needs customer name", "customer name" in err, err)
        page.fill("#cn", "Chikondi Phiri")
        page.click("#submit")
        page.wait_for_load_state("networkidle")
        msg = page.inner_text(".em-alert")
        check("split sale recorded", "Sale recorded: MWK 18,000" in msg, msg)

        # 4) responsive audit
        pages = {"sell": f"{BASE}/butchery/sell/", "dashboard": f"{BASE}/butchery/dashboard/",
                 "products": f"{BASE}/butchery/products/", "sales": f"{BASE}/butchery/sales/"}
        for w in WIDTHS:
            page.set_viewport_size({"width": w, "height": 900})
            for key, url in pages.items():
                resp = page.goto(url)
                page.wait_for_load_state("networkidle")
                if w == 375:
                    check(f"{key} loads", bool(resp) and resp.status == 200, str(resp.status if resp else None))
                ov = overflow(page)
                check(f"no horizontal overflow {key}@{w}", ov <= 0, f"overflow={ov}px")
                if w in (320, 1440):
                    page.screenshot(path=str(OUT / f"after-butchery-{key}-{w}.png"), full_page=(w != 1440))

        check("no JavaScript errors", not errors, "; ".join(errors[:5]))
        browser.close()

    (OUT / "report.json").write_text(json.dumps(results, indent=2))
    failed = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
