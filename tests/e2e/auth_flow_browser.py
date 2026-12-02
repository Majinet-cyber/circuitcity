"""
Authentication flow in a real browser (Edge via Playwright), mobile viewport.
Acceptance: no manual refresh is ever needed.

    python tests/e2e/auth_flow_browser.py http://127.0.0.1:8765
"""
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
C = dict(l.split("=", 1) for l in Path(".env.demo-credentials").read_text().splitlines() if "=" in l)
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))


def submit_login(pg, password=None):
    pg.get_by_label("Email or Username").fill(C["DEMO_EMAIL"])
    pg.fill("input[type=password]", password or C["DEMO_PASSWORD"])
    with pg.expect_navigation():
        pg.get_by_role("button", name="Log In").click()
    pg.wait_for_load_state("networkidle")


def is_authenticated_page(pg):
    return "/accounts/login" not in pg.url and pg.locator("text=Demo Bar").count() > 0


def logout(pg):
    """Open the mobile menu and tap Log out, exactly as a user would (no force)."""
    pg.get_by_text("Menu", exact=True).last.click()
    pg.wait_for_timeout(400)
    btn = pg.locator("form[action='/accounts/logout/'] button, form[action='/accounts/logout/'] [type=submit]").first
    with pg.expect_navigation(timeout=8000):
        btn.click(timeout=5000)
    pg.wait_for_load_state("networkidle")
    return True


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctx = b.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
    pg = ctx.new_page()
    statuses = []
    pg.on("response", lambda r: statuses.append((r.status, r.url)) if r.request.resource_type == "document" else None)

    # 1. root as visitor -> public page
    pg.goto(BASE + "/")
    pg.wait_for_load_state("networkidle")
    check("visitor at / sees public page", "/landing" in pg.url or "/accounts/login" in pg.url, pg.url)

    # 2. wrong password
    pg.goto(BASE + "/accounts/login/")
    submit_login(pg, password="definitely-wrong")
    check("wrong password stays on login with message", "/accounts/login" in pg.url, pg.url)

    # 3. first login (immediately after a failed attempt, no refresh)
    submit_login(pg)
    check("first login lands on dashboard", is_authenticated_page(pg) and "dashboard" in pg.url, pg.url)

    # 4. second tab shares the session
    pg2 = ctx.new_page()
    pg2.goto(BASE + "/")
    pg2.wait_for_load_state("networkidle")
    check("second tab authenticated, root opens dashboard", "dashboard" in pg2.url, pg2.url)
    pg2.close()

    # keep a tab open from BEFORE logout/login (stale-tab case)
    stale = ctx.new_page()
    stale.goto(BASE + "/liquor/pos/")
    stale.wait_for_load_state("networkidle")

    # 5. logout on first interaction
    ok = logout(pg)
    check("logout control found and used", ok)
    check("after logout on public page", "/accounts/login" in pg.url or "/landing" in pg.url or pg.url.rstrip("/") == BASE, pg.url)

    # 6. protected URL after logout
    pg.goto(BASE + "/verticals/liquor/dashboard/")
    pg.wait_for_load_state("networkidle")
    check("protected page requires login after logout", "/accounts/login" in pg.url, pg.url)

    # 7. back button must not show authenticated content
    pg.go_back()
    pg.wait_for_load_state("networkidle")
    check("back after logout does not show account", pg.locator("text=Demo Bar").count() == 0, pg.url)

    # 8. log in again straight away (stale CSRF/cached login form is the usual culprit)
    pg.goto(BASE + "/accounts/login/")
    submit_login(pg)
    forbidden = [s for s in statuses if s[0] == 403]
    check("second login works first time (no 403/CSRF)", is_authenticated_page(pg) and not forbidden, f"{pg.url} 403s={forbidden[-2:]}")

    # 8b. the tab opened before logout/login can still POST without a reload
    status = stale.evaluate("""async () => {
        const fd = new FormData(); fd.append('lines', '[]');
        const r = await fetch('/liquor/pos/', {method: 'POST', body: fd, headers: {'Accept': 'application/json'}});
        return r.status; }""")
    check("stale tab POST works after re-login (no 403)", status != 403, f"status={status}")
    stale.close()

    # 9. login page while authenticated -> dashboard (no stale form)
    pg.goto(BASE + "/accounts/login/")
    pg.wait_for_load_state("networkidle")
    check("login page when signed in redirects to dashboard", "dashboard" in pg.url, pg.url)

    # 10. expired session: drop cookies -> next navigation shows login, then login works
    ctx.clear_cookies()
    pg.goto(BASE + "/verticals/liquor/dashboard/")
    pg.wait_for_load_state("networkidle")
    check("expired session sends to login", "/accounts/login" in pg.url, pg.url)
    submit_login(pg)
    check("login after expiry returns to the page", is_authenticated_page(pg), pg.url)
    b.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} auth checks passed")
sys.exit(1 if failed else 0)
