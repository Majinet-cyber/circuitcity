from __future__ import annotations

import os
import re
from importlib import import_module

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import HttpResponse, HttpResponseBase, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import get_template
from django.templatetags.static import static as static_build  # may raise with Manifest storage
from django.urls import NoReverseMatch, include, path, re_path, reverse
from django.views.generic import RedirectView
from django.views.static import serve as static_serve

from billing import views_admin as billing_admin_views  # HQ Subscriptions view
from cc import views as core_views
from cc import views_health


# ======================================================================================
# Helpers
# ======================================================================================
def robots_txt(request):
    """
    robots.txt strategy (2025-12-25):
    - Allow public marketing pages
    - Allow private UI pages (so Google can crawl them and see X-Robots-Tag: noindex)
    - Block only truly sensitive endpoints (admin, api, media uploads)
    - Never block /static/: Google must load CSS, JS and images to render and rank pages

    Why allow private UI pages?
    Google needs to crawl them to see the noindex directive (from SEONoIndexMiddleware).
    If we block in robots.txt, Google can't see noindex and may keep them indexed.
    """
    protocol = "https" if request.is_secure() else "http"
    domain = request.get_host()
    sitemap_url = f"{protocol}://{domain}/sitemap.xml"

    robots_content = f"""User-agent: *

# Allow public pages
Allow: /

# Disallow sensitive endpoints only (do NOT crawl or index)
Disallow: /admin/
Disallow: /api/
Disallow: /media/

# NOTE: We intentionally DO NOT block private UI pages here (inventory, dashboard, etc.)
# They are protected by X-Robots-Tag: noindex headers via SEONoIndexMiddleware.
# Google must be able to crawl them to see the noindex directive, then drop them.

# Sitemap
Sitemap: {sitemap_url}
"""
    return HttpResponse(robots_content, content_type="text/plain")


def _try_import(modpath: str):
    try:
        return import_module(modpath)
    except Exception:
        return None


def _try_from(modpath: str, attr: str):
    mod = _try_import(modpath)
    return getattr(mod, attr, None) if mod else None


def include_or_raise(module_path: str, namespace: str | None = None):
    import_module(module_path)  # surface import errors immediately in DEBUG
    if namespace:
        # Django expects include((module, app_name), namespace=namespace) for explicit namespace
        mod = import_module(module_path)
        app_name = getattr(mod, 'app_name', None)
        if app_name:
            return include((module_path, app_name), namespace=namespace)
        else:
            return include(module_path, namespace=namespace)
    return include(module_path)


def _safe_static(path_fragment: str) -> str:
    try:
        return static_build(path_fragment)
    except Exception:
        return settings.STATIC_URL.rstrip("/") + "/" + path_fragment.lstrip("/")


def _reverse_exists(name: str) -> bool:
    # NOTE: safe to use at REQUEST-TIME; avoid at import-time.
    try:
        reverse(name)
        return True
    except NoReverseMatch:
        return False


def _first_working_reverse(names: tuple[str, ...]) -> str | None:
    for n in names:
        if _reverse_exists(n):
            return n
    return None


def _redirect_first(names: tuple[str, ...], fallback: str = "/") -> HttpResponse:
    name = _first_working_reverse(names)
    return redirect(name) if name else redirect(fallback)


def _safe_redirect_to(name: str, fallback: str = "/accounts/login/"):
    def _view(_request, *args, **kwargs):
        return redirect(name) if _reverse_exists(name) else redirect(fallback)

    return _view


# NEW: pattern introspection (safe at import-time; no reverse())
def _patterns_have_name(patterns, name: str) -> bool:
    try:
        from django.urls.resolvers import URLPattern, URLResolver
    except Exception:
        # Very defensive; if resolvers unavailable, assume missing.
        return False

    for p in patterns:
        try:
            if isinstance(p, URLPattern):
                if p.name == name:
                    return True
            elif isinstance(p, URLResolver):
                if _patterns_have_name(p.url_patterns, name):
                    return True
        except Exception:
            # keep scanning even if any pattern misbehaves
            continue
    return False


# ======================================================================================
# Smart root redirect
# ======================================================================================
is_hq_admin = _try_from("circuitcity.hq.permissions", "is_hq_admin") or (lambda _u: False)
get_active_business = _try_from("circuitcity.tenants.utils", "get_active_business") or (lambda _r: None)

_tenants_views = _try_import("tenants.views") or _try_import("circuitcity.tenants.views")
_activate_mine_view = getattr(_tenants_views, "activate_mine", None)


def root_redirect(request):
    """
    Smart root redirect based on user authentication and role.

    Anonymous users -> Marketing home page
    Authenticated users -> Dashboard (NOT analytics)
    HQ admins -> HQ dashboard
    """
    # Anonymous -> public home page / login
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        # Try our global "home" alias first (marketing page)
        if _reverse_exists("staticpages:home"):
            return redirect("staticpages:home")
        if _reverse_exists("home"):
            return redirect("home")
        return _redirect_first(("staticpages:home",), "/home/")

    # HQ admins -> HQ dashboard
    if is_hq_admin(request.user):
        target = _first_working_reverse(("hq:dashboard", "hq:home", "hq:subscriptions", "hq_subscriptions"))
        if target:
            return redirect(target)

    # No active business -> activation/chooser
    try:
        active = get_active_business(request)
    except Exception:
        active = None
    if not active:
        target = _first_working_reverse(("tenants:activate_mine", "tenants:choose_business", "tenants:join"))
        if target:
            return redirect(target)
        if _activate_mine_view:
            return redirect("/tenants/activate-mine/")
    else:
        # Active business -> dashboard (prioritize dashboard:home over analytics/insights)
        dispatcher = _first_working_reverse(("dashboard:home", "inventory:inventory_dashboard"))
        if dispatcher:
            return redirect(dispatcher)

    # Store dashboards (prioritize dashboard:home)
    candidates = (
        "dashboard:home",
        "inventory:inventory_dashboard",
        "inventory:dashboard",
        "inventory:stock_list",
        "dashboard:agent_dashboard",
        "wallet:agent_wallet",
        "reports:home",
        "admin:index",
    )
    target = _first_working_reverse(candidates)
    if target:
        return redirect(target)

    return redirect("/inventory/")


# ======================================================================================
# Tiny debug probes
# ======================================================================================
def session_set(request):
    request.session["probe"] = "ok"
    return HttpResponse("set")


def session_get(request):
    return HttpResponse(request.session.get("probe", "missing"))


def _get_build_sha():
    """Get current git commit SHA for debugging."""
    import os
    import subprocess
    for key in ("RENDER_GIT_COMMIT", "GIT_SHA", "GIT_COMMIT"):
        value = os.environ.get(key, "").strip()
        if value:
            return value[:7]
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=2,
            cwd=getattr(settings, "BASE_DIR", None),
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _get_template_dirs():
    """Get template dirs for debugging."""
    try:
        return [str(d) for d in settings.TEMPLATES[0].get("DIRS", [])]
    except Exception:
        return []


def __whoami__(request):
    """
    Return authenticated user info and build diagnostics (for Cypress session validation).
    Never raises exceptions; returns 401 if not authenticated.
    
    Always includes build info for debugging template caching issues:
    - build_sha: Current git commit SHA (short)
    - debug: Whether DEBUG is True
    - template_dirs: Effective TEMPLATE_DIRS order
    """
    # Always include build info
    build_info = {
        "build_sha": _get_build_sha(),
        "debug": settings.DEBUG,
        "template_dirs": _get_template_dirs(),
    }
    
    # If user is authenticated, return user info (for Cypress session validation)
    if request.user.is_authenticated:
        data = {
            "ok": True,
            "email": request.user.email or request.user.username,
            "username": request.user.username,
            "user_id": request.user.id,
            "is_authenticated": True,
            **build_info,
        }
        # Optionally include business info if available (never raise exceptions)
        try:
            from tenants.utils import get_active_business

            biz = get_active_business(request)
            if biz:
                data["business_id"] = biz.id
                data["business_name"] = getattr(biz, "name", None)
                data["business_kind"] = getattr(biz, "business_kind", None)
        except Exception:
            # If business lookup fails, just omit business fields (never crash)
            pass
        return JsonResponse(data)

    # Not authenticated - return 401
    return JsonResponse({"ok": False, "error": "not_authenticated", "is_authenticated": False, **build_info}, status=401)


def __render_login__(request):
    try:
        t = get_template("registration/login_v11_fix.html")
        origin = getattr(getattr(t, "origin", None), "name", "(unknown origin)")
        html = t.render({"form": None, "_debug_note": "Rendered by __render_login__ (no auth flow)."})
        banner = f"""
        <div style="margin:10px 0;padding:10px 12px;border-radius:10px;
                    background:#ecfeff;border:1px solid #bae6fd;color:#0c4a6e;
                    font-family:system-ui,Segoe UI,Inter,Roboto,Arial,sans-serif;">
          <strong>Rendered at /__render_login__</strong><br>
          Template origin: <code>{origin}</code>
        </div>
        """
        if "<body" in html:
            body_start = html.lower().find("<body")
            if body_start != -1:
                gt = html.find(">", body_start)
                if gt != -1:
                    html = html[: gt + 1] + banner + html[gt + 1 :]
        else:
            html = banner + html
        return HttpResponse(html)
    except Exception as e:
        return HttpResponse(
            f"<pre>registration/login_v11_fix.html could not be loaded:\n{e.__class__.__name__}: {e}</pre>",
            status=500,
            content_type="text/html",
        )


def __render_reports__(request):
    candidates = ["reports/home.html", "ccreports/home.html", "reports/index.html"]
    last_err = None
    for cand in candidates:
        try:
            t = get_template(cand)
            origin = getattr(getattr(t, "origin", None), "name", "(unknown origin)")
            html = t.render({"_debug_note": f"Rendered by __render_reports__ using {cand}"})
            banner = f"""
            <div style="margin:10px 0;padding:10px 12px;border-radius:10px;
                        background:#ecfeff;border:1px solid #bae6fd;color:#0c4a6e;
                        font-family:system-ui,Segoe UI,Inter,Roboto,Arial,sans-serif;">
              <strong>Rendered at /__render_reports__</strong><br>
              Template: <code>{cand}</code><br>
              Origin: <code>{origin}</code>
            </div>
            """
            if "<body" in html:
                body_start = html.lower().find("<body")
                if body_start != -1:
                    gt = html.find(">", body_start)
                    if gt != -1:
                        html = html[: gt + 1] + banner + html[gt + 1 :]
            else:
                html = banner + html
            return HttpResponse(html)
        except Exception as e:
            last_err = e
            continue
    return HttpResponse(
        f"<pre>No reports template could be rendered.\nLast error: {last_err.__class__.__name__}: {last_err}</pre>",
        status=500,
        content_type="text/html",
    )


def __grep_soon__(request):
    if not settings.DEBUG:
        return HttpResponse("Not available when DEBUG=False.", status=404)

    patterns = [r"\bSoon\b", r"Reports\s*\(soon\)"]
    rx = re.compile("|".join(patterns), re.IGNORECASE)
    root = str(settings.BASE_DIR)
    hits = []

    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            if not (fn.endswith(".html") or fn.endswith(".py")):
                continue
            fpath = os.path.join(dirpath, fn)
            try:
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    for i, line in enumerate(f, start=1):
                        if rx.search(line):
                            hits.append(
                                {
                                    "file": os.path.relpath(fpath, root),
                                    "line_no": i,
                                    "line": line.strip(),
                                }
                            )
            except Exception:
                continue

    return JsonResponse(
        {"root": root, "patterns": patterns, "hits": hits},
        json_dumps_params={"indent": 2},
    )


# ======================================================================================
# URL patterns
# ======================================================================================
urlpatterns: list = []

# Two-Factor (optional)
if getattr(settings, "ENABLE_2FA", False):
    urlpatterns += [path("", include_or_raise("two_factor.urls", "two_factor"))]

# Admin
admin_path = getattr(settings, "ADMIN_URL", "admin/")
if not admin_path.endswith("/"):
    admin_path += "/"
urlpatterns += [path(admin_path, admin.site.urls)]
if admin_path != "admin/":
    urlpatterns += [path("admin/", admin.site.urls)]

# Basics / health / robots / favicon / temporary
from core import views_debug, views_well_known

# Import sitemap view
_sitemap_view = _try_from("staticpages.views", "sitemap_xml")

urlpatterns += [
    path("health/", views_health.health, name="health"),
    path("healthz", core_views.healthz, name="healthz_noslash"),
    path("healthz/", core_views.healthz, name="healthz"),
    path("robots.txt", robots_txt, name="robots_txt"),
    path(
        "sitemap.xml",
        _sitemap_view if _sitemap_view else lambda r: HttpResponse("Sitemap unavailable", status=404),
        name="sitemap_xml",
    ),
    path("favicon.ico", RedirectView.as_view(url=f"{settings.STATIC_URL}favicon.ico", permanent=False)),
    path("temporary/", core_views.temporary_ok, name="temporary_ok"),
    path("api/version/", views_debug.app_version_view, name="api_version"),
    # PWA: Service worker served from root for proper scope control
    path("sw.js", core_views.sw_js, name="sw_js"),
    # Chrome DevTools well-known endpoint (must be before other patterns to avoid 404s)
    path(
        ".well-known/appspecific/com.chrome.devtools.json",
        views_well_known.chrome_devtools_appspecific,
        name="chrome_devtools_appspecific",
    ),
]

# Legacy static -> brand icons
urlpatterns += [
    path("static/icons/icon-192.png", RedirectView.as_view(url=_safe_static("brand/mjn-192.png"), permanent=False)),
    path("static/img/logo-32.png", RedirectView.as_view(url=_safe_static("brand/mjn-32.png"), permanent=False)),
]

# ---------------------------------------------------------------------
# Landing + Global 'home' route
# ---------------------------------------------------------------------

# Mount marketing/static pages under /landing/
urlpatterns += [
    path("landing/", include_or_raise("staticpages.urls", "staticpages")),
]

# Short public URL for the pricing page (shared in adverts and messages).
try:
    from staticpages import views as _staticpages_views

    urlpatterns += [path("pricing/", _staticpages_views.pricing, name="pricing")]
except Exception:  # pragma: no cover - staticpages always ships with the app
    pass

# Integrations — webhook endpoints (CSRF-exempt, token-authenticated)
urlpatterns += [
    path("api/webhooks/", include("integrations.urls", namespace="integrations")),
]

# Root + global alias
urlpatterns += [
    path("", root_redirect, name="root"),
    # 🔑 Global 'home' name that templates use → cc.views.home
    path("home/", core_views.home, name="home"),
]

# ---------------- Accounts (namespaced) ----------------
_accounts_mod = _try_import("circuitcity.accounts.urls") or _try_import("accounts.urls")
if _accounts_mod and hasattr(_accounts_mod, "urlpatterns"):
    urlpatterns += [path("accounts/", include((_accounts_mod.urlpatterns, "accounts"), namespace="accounts"))]
else:
    urlpatterns += [path("accounts/", include_or_raise("circuitcity.accounts.urls", "accounts"))]

# Project-level convenient aliases
urlpatterns += [
    path("login/", _safe_redirect_to("accounts:login"), name="login"),
    path("logout/", _safe_redirect_to("accounts:logout"), name="logout"),
    path("accounts/logout/", _safe_redirect_to("accounts:logout"), name="accounts_logout"),
    path("password/forgot/", _safe_redirect_to("accounts:forgot_password_request"), name="password_forgot"),
    path("password/reset/", _safe_redirect_to("accounts:forgot_password_reset"), name="password_reset_flow"),
    path("password_reset/", _safe_redirect_to("accounts:forgot_password_reset"), name="password_reset"),
    # Settings root alias (used by sidebar/nav templates)
    path(
        "settings/",
        RedirectView.as_view(pattern_name="accounts:settings_unified", permanent=False),
        name="settings_root",
    ),
]

# Session probes
urlpatterns += [
    path("session-probe/set", session_set, name="session_probe_set"),
    path("session-probe/get", session_get, name="session_probe_get"),
]

# Time pages (updated to match inventory URL names)
urlpatterns += [
    path("time/check-in/", RedirectView.as_view(pattern_name="inventory:time_checkin", permanent=False)),
    path("time/logs/", RedirectView.as_view(pattern_name="inventory:time_logs", permanent=False)),
]

# CSV/Import hooks (if present)
export_inventory_csv = _try_from("circuitcity.inventory.views_export", "export_inventory_csv") or _try_from(
    "inventory.views_export", "export_inventory_csv"
)
export_audits_csv = _try_from("circuitcity.inventory.views_export", "export_audits_csv") or _try_from(
    "inventory.views_export", "export_audits_csv"
)
import_opening_stock = _try_from("circuitcity.inventory.views_import", "import_opening_stock") or _try_from(
    "inventory.views_import", "import_opening_stock"
)
if export_inventory_csv:
    urlpatterns.append(path("exports/inventory.csv", export_inventory_csv, name="export_inventory_csv"))
if export_audits_csv:
    urlpatterns.append(path("exports/audits.csv", export_audits_csv, name="export_audits_csv"))
if import_opening_stock:
    urlpatterns.append(path("imports/opening-stock/", import_opening_stock, name="import_opening_stock"))


# ======================================================================================
# Response normalizer + auto-select helpers
# ======================================================================================
def _redirect_to_join():
    target = _first_working_reverse(
        ("tenants:activate_mine", "tenants:choose_business", "tenants:join_business", "tenants:join")
    )
    if target:
        return redirect(target)
    return redirect("/tenants/activate-mine/")


def _looks_like_biz_loc_tuple(val):
    if not isinstance(val, tuple) or len(val) == 0:
        return False
    first = val[0]
    return not isinstance(first, (str, bytes)) and hasattr(first, "id")


def _set_active_on_request_and_session(request, biz, loc=None):
    try:
        request.active_business = biz
        request.active_business_id = getattr(biz, "id", None)
        request.session["active_business_id"] = getattr(biz, "id", None)
        request.session["biz_id"] = getattr(biz, "id", None)
        if loc:
            request.active_location = loc
            request.active_location_id = getattr(loc, "id", None)
    except Exception:
        pass


def _auto_select_single_membership(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return None
    try:
        TenantsModels = _try_import("tenants.models") or _try_import("circuitcity.tenants.models")
        if not TenantsModels:
            return None

        BM = getattr(TenantsModels, "BusinessMembership", None) or getattr(TenantsModels, "Membership", None)
        Business = getattr(TenantsModels, "Business", None)
        if not BM or not Business:
            return None

        qs = BM.objects.filter(user=request.user)
        for f in ("is_active", "active", "accepted"):
            if f in [fld.name for fld in BM._meta.fields]:
                try:
                    qs = qs.filter(**{f: True})
                except Exception:
                    pass

        count = qs.count()
        if count != 1:
            return None

        m = qs.first()
        biz = getattr(m, "business", None)
        if biz:
            _set_active_on_request_and_session(request, biz)
            return biz
        return None
    except Exception:
        return None


def _normalize_response(request, resp):
    if isinstance(resp, HttpResponseBase):
        return resp

    if isinstance(resp, tuple):
        if len(resp) >= 1 and (resp[0] is None or resp[0] == ""):
            return _redirect_to_join()

        template = resp[0]
        if isinstance(template, (str, bytes)):
            context = resp[1] if len(resp) > 1 and isinstance(resp[1], dict) else {}
            http = render(request, template, context)
            if len(resp) > 2 and isinstance(resp[2], int):
                http.status_code = resp[2]
            return http
        return HttpResponse(str(resp))

    return HttpResponse(str(resp))


def _call_inventory_view_with_legacy_guard(request, view_name, *args, **kwargs):
    from inventory import views as inv

    tenants_get_active = _try_from("circuitcity.tenants.utils", "get_active_business") or _try_from(
        "tenants.utils", "get_active_business"
    )

    biz = getattr(request, "active_business", None)
    if not biz and tenants_get_active:
        try:
            biz = tenants_get_active(request)
            if biz:
                _set_active_on_request_and_session(request, biz)
        except Exception:
            biz = None

    if not biz:
        auto = _auto_select_single_membership(request)
        if auto:
            biz = auto

    if hasattr(inv, "_require_active_business"):
        try:
            b, l = inv._require_active_business(request)
            if b and not getattr(request, "active_business", None):
                _set_active_on_request_and_session(request, b, l)
            elif l:
                _set_active_on_request_and_session(request, getattr(request, "active_business", None), l)
        except Exception:
            pass

    view = getattr(inv, view_name)
    resp = view(request, *args, **kwargs)

    if _looks_like_biz_loc_tuple(resp):
        b = resp[0]
        l = resp[1] if len(resp) > 1 else None
        _set_active_on_request_and_session(request, b, l)
        try:
            resp = view(request, *args, **kwargs)
        except Exception:
            return _redirect_to_join()

    if isinstance(resp, tuple) and len(resp) >= 1 and (resp[0] is None or resp[0] == ""):
        return _redirect_to_join()

    return _normalize_response(request, resp)


# ======================================================================================
# Hard-bind stock list & dashboard entries
# ======================================================================================
def _stock_list_entry(request, *args, **kwargs):
    try:
        return _call_inventory_view_with_legacy_guard(request, "stock_list", *args, **kwargs)
    except Exception:
        from inventory.views import stock_list

        return _normalize_response(request, stock_list(request, *args, **kwargs))


def _inventory_dashboard_entry(request, *args, **kwargs):
    try:
        from inventory.views_dispatch import vertical_dispatcher

        return vertical_dispatcher(request)
    except Exception:
        from inventory.views import inventory_dashboard

        return _normalize_response(request, inventory_dashboard(request, *args, **kwargs))


urlpatterns += [
    path("inventory/list/", _stock_list_entry, name="inventory_stock_list"),
    re_path(r"^inventory/list/$", _stock_list_entry, name="inventory_stock_list_re"),
    path("inventory/dashboard/", _inventory_dashboard_entry, name="inventory_dashboard"),
]

# Include app urlconfs
urlpatterns += [
    path("inventory/", include_or_raise("inventory.urls", "inventory")),
    # NEW: Real verticals under /verticals/ (gym, clothing, liquor, pharmacy)
    path("verticals/", include_or_raise("verticals.urls", "verticals")),
    # LEGACY: Keep old /inventory/verticals/ URLs with redirects for backward compatibility
    path("inventory/verticals/", include_or_raise("inventory.urls_verticals", "inventory_verticals")),
    # Vertical-specific operation URLs (members, sales, shifts, etc.)
    path("gym/", include_or_raise("inventory.urls_gym", "gym")),
    path("clothing/", include("inventory.urls_clothing")),
    path("liquor/", include_or_raise("inventory.urls_liquor", "liquor")),
    path("pharmacy/", include_or_raise("inventory.urls_pharmacy", "pharmacy")),
    path("groceries/", include_or_raise("inventory.urls_groceries", "groceries")),
    path("cement/", include_or_raise("inventory.urls_cement", "cement")),
    # Mobile Money vertical
    path("mobile-money/", include_or_raise("inventory.urls_mobilemoney", "mobilemoney")),
    # Mixed Retail vertical
    path("mixed-retail/", include_or_raise("inventory.urls_mixed_retail", "mixed_retail")),
    # Consultancy & Services vertical
    path("consultancy/", include_or_raise("inventory.urls_consultancy", "consultancy")),
    # Butchery vertical
    path("butchery/", include_or_raise("inventory.urls_butchery", "butchery")),
    # IoT monitoring
    path("iot/", include_or_raise("inventory.urls_iot", "iot")),
    # Car Dealer vertical
    path("car-dealer/", include_or_raise("inventory.urls_car_dealer", "car_dealer")),
    # Public marketplace
    path("marketplace/", include(("inventory.urls_marketplace_public", "marketplace"), namespace="marketplace")),
    # App router for cross-vertical features (analytics, etc.)
    path("app/", include(("core.urls_app_router", "app_router"), namespace="app_router")),
    # Sales app (rollback, commissions, etc.)
    path("sales/", include_or_raise("sales.urls", "sales")),
    path("tenants/", include_or_raise("tenants.urls", "tenants")),
    # Emajinet 2.0: business activities and optional tools (flag-gated)
    path("settings/make-it-yours/", include(("capabilities.urls", "capabilities"), namespace="capabilities")),
    path("assets/", include(("assetlib.urls", "assetlib"), namespace="assetlib")),
    path("catalog/", include(("catalog.urls", "catalog"), namespace="catalog")),
    path("", include(("offline.urls", "offline"), namespace="offline")),
    path("dashboard/", include_or_raise("dashboard.urls", "dashboard")),
    path("timelogs/", include(("timelogs.urls", "timelogs"), namespace="timelogs")),
    # Layby app include
    path("layby/", include_or_raise("layby.urls", "layby")),
    # Support & Audit
    path("support/", include_or_raise("support.urls", "support")),
    path("audit/", include_or_raise("audit.urls", "audit")),
    path("notifications/", include_or_raise("notifications.urls", "notifications")),
    # Backups & Data Export
    path("backups/", include_or_raise("backups.urls", "backups")),
    # Data Corrections (vertical-aware)
    path("corrections/", include_or_raise("corrections.urls", "corrections")),
    # Debug views (staff-only)
    path("debug/", include_or_raise("core.urls_debug", "debug")),
]

# Global aliases for barcode APIs (stable names for reverse lookup)
# This allows reverse('api_barcode_lookup') and reverse('api_barcode_quick_create') to work without the inventory namespace
# Matches the exact pattern used in inventory/urls.py for consistency
try:
    from inventory import api_barcode_lookup as _barcode_api
    from tenants.utils import require_business

    _need_biz = require_business
    urlpatterns += [
        path(
            "inventory/api/barcode/lookup/",
            _need_biz(
                getattr(
                    _barcode_api,
                    "barcode_lookup_api",
                    lambda r: JsonResponse({"error": "barcode_lookup_api not found"}, status=501),
                )
            ),
            name="api_barcode_lookup",
        ),
        path(
            "inventory/api/barcode/quick-create/",
            _need_biz(
                getattr(
                    _barcode_api,
                    "barcode_quick_create_api",
                    lambda r: JsonResponse({"error": "barcode_quick_create_api not found"}, status=501),
                )
            ),
            name="api_barcode_quick_create",
        ),
    ]
except Exception:
    pass  # Silently fail if module not available

# >>> Simulator (namespaced; defensive import)
_sim_urls_mod = _try_import("simulator.urls") or _try_import("circuitcity.simulator.urls")
if _sim_urls_mod and hasattr(_sim_urls_mod, "urlpatterns"):
    urlpatterns += [path("simulator/", include((_sim_urls_mod.urlpatterns, "simulator"), namespace="simulator"))]

# --- Local fallback for activate-mine if tenants urls don’t expose it yet ---
if _activate_mine_view:
    urlpatterns += [
        path("tenants/activate-mine/", _activate_mine_view, name="tenants_activate_mine_fallback"),
        path("tenants/activate/", RedirectView.as_view(url="/tenants/activate-mine/", permanent=False)),
    ]

# -------- Wallet include (try both import paths) --------
_wallet_urls_mod = _try_import("wallet.urls") or _try_import("circuitcity.wallet.urls")
if _wallet_urls_mod and hasattr(_wallet_urls_mod, "urlpatterns"):
    urlpatterns += [path("wallet/", include((_wallet_urls_mod.urlpatterns, "wallet"), namespace="wallet"))]


def _wallet_admin_shim(request, *args, **kwargs):
    tried = []
    last_exc_repr = None
    exports = {}

    def _attempt(modpath: str, attr: str):
        nonlocal last_exc_repr
        tried.append(f"{modpath}.{attr}")
        try:
            mod = import_module(modpath)
            exports[modpath] = [n for n in dir(mod) if n.lower().startswith(("admin", "agent", "admin_"))]
            obj = getattr(mod, attr, None)
            if obj is None:
                return None
            view_callable = getattr(obj, "as_view", None)
            return view_callable() if callable(view_callable) else obj
        except Exception as e:
            last_exc_repr = f"{e.__class__.__name__}: {e}"
            return None

    for mp, at in [
        ("wallet.views", "admin_home"),
        ("wallet.views", "AdminWalletHome"),
        ("circuitcity.wallet.views", "admin_home"),
        ("circuitcity.wallet.views", "AdminWalletHome"),
    ]:
        vc = _attempt(mp, at)
        if callable(vc):
            return vc(request, *args, **kwargs)

    details = [
        "Wallet admin is unavailable.",
        f"Tried: {', '.join(tried)}",
        f"Last import error: {last_exc_repr or '(none — modules imported but attributes missing)'}",
        f"Exports wallet.views: {', '.join(exports.get('wallet.views', [])) or '(module not importable)'}",
        f"Exports circuitcity.wallet.views: {', '.join(exports.get('circuitcity.wallet.views', [])) or '(module not importable)'}",
        "",
        "Hints:",
        "• Ensure wallet/ is on PYTHONPATH and has __init__.py",
        "• Confirm wallet/views.py defines either `AdminWalletHome` (class) or `admin_home = AdminWalletHome.as_view()`",
        "• If wallet.urls imports models that crash, fix that import so wallet.urls can be included.",
    ]
    return HttpResponse("<br>".join(details), status=404)


urlpatterns += [
    path("wallet/admin/", _wallet_admin_shim, name="wallet_admin_shim"),
    path("wallet/admin", RedirectView.as_view(url="/wallet/admin/", permanent=False)),
]

# If wallet.urls NOT included above, add a minimal namespaced fallback so `{% url 'wallet:admin_home' %}` doesn’t 500
if not _wallet_urls_mod:
    wallet_fallback_patterns = [
        path("admin/", _wallet_admin_shim, name="admin_home"),
    ]
    urlpatterns += [path("wallet/", include((wallet_fallback_patterns, "wallet"), namespace="wallet"))]


def _wallet_home_shim(_request):
    target = _first_working_reverse(
        (
            "wallet:admin_home",
            "wallet:agent_wallet",
            "hq:wallet",
            "dashboard:agent_dashboard",
            "inventory:inventory_dashboard",
            "admin:index",
        )
    )
    return redirect(target or "/")


urlpatterns += [path("wallet/home-alias/", _wallet_home_shim, name="wallet")]

# =========================
# BILLING — ALWAYS NAMESPACED
# =========================
_billing_urls_mod = _try_import("billing.urls") or _try_import("circuitcity.billing.urls")
if _billing_urls_mod and hasattr(_billing_urls_mod, "urlpatterns"):
    urlpatterns += [
        path("billing/", include((_billing_urls_mod.urlpatterns, "billing"), namespace="billing")),
    ]
else:
    urlpatterns += [
        path(
            "billing/",
            include(
                (
                    [
                        path("hq/wallet/", _wallet_home_shim, name="wallet"),
                        path("hq/subscriptions/", billing_admin_views.hq_subscriptions, name="subscriptions"),
                        path("invoices/", lambda r: redirect("/hq/subscriptions/"), name="invoices"),
                    ],
                    "billing",
                ),
                namespace="billing",
            ),
        )
    ]


def _hq_invoices_shim(_request):
    target = _first_working_reverse(("hq:invoices", "hq:subscriptions", "hq_subscriptions"))
    return redirect(target or "/hq/subscriptions/")


def _hq_agents_shim(_request):
    target = _first_working_reverse(("hq:agents", "hq:subscriptions", "hq_subscriptions"))
    return redirect(target or "/hq/subscriptions/")


def _hq_home_fallback(_request):
    target = _first_working_reverse(("hq:home", "hq:subscriptions", "hq_subscriptions"))
    return redirect(target or "/hq/subscriptions/")


# Include HQ URLs with proper namespace (must be before any /hq/ patterns that could shadow it)
# NOTE: hq.urls is the ONLY source of /hq/... routes. No shim fallbacks.
# Since hq/urls.py has app_name = "hq", using include("hq.urls") automatically namespaces it
urlpatterns += [
    path("hq/", include(("hq.urls", "hq"), namespace="hq")),
]

# Non-namespaced URL aliases for backward compatibility with templates using {% url 'business_detail' %}
# These point to the same views as the namespaced versions
try:
    from hq import views_business_directory as hq_biz_views

    urlpatterns += [
        path("hq/businesses/", hq_biz_views.business_directory, name="business_directory"),
        path("hq/businesses/<int:pk>/", hq_biz_views.business_detail, name="business_detail"),
    ]
except ImportError:
    pass

# Global Search + Saved Views
core_search = _try_import("circuitcity.core.views_search") or _try_import("core.views_search")
core_savedview = _try_import("circuitcity.core.views_savedview") or _try_import("core.views_savedview")


def _empty_search(_req):
    return JsonResponse({"skus": [], "agents": [], "invoices": [], "transactions": []})


if core_search and hasattr(core_search, "api_global_search"):
    urlpatterns += [path("api/global-search/", core_search.api_global_search, name="api_global_search")]
else:
    urlpatterns += [path("api/global-search/", _empty_search, name="api_global_search")]

if core_savedview and hasattr(core_savedview, "api_saved_views"):
    urlpatterns += [path("api/saved-views/<str:scope>/", core_savedview.api_saved_views, name="api_saved_views")]

# DEBUG-only probes
if settings.DEBUG:
    urlpatterns += [
        path("__whoami__", __whoami__, name="__whoami__"),
        path("__render_login__", __render_login__, name="__render_login__"),
        path("__render_reports__", __render_reports__, name="__render_reports__"),
        path("__grep_soon__", __grep_soon__, name="__grep_soon__"),
    ]

# Back-compat URL names expected by older templates
urlpatterns += [
    path("stock/in/", RedirectView.as_view(pattern_name="inventory:scan_in", permanent=False), name="stock_in"),
    path("stock/out/", RedirectView.as_view(pattern_name="inventory:scan_sold", permanent=False), name="stock_out"),
    path("stock/list/", RedirectView.as_view(pattern_name="inventory:stock_list", permanent=False), name="stock_list"),
]

# ======================================================================================
# BACKWARDS-COMPATIBLE GLOBAL ALIASES (SSOT imported from cc.urls_compat)
# These allow reverse('home'), reverse('stock'), reverse('wallet'), reverse('sim'), 
# reverse('businesses'), reverse('sell'), reverse('scan'), reverse('pharmacy_stock_in'),
# reverse('member_qr_image'), reverse('export_monthly_costs') to work without namespace prefixes.
# ======================================================================================
from cc.urls_compat import get_compat_urlpatterns
from cc.urls_compat_extra import get_extra_compat_urlpatterns
urlpatterns += get_compat_urlpatterns()
urlpatterns += get_extra_compat_urlpatterns()


def _stock_trends_shim(_request):
    target = _first_working_reverse(
        (
            "inventory:stock_trends",
            "inventory:restock_heatmap",
            "inventory:inventory_dashboard",
            "inventory:stock_list",
            "dashboard:home",
        )
    )
    return redirect(target or "/inventory/")


urlpatterns += [path("stock/trends/", _stock_trends_shim, name="stock_trends")]

# Convenience short paths
urlpatterns += [
    path("sell/", RedirectView.as_view(pattern_name="inventory:scan_sold", permanent=False), name="sell_short"),
    path(
        "sell/quick/",
        RedirectView.as_view(pattern_name="inventory:sell_quick", permanent=False),
        name="sell_quick_short",
    ),
    path("scan/", RedirectView.as_view(pattern_name="inventory:scan_sold", permanent=False), name="scan_short"),
    path("stock/", RedirectView.as_view(pattern_name="inventory:stock_list", permanent=False), name="stock_short"),
]

# Legacy API path aliases for restock heatmap
urlpatterns += [
    path("inventory/restock-heatmap/", RedirectView.as_view(url="/inventory/api/restock-heatmap/", permanent=False)),
    path(
        "inventory/api/restock_heatmap/", RedirectView.as_view(url="/inventory/api/restock-heatmap/", permanent=False)
    ),
]

# Legacy API path alias for stock status (underscore -> hyphen)
urlpatterns += [
    path("inventory/api/stock_status/", RedirectView.as_view(url="/inventory/api/stock-status/", permanent=False)),
]

# ===== New: Product API aliases & fallbacks (to avoid NoReverseMatch) =====
urlpatterns += [
    path(
        "inventory/api/product/update_price/",
        RedirectView.as_view(url="/inventory/api/product/update-price/", permanent=False),
    ),
]

try:
    inv_urls_mod = _try_import("inventory.urls") or _try_import("circuitcity.inventory.urls")
    has_heatmap = has_stock_status = False
    has_prod_create = has_prod_update = False
    if inv_urls_mod and hasattr(inv_urls_mod, "urlpatterns"):
        has_heatmap = _patterns_have_name(inv_urls_mod.urlpatterns, "restock_heatmap_api")
        has_stock_status = _patterns_have_name(inv_urls_mod.urlpatterns, "api_stock_status")
        has_prod_create = _patterns_have_name(inv_urls_mod.urlpatterns, "api_product_create")
        has_prod_update = _patterns_have_name(inv_urls_mod.urlpatterns, "api_product_update_price")

    if not has_heatmap:
        urlpatterns += [
            path("inventory/api/restock-heatmap/", core_views.feature_unavailable, name="restock_heatmap_api")
        ]
    if not has_stock_status:
        urlpatterns += [path("inventory/api/stock-status/", core_views.feature_unavailable, name="api_stock_status")]

    if not has_prod_create:
        _prod_create_view = _try_from("inventory.api_views", "api_product_create") or _try_from(
            "circuitcity.inventory.api_views", "api_product_create"
        )
        urlpatterns += [
            path(
                "inventory/api/product/create/",
                _prod_create_view or core_views.feature_unavailable,
                name="api_product_create",
            )
        ]
    if not has_prod_update:
        _prod_update_view = _try_from("inventory.api_views", "api_product_update_price") or _try_from(
            "circuitcity.inventory.api_views", "api_product_update_price"
        )
        urlpatterns += [
            path(
                "inventory/api/product/update-price/",
                _prod_update_view or core_views.feature_unavailable,
                name="api_product_update_price",
            )
        ]
except Exception:
    urlpatterns += [path("inventory/api/restock-heatmap/", core_views.feature_unavailable, name="restock_heatmap_api")]
    urlpatterns += [path("inventory/api/stock-status/", core_views.feature_unavailable, name="api_stock_status")]
    _prod_create_view = _try_from("inventory.api_views", "api_product_create") or _try_from(
        "circuitcity.inventory.api_views", "api_product_create"
    )
    _prod_update_view = _try_from("inventory.api_views", "api_product_update_price") or _try_from(
        "circuitcity.inventory.api_views", "api_product_update_price"
    )
    urlpatterns += [
        path(
            "inventory/api/product/create/",
            _prod_create_view or core_views.feature_unavailable,
            name="api_product_create",
        ),
        path(
            "inventory/api/product/update-price/",
            _prod_update_view or core_views.feature_unavailable,
            name="api_product_update_price",
        ),
    ]

# ✅ Final safety net: ensure a global `home` exists in this URLConf
if not _patterns_have_name(urlpatterns, "home"):
    urlpatterns += [path("home/", core_views.home, name="home")]

# Static / media
if getattr(settings, "SERVE_MEDIA_FILES", settings.DEBUG) and settings.MEDIA_URL.startswith("/"):
    media_prefix = settings.MEDIA_URL.lstrip("/")
    urlpatterns += [
        re_path(
            rf"^{re.escape(media_prefix)}(?P<path>.*)$",
            static_serve,
            {"document_root": settings.MEDIA_ROOT},
            name="media",
        )
    ]
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

# ======================================================================================
# Optional: Reports app (gracefully skip if unavailable)
# ======================================================================================
try:
    import_module("reports.urls")
except ModuleNotFoundError:
    pass
else:
    urlpatterns.append(path("reports/", include("reports.urls")))

    # Safety net: redirect double-slash /reports// to /reports/
    urlpatterns.append(
        re_path(
            r"^reports//+$", RedirectView.as_view(url="/reports/", permanent=False), name="reports_double_slash_fix"
        )
    )

# ======================================================================================
# Non-namespaced URL aliases (must be after all other patterns)
# ======================================================================================
# NOTE: Removed non-namespaced aliases that were shadowing hq.urls routes.
# Templates should use {% url 'hq:business_directory' %} and {% url 'hq:business_detail' pk=... %}
# If non-namespaced URLs are needed, they should redirect to namespaced versions,
# not call views directly (which bypasses namespace and breaks current_app).


# ======================================================================================
# Stub / legacy redirects (must be near-last so they don't shadow real routes)
# ======================================================================================
# /edit/ has no top-level meaning; redirect browsers & crawlers to home rather than
# let them hit a noisy Django debug 404 that spams VariableDoesNotExist in logs.
urlpatterns += [
    path("edit/", RedirectView.as_view(url="/", permanent=False), name="edit_redirect"),
]

# ======================================================================================
# Error handlers
# ======================================================================================
handler403 = "cc.middleware_security.custom_403_handler"
handler404 = "cc.views.page_not_found"
handler500 = "cc.views.server_error"
