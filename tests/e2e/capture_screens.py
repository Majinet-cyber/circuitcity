"""
Capture mobile screenshots of the main pages (before/after comparison).

    python tests/e2e/capture_screens.py http://127.0.0.1:8766 OUT_DIR before
    python tests/e2e/capture_screens.py http://127.0.0.1:8765 OUT_DIR after

Also reports horizontal overflow per page and width (overflow.json).
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE, OUT, TAG = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
CREDS_FILE = Path(sys.argv[4]) if len(sys.argv) > 4 else Path(".env.demo-credentials")
OUT.mkdir(parents=True, exist_ok=True)
C = dict(l.split("=", 1) for l in CREDS_FILE.read_text().splitlines() if "=" in l)
PUBLIC = {"landing": "/landing/", "login": "/accounts/login/", "signup": "/accounts/signup/manager/"}
PRIVATE = {
    "liquor-dashboard": "/verticals/liquor/dashboard/",
    "liquor-sell": "/liquor/sell/",
    "liquor-stock-in": "/liquor/scan-in/",
    "liquor-sales": "/liquor/sales/",
    "home": "/dashboard/",
}
WIDTHS = [int(w) for w in (sys.argv[5].split(",") if len(sys.argv) > 5 else ["375"])]
report = {}
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    for w in WIDTHS:
        ctx = b.new_context(viewport={"width": w, "height": 812}, device_scale_factor=2, is_mobile=w < 768, has_touch=w < 768)
        pg = ctx.new_page()
        for key, path in PUBLIC.items():
            pg.goto(BASE + path)
            pg.wait_for_load_state("networkidle")
            report[f"{key}@{w}"] = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
            pg.screenshot(path=str(OUT / f"{TAG}-{key}-{w}.png"), full_page=True)
        pg.goto(BASE + "/accounts/login/")
        pg.get_by_label("Email or Username").fill(C["DEMO_EMAIL"])
        pg.fill("input[type=password]", C["DEMO_PASSWORD"])
        pg.get_by_role("button", name="Log In").click()
        pg.wait_for_load_state("networkidle")
        for key, path in PRIVATE.items():
            pg.goto(BASE + path)
            pg.wait_for_load_state("networkidle")
            pg.wait_for_timeout(600)
            report[f"{key}@{w}"] = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
            pg.screenshot(path=str(OUT / f"{TAG}-{key}-{w}.png"), full_page=True)
        ctx.close()
    b.close()
(OUT / f"{TAG}-overflow.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report))
