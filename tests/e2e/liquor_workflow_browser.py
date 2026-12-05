"""
End-to-end liquor workflow in a real browser (Microsoft Edge via Playwright).

Runs against a LOCAL server seeded with scripts/dev_seed_liquor_demo.py:

    python tests/e2e/liquor_workflow_browser.py http://127.0.0.1:8765 artifacts/e2e

Steps (mobile viewport 375x812):
  1. Sign in.
  2. Create beer, cider, spirits, whisky, bottled wine and cask wine through
     the product form (category-driven fields).
  3. Receive stock for each through the stock-in screen.
  4. At the till, check each product offers only its valid selling units,
     then sell a mixed cart (bottles, shots, glasses, six-packs, a cask).
  5. Check stock text and quantities on the product list.
  6. Reverse one sale and confirm the stock returns.
  7. Screenshot key pages at 320/360/375/390/414/768/1440 px and fail on any
     horizontal overflow.

Exit code 0 = all checks passed. Writes screenshots + report.json to OUT.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "artifacts/e2e")
OUT.mkdir(parents=True, exist_ok=True)
CREDS = dict(
    line.split("=", 1) for line in Path(".env.demo-credentials").read_text().splitlines() if "=" in line
)
RUN = time.strftime("%H%M%S")
WIDTHS = [320, 360, 375, 390, 414, 768, 1440]
results: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))


def login(page: Page) -> None:
    page.goto(f"{BASE}/accounts/login/")
    page.get_by_label("Email or Username").fill(CREDS["DEMO_EMAIL"])
    page.fill("input[type=password]", CREDS["DEMO_PASSWORD"])
    page.get_by_role("button", name="Log In").click()
    page.wait_for_load_state("networkidle")
    check("login", "/accounts/login" not in page.url, page.url)


def create_product(page: Page, category: str, name: str, fields: dict, packaging: str | None = None) -> None:
    page.goto(f"{BASE}/liquor/products/new/")
    page.click(f"label:has(input[name=category][value={category}]) span")
    if packaging:
        page.click(f"label:has(input[name=liquor_packaging][value={packaging}]) span")
    page.fill("#f-name", name)
    for sel, val in fields.items():
        page.fill(sel, "")
        page.fill(sel, str(val))
    visible_inputs = page.eval_on_selector_all(
        "#product-form input:not([type=hidden]):not([type=radio])", "els => els.filter(e => e.offsetParent).map(e => e.name)"
    )
    page.click("#product-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    check(f"create {category}{'/' + packaging if packaging else ''}", "/liquor/receive/" in page.url,
          f"fields shown: {visible_inputs}")


def receive(page: Page, name: str, qty: int, cost: int, expect_unit_labels: list[str]) -> None:
    page.goto(f"{BASE}/liquor/receive/")
    page.fill("#f-search", name)
    page.click(f"#picker button:has-text('{name}')")
    labels = page.eval_on_selector_all("#units label span", "els => els.map(e => e.textContent.trim())")
    ok_units = all(any(lbl.lower().startswith(e.lower()) for lbl in labels) for e in expect_unit_labels) and len(labels) == len(expect_unit_labels)
    check(f"stock-in units {name}", ok_units, f"{labels}")
    page.fill("#f-qty", str(qty))
    page.fill("#f-cost", "")
    page.fill("#f-cost", str(cost))
    page.click("#submit")
    page.wait_for_load_state("networkidle")
    body = page.inner_text("body")
    check(f"received {name}", "Received" in body, re.sub(r"\s+", " ", body[body.find("Received"):][:140]))


def pos_units(page: Page, name: str) -> list[str]:
    page.fill("#q", name)
    page.click(f"#picker button:has-text('{name}')")
    return page.eval_on_selector_all("#l-units input", "els => els.map(e => e.value)")


def add_line(page: Page, name: str, unit: str, qty: int) -> None:
    pos_units(page, name)
    page.click(f"#l-units label:has(input[value={unit}]) span")
    page.fill("#qty", str(qty))
    page.click("#add")


def stock_text(page: Page, name: str) -> str:
    page.goto(f"{BASE}/liquor/products/")
    row = page.locator("tr", has_text=name).first
    return re.sub(r"\s+", " ", row.inner_text())


def overflow(page: Page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        ctx = browser.new_context(viewport={"width": 375, "height": 812}, device_scale_factor=2, is_mobile=True,
                                  has_touch=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        login(page)
        n = {k: f"{k.title()} {RUN}" for k in ["beer", "cider", "spirits", "whisky", "wine", "cask"]}
        create_product(page, "beer", n["beer"], {"#f-crate": 20, "#f-packcost": 40000, "#f-pbottle": 3000})
        create_product(page, "cider", n["cider"], {"#f-cost": 1500, "#f-pbottle": 2000, "#f-ppack": 11000})
        create_product(page, "spirits", n["spirits"], {"#f-vol": 750, "#f-serving": 30, "#f-cost": 50000,
                                                       "#f-pserv": 3500, "#f-pbottle": 75000})
        create_product(page, "whisky", n["whisky"], {"#f-vol": 700, "#f-serving": 30, "#f-cost": 46000,
                                                     "#f-pserv": 3000, "#f-pbottle": 65000})
        create_product(page, "wine", n["wine"], {"#f-vol": 750, "#f-serving": 150, "#f-cost": 10000,
                                                 "#f-pserv": 2500, "#f-pbottle": 12000}, packaging="bottle")
        create_product(page, "wine", n["cask"], {"#f-vol": 5000, "#f-serving": 200, "#f-cost": 45000,
                                                 "#f-pserv": 3000, "#f-pbottle": 60000}, packaging="cask")

        receive(page, n["beer"], 10, 40000, ["Crates"])
        receive(page, n["cider"], 10, 9000, ["Six-packs", "Bottles"])
        receive(page, n["spirits"], 10, 50000, ["Bottles"])
        receive(page, n["whisky"], 2, 46000, ["Bottles"])
        receive(page, n["wine"], 4, 10000, ["Bottles"])
        receive(page, n["cask"], 2, 45000, ["Casks"])

        page.goto(f"{BASE}/liquor/pos/")
        expected_units = {
            "beer": ["bottle"], "cider": ["bottle", "six_pack"], "spirits": ["shot", "bottle"],
            "whisky": ["shot", "bottle"], "wine": ["glass", "bottle"], "cask": ["glass", "cask"],
        }
        for key, units in expected_units.items():
            got = pos_units(page, n[key])
            check(f"POS units {key}", got == units, f"{got}")
        page.screenshot(path=str(OUT / "after-pos-375-product.png"), full_page=True)

        add_line(page, n["beer"], "bottle", 3)
        add_line(page, n["spirits"], "shot", 7)
        add_line(page, n["spirits"], "bottle", 1)
        add_line(page, n["cider"], "six_pack", 2)
        add_line(page, n["cider"], "bottle", 3)
        add_line(page, n["wine"], "glass", 2)
        add_line(page, n["cask"], "cask", 1)
        total = page.inner_text("#grand")
        expected_total = 3 * 3000 + 7 * 3500 + 75000 + 2 * 11000 + 3 * 2000 + 2 * 2500 + 60000
        check("cart total", total.replace(",", "") == f"MK {expected_total}", total)
        page.screenshot(path=str(OUT / "after-pos-375-cart.png"), full_page=True)
        console: list[str] = []
        page.on("console", lambda m: console.append(m.text))
        with page.expect_navigation(timeout=15000):
            page.click("#pay")
        try:
            page.wait_for_selector("#pos-ok", timeout=5000)
        except Exception:
            print("POS error:", page.inner_text("#pos-error"), "| button:", page.inner_text("#pay"), "| console:", console[-5:])
            raise
        check("checkout", "Sale recorded" in page.inner_text("body"), page.inner_text("#pos-ok"))

        stock_expect = {
            "beer": "197 bottles (9 crates + 17 loose)",
            "spirits": "8 full bottles + 18 shots remaining in an opened bottle",
            "cider": "45 bottles (7 six-packs + 3 loose)",
            "wine": "3 full bottles + 3 glasses remaining in an opened bottle",
            "cask": "1 full cask",
        }
        for key, text in stock_expect.items():
            row = stock_text(page, n[key])
            check(f"stock {key}", text in row, row)
        page.screenshot(path=str(OUT / "after-products-375.png"), full_page=True)

        # Reverse the beer sale through the manager rollback endpoint.
        page.goto(f"{BASE}/liquor/sales/")
        rollback = page.evaluate(
            """async (name) => {
                const r = await fetch('/verticals/liquor/sales/', {credentials: 'same-origin'});
                const html = await r.text();
                return html.length;
            }""", n["beer"])
        sale_id = page.evaluate(
            """async () => { const r = await fetch('/liquor/pos/'); return 0; }""")
        # Find the newest beer sale id via the stock ledger page links
        page.goto(f"{BASE}/liquor/products/")
        page.locator("tr", has_text=n["beer"]).first.locator("a", has_text="Stock").click()
        page.wait_for_load_state("networkidle")
        ledger = page.inner_text("body")
        m = re.search(r"Sale #(\d+)", ledger)
        if m:
            sid = m.group(1)
            res = page.evaluate(
                """async (sid) => {
                    const token = document.cookie.split('; ').find(c => c.startsWith('cc_csrftoken=') || c.startsWith('csrftoken='));
                    const csrftoken = token ? token.split('=')[1] : (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value;
                    const body = new URLSearchParams({reason: 'E2E reversal check'});
                    const r = await fetch(`/verticals/liquor/sales/${sid}/rollback/`, {method: 'POST', body,
                        headers: {'X-CSRFToken': csrftoken}, credentials: 'same-origin'});
                    return {status: r.status, body: await r.text()};
                }""", sid)
            check("reverse beer sale", res["status"] == 200 and '"ok": true' in res["body"].replace(" ", " "), str(res)[:160])
            row = stock_text(page, n["beer"])
            check("stock after reversal", "200 bottles (10 crates + 0 loose)" in row, row)
        else:
            check("reverse beer sale", False, "no sale id found in ledger")

        # Responsive audit
        pages = {
            "pos": f"{BASE}/liquor/pos/",
            "products": f"{BASE}/liquor/products/",
            "receive": f"{BASE}/liquor/receive/",
            "new-product": f"{BASE}/liquor/products/new/",
            "dashboard": f"{BASE}/verticals/liquor/dashboard/",
        }
        for w in WIDTHS:
            page.set_viewport_size({"width": w, "height": 900})
            for key, url in pages.items():
                page.goto(url)
                page.wait_for_load_state("networkidle")
                ov = overflow(page)
                check(f"no horizontal overflow {key}@{w}", ov <= 0, f"overflow={ov}px")
                if key in ("pos", "products", "dashboard", "new-product") and w in (360, 375, 1440):
                    page.screenshot(path=str(OUT / f"after-{key}-{w}.png"), full_page=(w != 1440))

        check("no JavaScript errors", not errors, "; ".join(errors[:5]))
        browser.close()

    (OUT / "report.json").write_text(json.dumps(results, indent=2))
    failed = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
