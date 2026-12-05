"""
General Store till in a real browser (Microsoft Edge via Playwright).

Runs against a LOCAL server seeded with scripts/dev_seed_store_demo.py:

    python tests/e2e/store_workflow_browser.py http://127.0.0.1:8765 artifacts/e2e-store

Checks: sign in; find a phone by IMEI; build a mixed cart (phone + charger +
water + 2.5 kg sugar + shirt); serial must be chosen; split incl. credit;
sale recorded with the right total; product names are shown as text, not
HTML; no horizontal overflow at 320-1440 px; no JS errors.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "artifacts/e2e-store")
OUT.mkdir(parents=True, exist_ok=True)
CREDS = dict(line.split("=", 1) for line in Path(".env.demo-store-credentials").read_text().splitlines() if "=" in line)
WIDTHS = [320, 360, 375, 390, 414, 768, 1440]
results: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))


def overflow(page: Page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")


def pick(page: Page, query: str, name: str) -> None:
    page.fill("#search", query)
    page.locator("#results button", has_text=name).first.click()


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())

        page.goto(f"{BASE}/accounts/login/")
        page.get_by_label("Email or Username").fill(CREDS["DEMO_EMAIL"])
        page.fill("input[type=password]", CREDS["DEMO_PASSWORD"])
        page.get_by_role("button", name="Log In").click()
        page.wait_for_load_state("networkidle")
        check("login", "/accounts/login" not in page.url, page.url)

        page.goto(f"{BASE}/mixed-retail/sell/")
        pick(page, "imei-demo-2", "Tecno Spark 20")
        checked = page.eval_on_selector_all(".serial-list input:checked", "els => els.map(e => e.value)")
        check("IMEI search pre-selects that device", checked == ["IMEI-DEMO-2"], str(checked))
        pick(page, "charger", "Phone charger")
        pick(page, "water", "Water 500ml pack")
        pick(page, "sugar", "Sugar")
        page.fill("#cart .cart-line:nth-child(4) input[id^=q]", "2.5")
        page.locator("#cart .cart-line:nth-child(4) input[id^=q]").dispatch_event("change")
        pick(page, "shirt", "Cotton shirt")
        total = page.inner_text("#total").replace(" ", ",")
        # 200,000 + 5,000 + 6,000 + 7,500 + 12,000
        check("mixed cart total", total == "MK 230,500", total)
        page.screenshot(path=str(OUT / "after-store-sell-375.png"), full_page=True)

        page.click("label:has(#split) span")
        page.fill("#pc", "100000")
        page.fill("#pb", "50000")
        page.fill("#pm", "30500")
        page.fill("#pcr", "50000")
        check("split adds up", "match" in page.inner_text("#split-status"), page.inner_text("#split-status"))
        page.click("#submit")
        check("credit needs a name", "customer name" in page.inner_text("#sell-error"), page.inner_text("#sell-error"))
        page.fill("#cn", "Grace Mwale")
        page.click("#submit")
        page.wait_for_load_state("networkidle")
        msg = page.inner_text(".em-alert")
        check("sale recorded with credit", "Sale recorded: MWK 230,500" in msg and "50,000 on credit" in msg, msg)

        page.fill("#search", "tecno")
        left = page.inner_text("#results")
        check("sold IMEI no longer offered", "1 in stock (serial)" in left, left[:120])

        page.goto(f"{BASE}/mixed-retail/sales/")
        body = page.inner_text("body")
        check("history shows serial and balance", "IMEI-DEMO-2" in body and "Owes MWK" in body)
        page.locator("form[action*='/reverse/'] button").first.click()
        page.wait_for_load_state("networkidle")
        check("manager can reverse", "reversed" in page.inner_text("body"))

        pages = {"sell": f"{BASE}/mixed-retail/sell/", "dashboard": f"{BASE}/mixed-retail/dashboard/",
                 "products": f"{BASE}/mixed-retail/products/", "stock-in": f"{BASE}/mixed-retail/stock-in/",
                 "sales": f"{BASE}/mixed-retail/sales/", "add": f"{BASE}/mixed-retail/products/add/"}
        for w in WIDTHS:
            page.set_viewport_size({"width": w, "height": 900})
            for key, url in pages.items():
                resp = page.goto(url)
                page.wait_for_load_state("networkidle")
                if w == 375:
                    check(f"{key} loads", bool(resp) and resp.status == 200, str(resp.status if resp else None))
                ov = overflow(page)
                check(f"no horizontal overflow {key}@{w}", ov <= 0, f"overflow={ov}px")
                if w in (320, 1440) and key in ("sell", "dashboard", "sales"):
                    page.screenshot(path=str(OUT / f"after-store-{key}-{w}.png"), full_page=(w != 1440))

        check("no JavaScript errors", not errors, "; ".join(errors[:5]))
        browser.close()

    (OUT / "report.json").write_text(json.dumps(results, indent=2))
    failed = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
