# inventory/urls.py
from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import Iterable, Optional

from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, include, path, re_path, reverse
from django.views.generic import TemplateView, RedirectView
from django.contrib.auth.decorators import login_required
from django.http.response import HttpResponseBase  # type checks
from django.core.handlers.wsgi import WSGIRequest  # type checks

# ---------------------------------------------------------------------
# Import page views (your real templates live here)
# ---------------------------------------------------------------------
try:
    from . import views
except Exception:
    views = SimpleNamespace()

# Optional dashboard-specific views
try:
    from . import views_dashboard
except Exception:
    views_dashboard = SimpleNamespace()

# NEW: optional quick-sell page view
try:
    from .views_sell import sell_quick_page as _sell_quick_page
except Exception:
    _sell_quick_page = TemplateView.as_view(template_name="inventory/sell_quick.html")

# PHASE 4: Price editing views (manager-only)
try:
    from . import views_price_edit
except Exception:
    views_price_edit = SimpleNamespace()


# ---------------------------------------------------------------------
# Import API modules (prefer api_views)
# ---------------------------------------------------------------------
def _import_optional(modname: str):
    try:
        return importlib.import_module(f".{modname}", package=__package__)
    except Exception:
        return SimpleNamespace()


_api_v2_primary = _import_optional("api_views")  # Primary v2
_api_v2_alt = _import_optional("api_view")  # Alt v2 module

# Merge v2 sources into one namespace
_api_v2 = SimpleNamespace()
for _src in (_api_v2_primary, _api_v2_alt):
    for _k in dir(_src):
        if not _k.startswith("_"):
            setattr(_api_v2, _k, getattr(_src, _k))

# Legacy API fallback
try:
    from . import api as _api_legacy
except Exception:
    _api_legacy = SimpleNamespace()

# Optional audit views
try:
    from . import views_audit as _views_audit
except Exception:
    _views_audit = SimpleNamespace()

# Optional Docs (Invoices/Quotations) module
try:
    from . import views_docs as _docs
except Exception:
    _docs = SimpleNamespace()

# Optional Phones views (for gamified scan-in)
try:
    from . import views_phones as _phones_views
except Exception:
    _phones_views = SimpleNamespace()

# Unified electronics scan-in/scan-sell (Phones + Laptops + Desktops)
try:
    from . import views_electronics_unified as _electronics_unified
except Exception:
    _electronics_unified = SimpleNamespace()

# Import phone products view (brand-first Add Products)
try:
    from . import views_phone_products as _phone_products_views
except Exception:
    _phone_products_views = SimpleNamespace()

# Gamified Wizard views - BOOT-SAFE with placeholder views
_wizard_import_exc = None
try:
    from . import views_wizard as _wizard_mod
except Exception as e:
    _wizard_import_exc = e
    _wizard_mod = None
    print(f"WARNING: Failed to import views_wizard: {e}")

def _missing_wizard_view(name: str):
    """Factory for placeholder views when wizard import fails"""
    from django.core.exceptions import ImproperlyConfigured
    def _view(*args, **kwargs):
        raise ImproperlyConfigured(
            f"Wizard view '{name}' is unavailable because views_wizard failed to import: {_wizard_import_exc}"
        ) from _wizard_import_exc
    return _view

if _wizard_mod is None:
    # Create placeholder namespace with all wizard views to prevent AttributeError at import time
    _wizard_views = SimpleNamespace(
        liquor_wizard=_missing_wizard_view("liquor_wizard"),
        liquor_wizard_submit=_missing_wizard_view("liquor_wizard_submit"),
        phones_wizard=_missing_wizard_view("phones_wizard"),
        phones_wizard_submit=_missing_wizard_view("phones_wizard_submit"),
        pharmacy_wizard=_missing_wizard_view("pharmacy_wizard"),
        pharmacy_wizard_submit=_missing_wizard_view("pharmacy_wizard_submit"),
        clothing_wizard=_missing_wizard_view("clothing_wizard"),
        clothing_wizard_submit=_missing_wizard_view("clothing_wizard_submit"),
        check_barcode_duplicate=_missing_wizard_view("check_barcode_duplicate"),
    )
else:
    # Successfully imported - use real views
    _wizard_views = SimpleNamespace(
        liquor_wizard=_wizard_mod.liquor_wizard,
        liquor_wizard_submit=_wizard_mod.liquor_wizard_submit,
        phones_wizard=_wizard_mod.phones_wizard,
        phones_wizard_submit=_wizard_mod.phones_wizard_submit,
        pharmacy_wizard=_wizard_mod.pharmacy_wizard,
        pharmacy_wizard_submit=_wizard_mod.pharmacy_wizard_submit,
        clothing_wizard=_wizard_mod.clothing_wizard,
        clothing_wizard_submit=_wizard_mod.clothing_wizard_submit,
        check_barcode_duplicate=_wizard_mod.check_barcode_duplicate,
    )

# Stock assignment views (manager-only)
try:
    from . import views_stock_assign as _stock_assign
except Exception:
    _stock_assign = SimpleNamespace()

# Stock control views (transfer, edit IMEI, archive, restore)
try:
    from . import views_stock_controls as _stock_controls
except Exception:
    _stock_controls = SimpleNamespace()

# Archive flow views (premium 4-step archive process)
try:
    from . import views_archive as _archive_views
except Exception:
    _archive_views = SimpleNamespace()

# Laptop views
try:
    from . import views_laptops as _laptop_views
except Exception:
    _laptop_views = SimpleNamespace()

from .views_dispatch import product_new_entry as product_new_entry_view, vertical_dispatcher

# ---------------------------------------------------------------------
# Guards (role / tenant)
# ---------------------------------------------------------------------
try:
    from core.decorators import manager_required
except Exception:

    def manager_required(view_func):
        return view_func


try:
    from tenants.utils import require_business
except Exception:

    def require_business(view_func):
        return view_func


_need_biz = require_business
app_name = "inventory"



# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def _stub(msg: str):
    def _fn(_request, *args, **kwargs):
        return JsonResponse({"ok": False, "error": msg}, status=501)

    return _fn

# Resolve scan_sell_landing now that _stub and _need_biz are available
_scan_sell_landing = _need_biz(
    getattr(_electronics_unified, "scan_sell_landing", _stub("scan_sell_landing not found"))
)


def _safe_reverse(view_name: str, *args, **kwargs) -> Optional[str]:
    try:
        return reverse(view_name, args=args, kwargs=kwargs)
    except NoReverseMatch:
        if ":" in view_name:
            _, bare = view_name.split(":", 1)
            try:
                return reverse(bare, args=args, kwargs=kwargs)
            except NoReverseMatch:
                pass
    return None


# JSON API safety
def _ensure_response(view_func):
    def _wrapped(request, *args, **kwargs):
        out = view_func(request, *args, **kwargs)
        if isinstance(out, HttpResponseBase):
            return out
        if callable(out) and not isinstance(out, WSGIRequest):
            name = getattr(out, "__name__", "view")
            return HttpResponse(f"{name}: callable returned by view (not executed)")
        return HttpResponse(out if out is not None else "")

    return _wrapped


# Turn CBVs into callables once.
def _callable_view(obj):
    try:
        as_view = getattr(obj, "as_view", None)
        if callable(as_view):
            return as_view()
    except Exception:
        pass
    return obj


# IMPORTANT: Realize only CBVs. Do NOT pre-call functions/factories.
def _realize_view(obj):
    return _callable_view(obj)


# UPDATED: page executor with template fallback
def _page_exec(view_func, template_name: Optional[str] = None):
    """
    Execute a page view; if it doesn't return a proper HttpResponse,
    render `template_name` (if provided) as a safe fallback.
    """

    def _wrapped(request, *args, **kwargs):
        out = view_func(request, *args, **kwargs)

        # Already a proper response (TemplateResponse/HttpResponse)
        if isinstance(out, HttpResponseBase):
            return out

        # If a callable leaked through (factory), try calling it once
        if callable(out):
            try:
                resp = out(request, *args, **kwargs)
                if isinstance(resp, HttpResponseBase):
                    return resp
            except TypeError:
                try:
                    resp = out()
                    if isinstance(resp, HttpResponseBase):
                        return resp
                except Exception:
                    pass

        # Fallback to known template if supplied
        if template_name:
            try:
                return render(request, template_name, {})
            except Exception:
                pass

        # Strings/bytes → HTML
        if isinstance(out, (str, bytes)):
            return HttpResponse(out)

        # Final fallback to an empty but valid page
        return (
            render(request, "inventory/time_logs.html", {})
            if template_name == "inventory/time_logs.html"
            else HttpResponse("")
        )

    return _wrapped


_FALLBACKS = {
    "inventory:stock_list": "/inventory/list/",
    "product_list": "/inventory/list/",
    "inventory:inventory_dashboard": "/inventory/dashboard/",
    "inventory:scan_in": "/inventory/scan-in/",
    "inventory:scan_sold": "/inventory/scan-sold/",
    "inventory:scan_web": "/inventory/scan-web/",
    "inventory:place_order_page": "/inventory/place-order/",
    "inventory:place_order": "/inventory/orders/new/",
    "inventory:product_create": "/inventory/products/new/",
}


def _redirect_to(view_name: str):
    def _v(request, *args, **kwargs):
        url = _safe_reverse(view_name, args, kwargs) or _FALLBACKS.get(view_name) or "/"
        return redirect(url)

    return _v


def _shared_store_redirect(target_name: str):
    """GET on a legacy serialised-item page (IMEI stock list, scan-in, scan-sold)
    by a business that runs on the shared store engine goes to the shared
    screen instead (tenants/services/engine.py). Posts are untouched so no
    in-flight form loses data; phones and every other kind are unaffected."""
    def deco(view):
        def _v(request, *args, **kwargs):
            if request.method in ("GET", "HEAD"):
                try:
                    from tenants.services.engine import uses_shared_store
                    from tenants.utils import get_active_business

                    business = getattr(request, "business", None) or get_active_business(request)
                    if business is not None and uses_shared_store(business):
                        url = _safe_reverse(target_name)
                        if url:
                            return redirect(url)
                except Exception:
                    pass
            return view(request, *args, **kwargs)

        return _v

    return deco


_LEGACY_SELL_PATHS = ("/inventory/scan-sold", "/inventory/scan-sell", "/inventory/sell-landing",
                      "/inventory/sell/quick")


def _sidebar_sell_urls(request) -> tuple:
    """(business kind, the Sell / POS addresses in this business's sidebar)."""
    from inventory.utils_verticals import get_vertical_sidebar_items

    business = getattr(request, "business", None)
    if business is None:
        from tenants.utils import get_active_business
        business = get_active_business(request)
    kind = (getattr(business, "business_kind", "") or "").lower()
    urls = []
    for item in get_vertical_sidebar_items(kind) if kind else []:
        if item.get("key") in ("sell", "pos") and item.get("url"):
            url = item["url"] if str(item["url"]).startswith("/") else _safe_reverse(item["url"])
            if url:
                urls.append(url)
    return kind, urls


def _is_legacy_sell(url: str) -> bool:
    return url.split("?")[0].rstrip("/").endswith(_LEGACY_SELL_PATHS)


def _current_sell_url(request) -> str:
    """The Sell screen this business uses today (the sidebar's Sell entry), else its dashboard."""
    try:
        from inventory.utils_verticals import get_vertical_dashboard_url

        kind, urls = _sidebar_sell_urls(request)
        for url in urls:
            if not _is_legacy_sell(url):
                return url
        if urls:  # the vertical still sells through a legacy page (served, not redirected)
            return urls[0]
        return (get_vertical_dashboard_url(kind) if kind else None) or "/"
    except Exception:  # never strand the user on a legacy URL
        return _safe_reverse("inventory:phone_pos") or "/"


def _sell_page_is_in_use(request) -> bool:
    """True when this business's own Sell entry is the legacy page (hardware sells through scan-sold)."""
    try:
        _, urls = _sidebar_sell_urls(request)
        here = request.path.rstrip("/")
        return any(_is_legacy_sell(u) and u.split("?")[0].rstrip("/") == here for u in urls)
    except Exception:
        return False


def _legacy_sell_page(view):
    """Retired sell pages (scan-sold, scan-sell, sell/quick).

    Opening one sends the user to their vertical's current Sell screen, unless the
    page is still that vertical's own Sell entry (hardware sells through scan-sold). Form posts
    from older clients still reach the original handler so no sale is lost. Laptop
    and desktop category links keep going to their sale wizards.
    """
    def _v(request, *args, **kwargs):
        if (request.method in ("GET", "HEAD") and request.GET.get("category") not in ("laptops", "desktops")
                and not _sell_page_is_in_use(request)):
            return redirect(_current_sell_url(request))
        return view(request, *args, **kwargs)

    return _v


def _forward_to_root_login(request, *args, **kwargs):
    qs = request.META.get("QUERY_STRING", "")
    url = "/login/"
    if qs:
        url = f"{url}?{qs}"
    return redirect(url)


def _resolve_page(candidate_names: Iterable[str], template_name: str, missing_msg: str):
    for nm in candidate_names:
        obj = getattr(views, nm, None)
        if obj is None:
            continue
        rv = _realize_view(obj)
        if callable(rv):
            return rv
    return TemplateView.as_view(template_name=template_name) if template_name else _stub(missing_msg)


def _get_any(names: tuple[str, ...], *sources, msg: str | None = None):
    for src in sources:
        for name in names:
            fn = getattr(src, name, None)
            if fn is None:
                continue
            rv = _realize_view(fn)
            if callable(rv):
                return rv
    return _stub(msg or f"{'/'.join(names)} endpoint not implemented")


# ---------------------------------------------------------------------
# Stock-list glue (+ keys used by product routing)
# ---------------------------------------------------------------------
_BIZ_KEYS = ("biz", "business", "business_id", "tenant", "tenant_id")
_LOC_KEYS = ("loc", "location", "location_id", "store", "store_id", "warehouse_id")

_SESS_BIZ = ("active_business_id", "business_id", "tenant_id", "current_business_id")
_SESS_LOC = ("active_location_id", "location_id", "store_id", "current_location_id")

_VALID_STATUS = {"all", "available", "in_stock", "selling", "sold", "archived"}


def _derive_active_ids(request):
    bid = getattr(request, "business_id", None)
    lid = getattr(request, "active_location_id", None)

    if bid is None:
        sess = getattr(request, "session", {}) or {}
        bid = next((sess.get(k) for k in _SESS_BIZ if sess.get(k) is not None), None)
    if lid is None:
        sess = getattr(request, "session", {}) or {}
        lid = next((sess.get(k) for k in _SESS_LOC if sess.get(k) is not None), None)

    if bid is None:
        for k in _BIZ_KEYS:
            v = request.GET.get(k)
            if v:
                bid = v
                break
    if lid is None:
        for k in _LOC_KEYS:
            v = request.GET.get(k)
            if v:
                lid = v
                break
    return bid, lid


def _coerce_int(v):
    try:
        return int(v)
    except Exception:
        return v


def _stock_list_wrapper(view_func):
    def _wrapped(request, *args, **kwargs):
        if request.method == "GET":
            bid, lid = _derive_active_ids(request)
            qs = request.GET.copy()
            if bid is not None:
                bid = _coerce_int(bid)
                for key in _BIZ_KEYS:
                    qs[key] = bid
            if lid is not None:
                lid = _coerce_int(lid)
                for key in _LOC_KEYS:
                    qs[key] = lid

            raw_status = (qs.get("status") or "").strip().lower()
            if raw_status in ("", "ai") or raw_status not in _VALID_STATUS:
                qs["status"] = "all"

            if qs.get("view") not in ("all", "mine", "store"):
                qs["view"] = "all"

            if qs.urlencode() != request.GET.urlencode():
                return redirect(f"{request.path}?{qs.urlencode()}")

        return view_func(request, *args, **kwargs)

    return _wrapped


# ---------------------------------------------------------------------
# Resolve views safely
# ---------------------------------------------------------------------
_inventory_dashboard = _get_any(
    ("inventory_dashboard",), views_dashboard, views, msg="inventory_dashboard view missing"
)
_stock_list = _get_any(
    ("stock_list", "inventory_list"), views, _api_v2, _api_legacy, msg="stock_list endpoint not implemented"
)

_scan_in_page_view = _resolve_page(
    ("scan_in", "scan_in_page", "scan_in_view", "scan_in_form"),
    template_name="inventory/scan_in.html",
    missing_msg="scan_in page view missing",
)
_scan_sold_page_view = _resolve_page(
    ("scan_sold", "scan_sold_page", "scan_sold_view", "scan_sold_form"),
    template_name="inventory/scan_sold.html",
    missing_msg="scan_sold page view missing",
)

_scan_in_tester = _resolve_page(
    ("scan_in_page", "scan_in_view", "scan_in_form"),
    template_name="inventory/scan_in.html",
    missing_msg="scan_in page view missing",
)
_scan_sold_tester = _resolve_page(
    ("scan_sold_page", "scan_sold_view", "scan_sold_form"),
    template_name="inventory/scan_sold.html",
    missing_msg="scan_sold page view missing",
)
_place_order_page = _resolve_page(
    ("place_order_page", "place_order_view"),
    template_name="inventory/place_order.html",
    missing_msg="place order page not implemented",
)
_scan_web = _resolve_page(
    ("scan_web",), template_name="inventory/scan_web.html", missing_msg="scan_web page view missing"
)

_stock_detail = _get_any(("stock_detail",), views, msg="stock_detail page view missing")
_export_csv = _get_any(("export_csv",), views, msg="export_csv view missing")
_dashboard_export = _get_any(("dashboard_export_csv",), views, msg="dashboard_export view missing")

_update_stock = _get_any(("update_stock",), views, msg="update_stock view missing")
_delete_stock = _get_any(("delete_stock",), views, msg="delete_stock view missing")
_restore_stock = _get_any(("restore_stock",), views, msg="restore_stock view missing")

# ---- Time pages: import raw, then realize CBVs ONLY ----
try:
    from .views_time import (
        _time_checkin_page as __time_checkin_page_raw,
        _time_logs_page as __time_logs_page_raw,
        _time_logs_api,
        _time_logs_export_csv,
        _time_log_correct,
        _time_missed_clockout,
        time_attendance_action as _time_attendance_action,
        _mgr_time_overview_page as __mgr_time_overview_page_raw,
        _mgr_time_overview_api,
        my_time_logs_page as __my_time_logs_page_raw,
    )

    _time_checkin_page = _realize_view(__time_checkin_page_raw)
    _time_logs_page = _realize_view(__time_logs_page_raw)
    _mgr_time_overview_page = _realize_view(__mgr_time_overview_page_raw)
    _my_time_logs_page = _realize_view(__my_time_logs_page_raw)
except Exception:
    _time_checkin_page = TemplateView.as_view(template_name="inventory/time_checkin.html")
    _time_logs_page = TemplateView.as_view(template_name="inventory/time_logs.html")
    _time_logs_api = _stub("time_logs_api not implemented")
    _time_logs_export_csv = _stub("time_logs_export_csv not implemented")
    _time_log_correct = _stub("time_log_correct not implemented")
    _time_missed_clockout = _stub("time_missed_clockout not implemented")
    _time_attendance_action = _stub("time_attendance_action not implemented")

    def _mgr_time_overview_page(request, *a, **k):
        return render(request, "inventory/time_overview.html", {"agents": []})

    def _mgr_time_overview_api(request, *a, **k):
        return JsonResponse({"ok": False, "error": "manager_time_overview_api not available"}, status=501)

    _my_time_logs_page = lambda request, *a, **k: TemplateView.as_view(  # noqa: E731
        template_name="inventory/time_logs.html"
    )(request)

_wallet_page = _get_any(("wallet_page",), views, msg="wallet page view missing")

_healthz = _get_any(("healthz",), views, msg="OK")
_settings_view = _get_any(("settings_home", "settings"), views, msg="settings view missing")


# ---------- ORDERS: resolve directly, no stub shadowing ----------
def _resolve_orders_list_view():
    fn = getattr(views, "orders_list", None)
    if fn is not None:
        rv = _realize_view(fn)
        if callable(rv):
            return rv

    def _fallback(request, *args, **kwargs):
        return render(
            request,
            "inventory/orders_list.html",
            {"page_obj": None, "orders": [], "message": "Orders model not available yet."},
        )

    return _fallback


_orders_list_view = _resolve_orders_list_view()


def _resolve_orders_list_api():
    api_fn = getattr(_api_v2_primary, "orders_list_api", None)
    if callable(api_fn):
        return api_fn

    def _api_ok(_request, *args, **kwargs):
        return JsonResponse({"ok": True, "count": 0, "orders": []}, status=200)

    return _api_ok


_orders_list_api = _resolve_orders_list_api()

_po_invoice = _get_any(("po_invoice",), views, msg="invoice view missing")

# -------- APIs (prefer direct -> v2 -> legacy) ----------
# Business-scoped, validated scan APIs. (The generic handlers previously
# selected here did get_or_create(imei=...) across ALL businesses -- a scan
# could re-home another business's device -- and "sold" without a Sale.)
from inventory import views_scan as _views_scan  # noqa: E402
from inventory import views_receiving as _receiving  # noqa: E402
from inventory import views_time_auto as _time_auto_views  # noqa: E402
from inventory import views_time_report as _time_report_views  # noqa: E402

_scan_in_api = login_required(_need_biz(_views_scan.api_scan_in))
_scan_sold_api = login_required(_need_biz(_views_scan.api_scan_sold))

_api_stock_status_direct = getattr(views, "api_stock_status", None)
_api_stock_status_view = (
    getattr(_api_v2_primary, "api_stock_status", None)
    or _api_stock_status_direct
    or _get_any(
        ("api_stock_status", "stock_status", "stock_status_api"),
        _api_v2,
        _api_legacy,
        msg="api_stock_status not implemented",
    )
)
_mark_sold_view = getattr(_api_v2_primary, "api_mark_sold", None) or _get_any(
    ("api_mark_sold",), _api_v2, _api_legacy, msg="api_mark_sold not implemented"
)

_api_imei_lookup = getattr(_api_v2_primary, "imei_lookup", None) or _get_any(
    ("imei_lookup", "api_imei_lookup"), _api_v2, _api_legacy, msg="imei_lookup not implemented"
)

_api_stock_list_view = getattr(_api_v2_primary, "stock_list", None) or _get_any(
    ("stock_list",), _api_v2, _api_legacy, msg="stock_list API not implemented"
)

_scan_sold_submit_view = getattr(views, "scan_sold_submit", None) or _stub("scan_sold_submit view not implemented")

_time_checkin_view = _get_any(("api_time_checkin",), _api_v2, _api_legacy, msg="api_timecheckin not implemented")
_geo_ping_view = _get_any(("api_geo_ping", "geo_ping"), _api_v2, _api_legacy, msg="api_geo_ping not implemented")

# Prefer the service-backed Time Logs API used by the manager dashboard.
_api_time_logs_view = (
    _time_logs_api or
    getattr(_api_v2_primary, "api_time_logs", None)  # ✅ primary, exact
    or getattr(_api_v2_primary, "time_logs_api", None)  # legacy name inside api_views
    or _get_any(("api_time_logs", "time_logs_api"), _api_v2, _api_legacy, msg="time_logs_api not implemented")
)

_timeclock_event_view = _get_any(
    ("api_timeclock_event", "api_clock_event"),
    views,
    _api_v2,
    _api_legacy,
    msg="api_timeclock_event not implemented",
)
_timeclock_bootstrap_view = _get_any(
    ("api_timeclock_bootstrap", "api_clock_bootstrap"),
    views,
    _api_v2,
    _api_legacy,
    msg="api_timeclock_bootstrap not implemented",
)

_wallet_summary = _get_any(("api_wallet_summary",), _api_v2, _api_legacy, msg="api_wallet_summary not implemented")
_wallet_add_txn = _get_any(("api_wallet_add_txn",), _api_v2, _api_legacy, msg="api_wallet_add_txn not implemented")
_sales_trend_view = _get_any(
    ("api_sales_trend", "sales_trend"), _api_v2, _api_legacy, msg="api_sales_trend not implemented"
)
_top_models_view = _get_any(("api_top_models",), _api_v2, _api_legacy, msg="api_top_models not implemented")
_profit_bar_view = _get_any(("api_profit_bar",), _api_v2, _api_legacy, msg="api_profit_bar not implemented")
_value_trend_view = _get_any(
    ("value_trend", "api_value_trend", "api_sales_trend", "sales_trend"),
    _api_v2,
    _api_legacy,
    msg="api_value_trend not implemented",
)

# >>> ADD THIS MISSING RESOLVER <<<
_agent_trend_view = _get_any(("api_agent_trend",), _api_v2, _api_legacy, msg="api_agent_trend not implemented")

_restock_heatmap = getattr(_api_v2_primary, "restock_heatmap_api", None) or _get_any(
    ("restock_heatmap", "restock_heatmap_api"), _api_v2, _api_legacy, msg="restock_heatmap not implemented"
)

_api_order_price = _get_any(("api_order_price",), _api_v2, _api_legacy, msg="api_order_price not implemented")
_api_stock_models = _get_any(("api_stock_models",), _api_v2, _api_legacy, msg="api_stock_models not implemented")
_api_place_order = _get_any(("api_place_order",), _api_v2, _api_legacy, msg="api_place_order not implemented")

_predictions_view = _get_any(
    ("predictions_summary", "predictions_view", "predictions_api"),
    views_dashboard,
    _api_v2,
    _api_legacy,
    msg="predictions endpoint not implemented",
)

_cash_overview_view = _get_any(("api_cash_overview",), _api_v2, _api_legacy, msg="api_cash_overview not implemented")

_alerts_view = _get_any(("api_alerts",), _api_v2, _api_legacy, msg="api_alerts not implemented")

_inventory_summary_view = getattr(_api_v2_primary, "api_inventory_summary", None) or _get_any(
    ("api_inventory_summary",), _api_v2, _api_legacy, msg="api_inventory_summary not implemented"
)

_api_product_create = _get_any(
    ("api_product_create", "product_create_api", "api_create_product"),
    _api_v2,
    _api_legacy,
    msg="api_product_create not implemented",
)
_api_product_update_price = _get_any(
    ("api_product_update_price",),
    _api_v2,
    _api_legacy,
    msg="api_product_update_price not implemented",
)


def _json_501(msg: str):
    def _v(_request, *a, **k):
        return JsonResponse({"ok": False, "error": msg}, status=501)

    return _v


_api_task_submit = (
    getattr(_api_v2_primary, "api_task_submit", None)
    or getattr(_api_v2, "api_task_submit", None)
    or getattr(_api_legacy, "api_task_submit", None)
    or _json_501("api_task_submit missing")
)

_api_task_status = (
    getattr(_api_v2_primary, "api_task_status", None)
    or getattr(_api_v2, "api_task_status", None)
    or getattr(_api_legacy, "api_task_status", None)
    or _json_501("api_task_status missing")
)

_api_audit_verify = (
    getattr(_api_v2_primary, "api_audit_verify", None)
    or getattr(_api_v2, "api_audit_verify", None)
    or getattr(_api_legacy, "api_audit_verify", None)
    or _json_501("api_audit_verify missing")
)

_backfill_sale_view = getattr(_api_v2_primary, "api_backfill_sale", None) or _get_any(
    ("api_backfill_sale",), _api_v2, _api_legacy, msg="api_backfill_sale not implemented"
)

# --- NEW: Business-manager stock update/delete resolvers (JSON) ---
_api_stock_update_instock = _get_any(
    ("stock_update_instock", "api_stock_update_instock"),
    _api_v2,
    _api_legacy,
    msg="stock_update_instock not implemented",
)
_api_stock_delete = _get_any(
    ("stock_delete", "api_stock_delete"),
    _api_v2,
    _api_legacy,
    msg="api_stock_delete not implemented",
)

# NEW: Phone catalog API endpoints (from views_scan.py)
try:
    from .views_scan import api_phone_brands, api_phone_models, api_phone_cost_by_imei

    _phone_brands_api = api_phone_brands
    _phone_models_api = api_phone_models
    _phone_cost_by_imei_api = api_phone_cost_by_imei
except ImportError:
    _phone_brands_api = _stub("api_phone_brands not available")
    _phone_models_api = _stub("api_phone_models not available")
    _phone_cost_by_imei_api = _stub("api_phone_cost_by_imei not available")


# ---------------------------------------------------------------------
# Product-create page (BUSINESS-SPECIFIC UI; model-agnostic)
# ---------------------------------------------------------------------
def _normalize_label(val: str) -> str:
    v = (val or "").strip().lower()
    if v in {"phones & electronics", "electronics", "phone", "phones", "mobile", "mobiles"}:
        return "phones"
    if v in {"pharmacy", "chemist", "medicine", "drugstore"}:
        return "pharmacy"
    if v in {"liquor", "bar", "alcohol", "pub", "bottle-store", "bottle store"}:
        return "liquor"
    if v in {"grocery", "groceries", "supermarket", "retail", "supermarket & groceries"}:
        return "grocery"
    if v in {"clothing", "clothes", "apparel"}:
        return "clothing"
    return "generic"


def _coerce_str(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, str):
        return v
    for attr in ("value", "label", "name"):
        try:
            s = getattr(v, attr)
            if isinstance(s, str) and s.strip():
                return s
        except Exception:
            pass
    return None


def _mode_from_session(session) -> Optional[str]:
    if not session:
        return None
    for key in (
        "business_kind",
        "business_type",
        "business_vertical",
        "vertical",
        "category",
        "industry",
        "tenant_vertical",
        "active_business_vertical",
    ):
        val = _coerce_str(session.get(key))
        if val:
            return _normalize_label(val)
    return None


def _current_business_from_request(request):
    biz = (
        getattr(request, "business", None)
        or getattr(request, "active_business", None)
        or getattr(getattr(request, "user", None), "business", None)
        or getattr(getattr(request, "tenant", None), "business", None)
    )
    if biz:
        return biz

    sess = getattr(request, "session", {}) or {}
    bid = next((sess.get(k) for k in _SESS_BIZ if sess.get(k) is not None), None)
    if bid:
        try:
            from tenants.models import Business

            return Business.objects.filter(id=bid).first()
        except Exception:
            return None
    return None


def _infer_product_mode(request) -> str:
    q_mode = _normalize_label(request.GET.get("mode", ""))
    if q_mode in {"phones", "pharmacy", "liquor", "grocery", "clothing"}:
        return q_mode

    biz = _current_business_from_request(request)
    if biz:
        for attr in ("vertical", "category", "industry", "type", "kind", "sector", "business_kind", "business_type"):
            val = _coerce_str(getattr(biz, attr, None))
            if val:
                return _normalize_label(val)
            disp_fn = getattr(biz, f"get_{attr}_display", None)
            if callable(disp_fn):
                try:
                    v = disp_fn()
                    v = _coerce_str(v)
                    if v:
                        return _normalize_label(v)
                except Exception:
                    pass

    from_sess = _mode_from_session(getattr(request, "session", {}) or {})
    if from_sess:
        return from_sess

    return "generic"


def _coerce_str(v) -> Optional[str]:  # (kept as-is; defined earlier)
    if v is None:
        return None
    if isinstance(v, str):
        return v
    for attr in ("value", "label", "name"):
        try:
            s = getattr(v, attr)
            if isinstance(s, str) and s.strip():
                return s
        except Exception:
            pass
    return None


def product_create_page(request):
    from django import forms

    mode = _infer_product_mode(request)

    if mode == "phones":

        class DynamicProductForm(forms.Form):
            brand = forms.CharField(label="Brand name", max_length=80, required=True)
            model = forms.CharField(label="Model number (optional)", max_length=80, required=False)
            specs = forms.CharField(label="Specs", widget=forms.Textarea(attrs={"rows": 4}), required=True)
            price = forms.DecimalField(label="Price", max_digits=12, decimal_places=2, required=True)
            phone_name = forms.CharField(label="Phone name", max_length=120, required=True)

        page_title = "Add Phone"
        page_hint = "Phones: IMEI captured on Scan IN (15 digits)."

    elif mode == "liquor":

        class DynamicProductForm(forms.Form):
            liquor_name = forms.CharField(label="Liquor name", max_length=120, required=True)
            price_bottle = forms.DecimalField(label="Price per bottle", max_digits=12, decimal_places=2, required=True)
            price_shot = forms.DecimalField(
                label="Price per shot (optional)", max_digits=12, decimal_places=2, required=False
            )
            shots_per_bottle = forms.IntegerField(
                label="Number of shots in bottle (optional)", min_value=1, required=False
            )
            qty_bottles = forms.IntegerField(
                label="Quantity of bottles received (optional)", min_value=0, required=False
            )

        page_title = "Add Liquor"
        page_hint = "Liquor: sell by bottle or shots; no Scan IN/Sold pages needed."

    elif mode == "pharmacy":

        class DynamicProductForm(forms.Form):
            barcode = forms.CharField(label="Barcode (12–13 digits, optional)", max_length=13, required=False)
            medicine_name = forms.CharField(label="Medicine name", max_length=120, required=True)
            quantity = forms.IntegerField(label="Quantity", min_value=0, required=True)
            price_per_unit = forms.DecimalField(label="Price per unit", max_digits=12, decimal_places=2, required=True)

        page_title = "Add Medicine"
        page_hint = "Pharmacy: medicine name, quantity and unit price."

    elif mode == "grocery":

        class DynamicProductForm(forms.Form):
            product_name = forms.CharField(label="Product name", max_length=120, required=True)
            quantity = forms.IntegerField(label="Quantity", min_value=0, required=True)
            price_per_unit = forms.DecimalField(label="Price per unit", max_digits=12, decimal_places=2, required=True)
            barcode = forms.CharField(label="Barcode (optional)", max_length=32, required=False)

        page_title = "Add Grocery Item"
        page_hint = "Groceries: simple product with quantity and unit price."

    elif mode == "clothing":

        class DynamicProductForm(forms.Form):
            product_name = forms.CharField(label="Clothing item", max_length=120, required=True)
            size = forms.CharField(label="Size (e.g., M, 42)", max_length=32, required=False)
            price = forms.DecimalField(label="Price", max_digits=12, decimal_places=2, required=True)

        page_title = "Add Clothing Item"
        page_hint = "Clothing: simple item with optional size."

    else:

        class DynamicProductForm(forms.Form):
            brand = forms.CharField(label="Brand", max_length=80, required=True)
            product_name = forms.CharField(label="Product name", max_length=120, required=True)
            price = forms.DecimalField(label="Price", max_digits=12, decimal_places=2, required=True)

        page_title = "Add Product"
        page_hint = "Generic products: simple details."

    if request.method == "POST":
        form = DynamicProductForm(request.POST)
        if form.is_valid():
            dest = _safe_reverse("inventory:stock_list") or "/inventory/list/"
            return redirect(dest)
    else:
        form = DynamicProductForm()

    ctx = {
        "PRODUCT_MODE": mode,
        "PAGE_TITLE": page_title,
        "PAGE_HINT": page_hint,
        "business": _current_business_from_request(request),
        "form": form,
    }
    return render(request, "inventory/product_create.html", ctx)


def product_create_router(request):
    mapping = {
        "phones": "inventory:product_create_phones",
        "pharmacy": "inventory:product_create_pharmacy",
        "liquor": "inventory:product_create_liquor",
        "grocery": "inventory:product_create_grocery",
        "clothing": "inventory:product_create_clothing",
    }
    mode = _infer_product_mode(request)
    if mode in mapping:
        url = _safe_reverse(mapping[mode]) or f"/inventory/{mode}/products/new/"
        return redirect(url)
    return product_create_page(request)


def _product_create_for_mode_factory(force_mode: str):
    def _view(request, *args, **kwargs):
        q = request.GET.copy()
        q["mode"] = force_mode
        request.GET = q
        return product_create_page(request)

    return _view


# ---------------------------------------------------------------------
# Import v2 polished create/edit/delete views — HARD require v2
# ---------------------------------------------------------------------
try:
    from . import views_products_v2 as prodv2

    if not getattr(prodv2, "V2_LOADED", False):
        raise ImportError("views_products_v2 did not set V2_LOADED")
except Exception:
    raise

# ---------------------------------------------------------------------
# Best “Add Product” entry: chooses the correct v2 page
# ---------------------------------------------------------------------
try:
    from .helpers import product_new_url_for_business
except Exception:

    def product_new_url_for_business(biz):  # type: ignore
        def _norm(val: Optional[str]) -> str:
            return (val or "").strip().lower()

        v = None
        if biz:
            for attr in ("template_key", "vertical", "category", "industry", "type", "kind", "sector"):
                val = getattr(biz, attr, None)
                if isinstance(val, str) and val.strip():
                    v = (val or "").strip().lower()
                    break
        v = v or "phones"
        if v in {"clothing", "fashion", "apparel"}:
            return _safe_reverse("inventory:clothing_product_new_v2") or "/inventory/clothing/products/new/v2/"
        if v in {"liquor", "bar", "pub"}:
            return _safe_reverse("inventory:liquor_product_new_v2") or "/inventory/liquor/products/new/v2/"
        return _safe_reverse("inventory:merch_product_new") or "/inventory/merch/products/new/v2/"


@login_required
@_need_biz
def _legacy_product_new_entry(request):
    try:
        sess_v = (request.session.get("active_business_vertical") or "").strip().lower()
    except Exception:
        sess_v = ""

    if sess_v in {"clothing", "liquor", "phones"}:
        if sess_v == "clothing":
            url = _safe_reverse("inventory:clothing_product_new_v2") or "/inventory/clothing/products/new/v2/"
        elif sess_v == "liquor":
            url = _safe_reverse("inventory:liquor_product_new_v2") or "/inventory/liquor/products/new/v2/"
        else:
            url = _safe_reverse("inventory:merch_product_new") or "/inventory/merch/products/new/v2/"
        return redirect(url)

    url = product_new_url_for_business(getattr(request, "business", None))
    return redirect(url)


# ---------------------------------------------------------------------
# Local redirect helpers
# ---------------------------------------------------------------------
def _list_all_redirect(request):
    base = _safe_reverse("inventory:stock_list") or _safe_reverse("stock_list") or "/inventory/list/"
    qs = request.GET.copy()
    qs["view"] = "all"
    join = "&" if "?" in base else "?"
    return redirect(f"{base}{join}{qs.urlencode()}")


def _home_redirect(_request):
    url = (
        _safe_reverse("inventory:inventory_dashboard")
        or _safe_reverse("inventory_dashboard")
        or "/inventory/dashboard/"
    )
    return redirect(url)


# ---------------------------------------------------------------------
# NEW: Locations + Alerts page resolvers (safe fallbacks)
# ---------------------------------------------------------------------
_locations_view = _get_any(("locations",), views, msg="locations view missing")
_alerts_page = _resolve_page(
    ("alerts_feed", "alerts"), template_name="inventory/alerts_feed.html", missing_msg="alerts page view missing"
)
_capture_gps = _get_any(("capture_gps",), views, msg="capture_gps not implemented")


# ---------------------------------------------------------------------
# Docs (Invoices / Quotations) resolvers — SAFE fallbacks
# ---------------------------------------------------------------------
def _html_fallback(title: str, tip: str):
    def _view(_request, *a, **k):
        return HttpResponse(
            f"""<!doctype html><meta charset='utf-8'>
            <body style="font-family:system-ui;background:#0b1020;color:#eef2ff;margin:0">
            <div style="max-width:900px;margin:24px auto;padding:0 16px">
              <h2>{title}</h2>
              <div style="background:#0e152b;border:1px solid #1c2541;border-radius:14px;padding:16px">
                <p>{tip}</p>
              </div>
            </div></body>""",
            content_type="text/html",
        )

    return _view


_docs_home_view = getattr(_docs, "docs_home", None) or _html_fallback("Business Docs", "Docs module not loaded yet.")
_doc_new_invoice = getattr(_docs, "doc_new_invoice", None) or _html_fallback(
    "New Invoice", "Template missing. Create templates/inventory/doc_edit.html"
)
_doc_new_quote = getattr(_docs, "doc_new_quote", None) or _html_fallback(
    "New Quotation", "Coming soon — wire views_docs.doc_new_quote to enable."
)
_doc_detail = getattr(_docs, "doc_detail", None) or _html_fallback("Document", "Detail page not implemented yet.")
_doc_download_pdf = getattr(_docs, "doc_download_pdf", None) or _stub("doc_download_pdf not implemented")
_doc_download_excel = getattr(_docs, "doc_download_excel", None) or _stub("doc_download_excel not implemented")
_doc_send_email = getattr(_docs, "doc_send_email", None) or _stub("doc_send_email not implemented")
_doc_send_whatsapp = getattr(_docs, "doc_send_whatsapp", None) or _stub("doc_send_whatsapp not implemented")


# ---------------------------------------------------------------------
# Scan-IN: direct to page
# ---------------------------------------------------------------------
def _scan_in_guarded(request, *args, **kwargs):
    return _scan_in_page_view(request, *args, **kwargs)


# ---------------------------------------------------------------------
# URL patterns
# ---------------------------------------------------------------------
urlpatterns = [
    # Login catch-alls
    re_path(r"^(?:.*/)?login/?$", _forward_to_root_login, name="inventory_login_catchall"),
    re_path(r"^(?:.*/)?accounts/login/?$", _forward_to_root_login, name="inventory_accounts_login_catchall"),
    path("", _home_redirect, name="home"),
    # Stock received (shared stock-receiving history, managers only)
    path("receiving/", _receiving.receiving_list, name="receiving_list"),
    path("receiving/<int:receipt_id>/", _receiving.receiving_detail,
         name="receiving_detail"),
    # Stock + dashboard (pages)
    path("list/", _need_biz(_shared_store_redirect("mixed_retail:products")(_stock_list_wrapper(_stock_list))), name="stock_list"),
    path("products/", _need_biz(_shared_store_redirect("mixed_retail:products")(_stock_list_wrapper(_stock_list))), name="product_list"),
    path("stock/", _need_biz(_shared_store_redirect("mixed_retail:products")(_stock_list_wrapper(_stock_list)))),
    path("list/all/", _need_biz(_stock_list_wrapper(_list_all_redirect)), name="stock_list_all"),
    path("stocks/", _redirect_to("inventory:stock_list")),
    # Generic dashboard (safe fallback for unrecognized verticals - NO redirects)
    path("generic-dashboard/", _need_biz(views.generic_dashboard), name="generic_dashboard"),
    path("dashboard-game/target/", _need_biz(__import__("inventory.views_game", fromlist=["set_target"]).set_target), name="game_set_target"),
    # Legacy inventory dashboard (not vertical-specific)
    path("dashboard/", _need_biz(_inventory_dashboard), name="inventory_dashboard"),
    path("dashboard", _redirect_to("inventory:inventory_dashboard"), name="dashboard"),
    path("dash/", _redirect_to("inventory:inventory_dashboard")),
    # Stock assignment (manager-only)
    path(
        "stock/assign/",
        _need_biz(
            getattr(
                _stock_assign, "assign_stock_owner", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="assign_stock_owner",
    ),
    path(
        "stock/bulk-assign/",
        _need_biz(
            getattr(
                _stock_assign, "bulk_assign_stock", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="bulk_assign_stock",
    ),
    path(
        "api/business-agents/",
        _need_biz(
            getattr(
                _stock_assign, "get_business_agents", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="api_business_agents",
    ),
    # Stock controls (manager-only: transfer, edit IMEI, archive, restore)
    path(
        "stock/<int:pk>/transfer/",
        _need_biz(
            getattr(
                _stock_controls, "transfer_stock", lambda r, pk: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="transfer_stock",
    ),
    path(
        "stock/<int:pk>/edit-imei/",
        _need_biz(
            getattr(_stock_controls, "edit_imei", lambda r, pk: JsonResponse({"error": "Not implemented"}, status=501))
        ),
        name="edit_imei",
    ),
    path(
        "stock/<int:pk>/archive/",
        _need_biz(
            getattr(
                _stock_controls, "archive_stock", lambda r, pk: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="archive_stock",
    ),
    path(
        "stock/<int:pk>/restore/",
        _need_biz(
            getattr(
                _stock_controls, "restore_stock", lambda r, pk: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="restore_stock",
    ),
    path(
        "stock/<int:pk>/edit-price/",
        _need_biz(
            getattr(
                _stock_controls, "edit_price", lambda r, pk: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="edit_price",
    ),
    # Stock CRUD operations (manager-only: edit and delete)
    path(
        "stock/<int:pk>/edit/",
        manager_required(_need_biz(_update_stock)),
        name="stock_edit",
    ),
    path(
        "stock/<int:pk>/delete/",
        manager_required(_need_biz(_delete_stock)),
        name="stock_delete",
    ),
    # Premium Archive Flow (4-step safety process)
    path(
        "archive/start/",
        _need_biz(
            getattr(
                _archive_views, "archive_flow_start", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="archive_flow_start",
    ),
    path(
        "archive/summary/",
        _need_biz(
            getattr(
                _archive_views, "archive_flow_summary", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="archive_flow_summary",
    ),
    path(
        "archive/confirm/",
        _need_biz(
            getattr(
                _archive_views, "archive_flow_confirm", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="archive_flow_confirm",
    ),
    path(
        "archive/execute/",
        _need_biz(
            getattr(
                _archive_views, "archive_flow_execute", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
            )
        ),
        name="archive_flow_execute",
    ),
    # Scanning — pages
    # Main scan-in: unified category selector (Phones/Laptops/Desktops) -> phone_scan_in or electronics flow
    path(
        "scan-in/",
        _need_biz(_shared_store_redirect("mixed_retail:stock_in")(
            getattr(_electronics_unified, "scan_in_unified", getattr(_phones_views, "phone_scan_in", _scan_in_page_view))
        )),
        name="scan_in",
    ),
    # Scan & Sell Landing: polished 3-card category chooser (Phones / Laptops / Desktops)
    path("sell-landing/", _scan_sell_landing, name="scan_sell_landing"),  # category chooser: phone, laptop, desktop wizards
    # Scan & Sell: unified category selector; scan-sell and scan-sold both use unified view
    path(
        "scan-sell/",
        _need_biz(_shared_store_redirect("mixed_retail:sell")(_legacy_sell_page(
            getattr(_electronics_unified, "scan_sell_unified", _scan_sold_page_view)
        ))),
        name="scan_sell",
    ),
    path(
        "scan-sold/",
        _need_biz(_shared_store_redirect("mixed_retail:sell")(_legacy_sell_page(
            getattr(_electronics_unified, "scan_sell_unified", _scan_sold_page_view)
        ))),
        name="scan_sold",
    ),
    # NEW — Quick Sell page (no post-sale probe)
    path("sell/quick/", _need_biz(_shared_store_redirect("mixed_retail:sell")(_legacy_sell_page(_sell_quick_page))), name="sell_quick"),
    # NEW — direct Sell submit endpoint (business-wide; prefers local view)
    path("scan-sold/submit/", _need_biz(_scan_sold_submit_view), name="scan_sold_submit"),
    path("api/scan-sold/submit/", _need_biz(_scan_sold_submit_view), name="api_scan_sold_submit"),
]

# Vertical dashboards are now included directly in cc/urls.py at the root level
# to ensure the namespace is properly registered

# -------------------- JSON APIs (NO require_business wrapper) --------------------
# Fast Sell API (universal for all verticals)
try:
    from . import api_fast_sell as _fast_sell_api
except Exception:
    _fast_sell_api = SimpleNamespace()

# Barcode lookup API (instant scan-to-sell)
try:
    from . import api_barcode_lookup as _barcode_api
except Exception:
    _barcode_api = SimpleNamespace()

urlpatterns += [
    path(
        "api/fast-sell/lookup/",
        _need_biz(getattr(_fast_sell_api, "fast_sell_lookup", _stub("fast_sell_lookup not found"))),
        name="api_fast_sell_lookup",
    ),
    path(
        "api/fast-sell/sell/",
        _need_biz(getattr(_fast_sell_api, "fast_sell_sell", _stub("fast_sell_sell not found"))),
        name="api_fast_sell_sell",
    ),
    path(
        "api/fast-sell/kpis/",
        _need_biz(getattr(_fast_sell_api, "fast_sell_kpis", _stub("fast_sell_kpis not found"))),
        name="api_fast_sell_kpis",
    ),
    # Barcode lookup & quick create (for instant scan-to-sell)
    path(
        "api/barcode/lookup/",
        _need_biz(getattr(_barcode_api, "barcode_lookup_api", _stub("barcode_lookup_api not found"))),
        name="api_barcode_lookup",
    ),
    path(
        "api/barcode/quick-create/",
        _need_biz(getattr(_barcode_api, "barcode_quick_create_api", _stub("barcode_quick_create_api not found"))),
        name="api_barcode_quick_create",
    ),
]

urlpatterns += [
    path("api/scan-in/", _scan_in_api, name="api_scan_in"),
    path("api/scan-sold/", _scan_sold_api, name="api_scan_sold"),
    path("api/stock-status/", _api_stock_status_view, name="api_stock_status"),
    path("api/stock_status/", _api_stock_status_view),
    path("api/mark-sold/", _mark_sold_view, name="api_mark_sold"),
    path("api/backfill-sale/", _backfill_sale_view, name="api_backfill_sale"),
    path("api/backfill_sale/", _backfill_sale_view),
    path("api/stock-list/", _api_stock_list_view, name="api_stock_list"),
    path("api/stock_list/", _api_stock_list_view),
    # Phone catalog API endpoints (Brand → Model filtering)
    path("api/phone-brands/", _phone_brands_api, name="api_phone_brands"),
    path("api/phone-models/", _phone_models_api, name="api_phone_models"),
    path("api/phone-models/add/", _phones_views.api_phone_model_add, name="api_phone_model_add"),
    path("api/phone-cost-by-imei/", _phone_cost_by_imei_api, name="api_phone_cost_by_imei"),
    # IMEI lookup endpoint for smart scanner
    path("api/imei-lookup/", _api_imei_lookup, name="api_imei_lookup"),
]

# --- NEW: Manager-only stock edit/delete (IN_STOCK only; JSON) ---
urlpatterns += [
    path(
        "api/stock/<int:pk>/update-instock/",
        manager_required(_need_biz(_api_stock_update_instock)),
        name="api_stock_update_instock",
    ),
    # convenience aliases pointing to same handler (accepts imei and/or selling_price)
    path("api/stock/<int:pk>/price/", manager_required(_need_biz(_api_stock_update_instock))),
    path("api/stock/<int:pk>/imei/", manager_required(_need_biz(_api_stock_update_instock))),
    path("api/stock/<int:pk>/delete/", manager_required(_need_biz(_api_stock_delete)), name="api_stock_delete"),
    # PHASE 4: Price editing (manager-only, audited)
    path(
        "api/stock/<int:item_id>/edit-prices/",
        manager_required(
            _need_biz(getattr(views_price_edit, "edit_stock_prices", _stub("edit_stock_prices not found")))
        ),
        name="api_edit_stock_prices",
    ),
]

# Orders — pages + APIs
urlpatterns += [
    path("place-order/", manager_required(_need_biz(_place_order_page)), name="place_order_page"),
    path("orders/new/", manager_required(_need_biz(_place_order_page)), name="place_order"),
    path("orders/", manager_required(_need_biz(_orders_list_view)), name="orders_list"),
    path("orders/<int:po_id>/invoice/", manager_required(_need_biz(_po_invoice)), name="po_invoice"),
    path("orders/<int:po_id>/download/", manager_required(_need_biz(_po_invoice)), name="po_invoice_download"),
    path("api/orders/", manager_required(_need_biz(_orders_list_api)), name="orders_list_api"),
    path("api/place-order/", manager_required(_need_biz(_api_place_order)), name="api_place_order"),
    path("api/order-price/<int:product_id>/", manager_required(_need_biz(_api_order_price)), name="api_order_price"),
    path(
        "api/product/update-price/<int:product_id>/",
        manager_required(_need_biz(_api_product_update_price)),
        name="api_product_update_price",
    ),
    path(
        "api/product/update_price/<int:product_id>/",
        RedirectView.as_view(pattern_name="inventory:api_product_update_price", permanent=False),
    ),
    path("api/stock-models/", manager_required(_need_biz(_api_stock_models)), name="api_stock_models"),
]

# ---- JSON Product Create API ----
urlpatterns += [
    path("api/product/create/", manager_required(_need_biz(_api_product_create)), name="api_product_create"),
]

# ---------------------------- Docs URLs ----------------------------
urlpatterns += [
    path("docs/", _need_biz(_docs_home_view), name="docs_home"),
    path("docs/new/invoice/", manager_required(_need_biz(_doc_new_invoice)), name="doc_new_invoice"),
    path("docs/new/quote/", manager_required(_need_biz(_doc_new_quote)), name="doc_new_quote"),
    path("docs/<int:pk>/", _need_biz(_doc_detail), name="doc_detail"),
    path("docs/<int:pk>/download/pdf/", manager_required(_need_biz(_doc_download_pdf)), name="doc_download_pdf"),
    path("docs/<int:pk>/download/xlsx/", manager_required(_need_biz(_doc_download_excel)), name="doc_download_excel"),
    path("docs/<int:pk>/send/email/", manager_required(_need_biz(_doc_send_email)), name="doc_send_email"),
    path("docs/<int:pk>/send/whatsapp/", manager_required(_need_biz(_doc_send_whatsapp)), name="doc_send_whatsapp"),
]

# ---------------------------- Dashboard/API routes ----------------------------
urlpatterns += [
    path("api/predictions/", _need_biz(_predictions_view), name="predictions_summary"),
    path("api/alerts/", _need_biz(_alerts_view), name="api_alerts"),
    path("api/cash/", _need_biz(_cash_overview_view), name="api_cash_overview"),
    path("api/sales-trend/", _need_biz(_sales_trend_view), name="api_sales_trend"),
    path("api/top-models/", _need_biz(_top_models_view), name="api_top_models"),
    path("api/value-trend/", _need_biz(_value_trend_view), name="api_value_trend"),
    path("api/profit-bar/", _need_biz(_profit_bar_view), name="api_profit_bar"),
    path("api/agent-trend/", _need_biz(_agent_trend_view), name="api_agent_trend"),
    path("api/restock-heatmap/", _need_biz(_restock_heatmap), name="restock_heatmap_api"),
    path("api/wallet-summary/", _need_biz(_wallet_summary), name="api_wallet_summary"),
    path("api/wallet-txn/", _need_biz(_wallet_add_txn), name="api_wallet_add_txn"),
    # AFTER – APIs return JSON even if no active business.
    path("api/time-checkin/", _ensure_response(_time_checkin_view), name="api_time_checkin"),
    path("api/geo-ping/", _geo_ping_view, name="api_geo_ping"),
    path("api/timeclock/bootstrap/", _need_biz(_timeclock_bootstrap_view), name="api_timeclock_bootstrap"),
    path("api/timeclock/event/", _need_biz(_timeclock_event_view), name="api_timeclock_event"),
    path("api/task-submit/", _need_biz(_api_task_submit), name="api_task_submit"),
    path("api/task-status/", _need_biz(_api_task_status), name="api_task_status"),
    path("api/audit-verify/", _need_biz(_api_audit_verify), name="api_audit_verify"),
    path("api/summary/", _need_biz(_inventory_summary_view), name="inventory_api_summary"),
    # ✅ Prefer api_views.api_time_logs; keep legacy name too
    path("api/time-logs/", _ensure_response(_api_time_logs_view), name="time_logs_api"),
    path("api/time-logs/", _ensure_response(_api_time_logs_view), name="api_time_logs"),  # reverse alias
    path("api/time-logs/export/", _need_biz(_ensure_response(_time_logs_export_csv)), name="time_logs_export_csv"),
    path("api/time-attendance/", _need_biz(_ensure_response(_time_attendance_action)), name="time_attendance_action"),
]

# ---------------------------------------------------------------------
# Time pages — execute once if a factory leaks; render template fallback
# ---------------------------------------------------------------------
urlpatterns += [
    path("time/check-in/", _need_biz(_ensure_response(_time_checkin_page)), name="time_checkin"),
    path("time/logs/", _need_biz(_ensure_response(_time_logs_page)), name="time_logs"),
    path("time/logs/<int:log_id>/correct/", _need_biz(_ensure_response(_time_log_correct)), name="time_log_correct"),
    path("time/logs/missed-clockout/", _need_biz(_ensure_response(_time_missed_clockout)), name="time_missed_clockout"),
    path("time/my/", _need_biz(_ensure_response(_my_time_logs_page)), name="my_time_logs"),
    path("time/auto/", _need_biz(_time_auto_views.time_auto), name="time_auto"),
    path("time/stores/", _need_biz(_time_auto_views.time_store_setup), name="time_store_setup"),
    path("time/report/", _need_biz(_time_report_views.time_report), name="time_report"),
    path("time/report/save-again/", _need_biz(_time_report_views.time_month_again), name="time_month_again"),
    path("time/reviews/", _need_biz(_time_report_views.time_reviews), name="time_reviews"),
    path("time/policy/", _need_biz(_time_report_views.time_policy), name="time_policy"),
    path("timelogs/", _redirect_to("inventory:time_logs"), name="timelogs_short"),
    path("time/log/", _redirect_to("inventory:time_logs")),
]

# ---------------------------------------------------------------------
# Manager Work Monitor (page stays manager-only; API is business-member)
# ---------------------------------------------------------------------
urlpatterns += [
    path("time/overview/", manager_required(_need_biz(_mgr_time_overview_page)), name="manager_time_overview"),
    path("api/time-overview/", _need_biz(_ensure_response(_mgr_time_overview_api)), name="manager_time_overview_api"),
]

# ---------------------------------------------------------------------
# Product creator — PAGE (ADMIN/MANAGER)
# ---------------------------------------------------------------------
urlpatterns += [
    path("products/new/", manager_required(_need_biz(product_new_entry_view)), name="product_new_entry"),
    path("merch/products/new/", manager_required(_need_biz(product_new_entry_view)), name="merch_product_create"),
    path("products/new/generic/", _redirect_to("inventory:product_new_entry"), name="product_create"),
    path("product/new/", _redirect_to("inventory:product_new_entry"), name="product_create_short"),
    # Product creation - NOW POINTS TO WIZARDS WHERE AVAILABLE
    path(
        "phones/products/new/",
        manager_required(
            _need_biz(_wizard_views.phones_wizard)
        ),
        name="product_create_phones",
    ),
    # Laptop management (for phones/electronics businesses)
    path(
        "laptops/stock-in/",
        manager_required(
            _need_biz(
                getattr(
                    _laptop_views, "laptop_stock_in", lambda r: JsonResponse({"error": "Not implemented"}, status=501)
                )
            )
        ),
        name="laptop_stock_in",
    ),
    path(
        "laptops/sell/",
        _need_biz(
            getattr(_laptop_views, "laptop_sell", lambda r: JsonResponse({"error": "Not implemented"}, status=501))
        ),
        name="laptop_sell",
    ),
    path(
        "laptops/products/",
        manager_required(
            _need_biz(
                getattr(
                    _laptop_views,
                    "laptop_products_list",
                    lambda r: JsonResponse({"error": "Not implemented"}, status=501),
                )
            )
        ),
        name="laptop_products_list",
    ),
    path(
        "pharmacy/products/new/",
        manager_required(
            _need_biz(_wizard_views.pharmacy_wizard)
        ),
        name="product_create_pharmacy",
    ),
    path(
        "liquor/products/new/",
        manager_required(
            _need_biz(_wizard_views.liquor_wizard)
        ),
        name="product_create_liquor",
    ),
    path(
        "grocery/products/new/",
        manager_required(_need_biz(_product_create_for_mode_factory("grocery"))),
        name="product_create_grocery",
    ),
    path(
        "clothing/products/new/",
        manager_required(
            _need_biz(_wizard_views.clothing_wizard)
        ),
        name="product_create_clothing",
    ),
    # v2 merch router — left undecorated to avoid auth/guard loops
    path("merch/products/new/v2/", prodv2.product_create_v2_router, name="merch_product_new"),
    path("merch/products/new/v2/<str:category>/", prodv2.product_create_v2_router, name="merch_product_new_v2_cat"),
    # Direct v2 edit/delete
    path("merch/products/<int:pk>/edit/", manager_required(_need_biz(prodv2.product_edit_v2)), name="product_edit_v2"),
    path(
        "merch/products/<int:pk>/delete/",
        manager_required(_need_biz(prodv2.product_delete_v2)),
        name="product_delete_v2",
    ),
    # clothing v2 (explicit)
    path(
        "clothing/products/new/v2/",
        manager_required(_need_biz(prodv2.product_create_clothing_v2)),
        name="clothing_product_new_v2",
    ),
    path(
        "clothing/products/<int:pk>/edit/",
        manager_required(_need_biz(prodv2.product_edit_clothing_v2)),
        name="clothing_product_edit_v2",
    ),
    # liquor v2 (explicit) - NOW POINTS TO WIZARD
    path(
        "liquor/products/new/v2/",
        manager_required(_need_biz(_wizard_views.liquor_wizard)),
        name="liquor_product_new_v2",
    ),
    path(
        "liquor/products/<int:pk>/edit/v2/",
        manager_required(_need_biz(prodv2.product_edit_liquor_v2)),
        name="liquor_product_edit_v2",
    ),
    # Classic form fallback (for users who prefer the old form)
    path(
        "liquor/products/new/v2/classic/",
        manager_required(_need_biz(prodv2.product_create_liquor_v2)),
        name="liquor_product_new_v2_classic",
    ),
]

# Manager Locations + Alerts pages
urlpatterns += [
    path("locations/", manager_required(_need_biz(_locations_view)), name="locations"),
    path("alerts/", _need_biz(_alerts_page), name="alerts_feed"),
    path("capture-gps/", manager_required(_need_biz(_capture_gps)), name="capture_gps"),
]

# ---------------------------------------------------------------------
# PHONES Products Catalog (PHONES vertical only)
# ---------------------------------------------------------------------
try:
    from . import views_phone_products as _phone_prods
except Exception:
    _phone_prods = SimpleNamespace()

try:
    from . import views_phone_sale_wizard as _phone_wizard
except Exception:
    _phone_wizard = SimpleNamespace()

try:
    from . import views_electronics_stock_list as _electronics_stock_list_mod
except Exception:
    _electronics_stock_list_mod = SimpleNamespace()

try:
    from . import views_phone_sale_wizard_v2 as _phone_wizard_v2
except Exception:
    _phone_wizard_v2 = SimpleNamespace()

try:
    from . import views_electronics_sale_wizard as _electronics_wizard
except Exception:
    _electronics_wizard = SimpleNamespace()

def _phone_pos_view(request, *a, **k):
    from inventory.views_phone_pos import phone_pos

    return phone_pos(request, *a, **k)


urlpatterns += [
    # Phone products management - Use brand-first UI (add_phone_products)
    path(
        "phone-products/",
        manager_required(
            _need_biz(getattr(_phone_products_views, "add_phone_products", _stub("add_phone_products not found")))
        ),
        name="phone_products",
    ),
    path(
        "phone-products/new/",
        manager_required(
            _need_biz(
                getattr(
                    _phone_prods,
                    "phone_product_wizard",
                    getattr(_phone_products_views, "add_phone_products", _stub("add_phone_products not found")),
                )
            )
        ),
        name="phone_product_create",
    ),
    path(
        "phone-products/wizard/",
        manager_required(
            _need_biz(
                getattr(
                    _phone_prods,
                    "phone_product_wizard",
                    getattr(_phone_products_views, "add_phone_products", _stub("add_phone_products not found")),
                )
            )
        ),
        name="phone_product_wizard",
    ),
    path(
        "phone-products/<int:product_id>/edit/",
        # Products are edited inline (prices) on the products page; there is no separate edit view
        manager_required(_need_biz(lambda request, product_id: redirect("inventory:phone_products"))),
        name="phone_product_edit",
    ),
    path(
        "phone-products/<int:product_id>/delete/",
        manager_required(
            # same as "remove": soft delete (is_active=False), history kept (was a 501 stub)
            _need_biz(getattr(_phone_prods, "remove_phone_product", _stub("remove_phone_product not found")))
        ),
        name="phone_product_delete",
    ),
    path(
        "phone-products/<int:product_id>/remove/",
        manager_required(
            _need_biz(getattr(_phone_prods, "remove_phone_product", _stub("remove_phone_product not found")))
        ),
        name="phone_product_remove",
    ),
    path(
        "phone-products/<int:product_id>/update-prices/",
        # JSON API called by the products page: the view checks the manager role itself
        # and answers {"ok": false, "error": ...} with 403 (an HTML 403 would break the page's fetch)
        _need_biz(
            getattr(_phone_prods, "update_phone_product_prices", _stub("update_phone_product_prices not found"))
        ),
        name="phone_product_update_prices",
    ),
    path(
        "api/phone-products/models/",
        _need_biz(getattr(_phone_prods, "phone_products_api_models", _stub("phone_products_api_models not found"))),
        name="api_phone_products_models",
    ),
    # Laptop/Desktop products (Electronics expansion)
    path(
        "laptop-products/",
        manager_required(
            _need_biz(getattr(_phone_prods, "add_laptop_products", _stub("add_laptop_products not found")))
        ),
        name="laptop_products",
    ),
    path(
        "desktop-products/",
        manager_required(
            _need_biz(getattr(_phone_prods, "add_desktop_products", _stub("add_desktop_products not found")))
        ),
        name="desktop_products",
    ),
    path(
        "electronics/stock-in/",
        manager_required(
            _need_biz(getattr(_phone_prods, "electronics_stock_in", _stub("electronics_stock_in not found")))
        ),
        name="electronics_stock_in",
    ),
    path(
        "electronics/sell/",
        _need_biz(getattr(_phone_prods, "electronics_sell", _stub("electronics_sell not found"))),
        name="electronics_sell",
    ),
    # Electronics (laptops/desktops) stock list with category switcher
    path(
        "electronics/stock/",
        _need_biz(
            getattr(
                _electronics_stock_list_mod,
                "electronics_stock_list",
                _stub("electronics_stock_list not found"),
            )
        ),
        name="electronics_stock_list",
    ),
    # Phones: one-screen sell with stock in view, scanner and split payment
    path("phones/sell/", _need_biz(_phone_pos_view), name="phone_pos"),
    # Gamified phone sale wizard (original 5-step)
    path(
        "phone-sale-wizard/",
        _need_biz(getattr(_phone_wizard, "phone_sale_wizard", _stub("phone_sale_wizard not found"))),
        name="phone_sale_wizard",
    ),
    path(
        "phone-sale-wizard/reset/",
        _need_biz(getattr(_phone_wizard, "phone_sale_wizard_reset", _stub("phone_sale_wizard_reset not found"))),
        name="phone_sale_wizard_reset",
    ),
    path(
        "phone-sale-wizard/start-over/",
        _need_biz(getattr(_phone_wizard, "phone_sale_wizard_start_over", _stub("phone_sale_wizard_start_over not found"))),
        name="phone_sale_wizard_start_over",
    ),
    # NEW: Simplified 3-step wizard (IMEI → Price → Payment)
    path(
        "sell-phone/",
        _need_biz(getattr(_phone_wizard_v2, "phone_sale_wizard_v2", _stub("phone_sale_wizard_v2 not found"))),
        name="phone_sale_wizard_v2",
    ),
    path(
        "sell-phone/reset/",
        _need_biz(
            getattr(_phone_wizard_v2, "phone_sale_wizard_v2_reset", _stub("phone_sale_wizard_v2_reset not found"))
        ),
        name="phone_sale_wizard_v2_reset",
    ),
    # Gamified 5-step Laptop Sale Wizard
    path(
        "laptop-sale-wizard/",
        _need_biz(getattr(_electronics_wizard, "laptop_sale_wizard", _stub("laptop_sale_wizard not found"))),
        name="laptop_sale_wizard",
    ),
    path(
        "laptop-sale-wizard/reset/",
        _need_biz(getattr(_electronics_wizard, "laptop_sale_wizard_reset", _stub("laptop_sale_wizard_reset not found"))),
        name="laptop_sale_wizard_reset",
    ),
    # Gamified 5-step Desktop Sale Wizard
    path(
        "desktop-sale-wizard/",
        _need_biz(getattr(_electronics_wizard, "desktop_sale_wizard", _stub("desktop_sale_wizard not found"))),
        name="desktop_sale_wizard",
    ),
    path(
        "desktop-sale-wizard/reset/",
        _need_biz(
            getattr(_electronics_wizard, "desktop_sale_wizard_reset", _stub("desktop_sale_wizard_reset not found"))
        ),
        name="desktop_sale_wizard_reset",
    ),
]

# ---------------------------------------------------------------------
# PHONES Gamified Scan-In/Sell (brand card UI)
# (_phones_views already imported at top)
# ---------------------------------------------------------------------

urlpatterns += [
    # Gamified scan-in/sell pages
    path(
        "phones/scan-in/",
        _need_biz(getattr(_phones_views, "phone_scan_in", _stub("phone_scan_in not found"))),
        name="phone_scan_in",
    ),
    path(
        "phones/scan-sell/",
        _need_biz(getattr(_phones_views, "phone_scan_sell", _stub("phone_scan_sell not found"))),
        name="phone_scan_sell",
    ),
    # Intelligent IMEI picker API
    path(
        "phones/available-imeis/<int:product_id>/",
        login_required(getattr(_phones_views, "phone_available_imeis", _stub("phone_available_imeis not found"))),
        name="phones_available_imeis",
    ),
]

# Suspicious prices manager tool
try:
    from . import views_suspicious_prices as _suspicious_prices
except Exception:
    _suspicious_prices = SimpleNamespace()

urlpatterns += [
    path(
        "phones/suspicious-prices/",
        manager_required(
            _need_biz(
                getattr(_suspicious_prices, "phones_suspicious_prices", _stub("phones_suspicious_prices not found"))
            )
        ),
        name="phones_suspicious_prices",
    ),
    path(
        "api/phones/suspicious-prices/<int:item_id>/fix/",
        manager_required(
            _need_biz(getattr(_suspicious_prices, "fix_suspicious_price", _stub("fix_suspicious_price not found")))
        ),
        name="api_fix_suspicious_price",
    ),
]

# ---------------------------------------------------------------------
# Agent Performance (manager-only view for agent metrics)
# ---------------------------------------------------------------------
try:
    from .views_agent_performance import agent_performance as _agent_performance_view
except Exception:

    def _agent_performance_view(request, agent_id):
        return HttpResponse("Agent performance view not available", status=501)


# Commission settings (manager-only)
try:
    from sales.views_commission import commission_settings, commission_settings_json

    _commission_settings_view = commission_settings
    _commission_settings_json_view = commission_settings_json
except Exception:

    def _commission_settings_view(request):
        return HttpResponse("Commission settings not available", status=501)

    def _commission_settings_json_view(request):
        return JsonResponse({"error": "Not available"}, status=501)


# Sales trend (unified across verticals)
try:
    from .views_sales_trend import sales_trend_json, sales_trend_test_page

    _sales_trend_json_view = sales_trend_json
    _sales_trend_test_view = sales_trend_test_page
except Exception:

    def _sales_trend_json_view(request):
        return JsonResponse({"labels": [], "quantities": [], "revenue": []}, status=501)

    def _sales_trend_test_view(request):
        return HttpResponse("Sales trend test not available", status=501)


urlpatterns += [
    path("agents/<int:agent_id>/", _need_biz(_agent_performance_view), name="agent_performance"),
    path("settings/commission/", _need_biz(_commission_settings_view), name="commission_settings"),
    path("api/commission-settings/", _need_biz(_commission_settings_json_view), name="commission_settings_json"),
    path("api/sales-trend/", _need_biz(_sales_trend_json_view), name="sales_trend_json"),
    path("test/sales-trend/", _need_biz(_sales_trend_test_view), name="sales_trend_test"),
]

# Analytics async JSON endpoints (optimized with caching)
try:
    from .views_analytics_async import (
        analytics_kpis_json,
        analytics_charts_json,
        analytics_stock_overview_json,
        analytics_health_check,
    )

    _analytics_kpis_json = analytics_kpis_json
    _analytics_charts_json = analytics_charts_json
    _analytics_stock_json = analytics_stock_overview_json
    _analytics_health = analytics_health_check
except Exception:

    def _analytics_kpis_json(request):
        return JsonResponse({"error": "Not available"}, status=501)

    def _analytics_charts_json(request):
        return JsonResponse({"error": "Not available"}, status=501)

    def _analytics_stock_json(request):
        return JsonResponse({"error": "Not available"}, status=501)

    def _analytics_health(request):
        return JsonResponse({"error": "Not available"}, status=501)


urlpatterns += [
    path("api/analytics/kpis/", _need_biz(_analytics_kpis_json), name="analytics_kpis_json"),
    path("api/analytics/charts/", _need_biz(_analytics_charts_json), name="analytics_charts_json"),
    path("api/analytics/stock/", _need_biz(_analytics_stock_json), name="analytics_stock_json"),
    path("api/analytics/health/", _need_biz(_analytics_health), name="analytics_health"),
]

# Stock Overview Cross-Vertical endpoint
try:
    from .views_analytics import api_stock_overview_cross_vertical

    _stock_overview_cross_vertical = api_stock_overview_cross_vertical
except Exception:

    def _stock_overview_cross_vertical(request):
        return JsonResponse({"ok": False, "error": "Not available"}, status=501)


urlpatterns += [
    path(
        "analytics/stock-overview-cross-vertical.json",
        _need_biz(_stock_overview_cross_vertical),
        name="analytics_stock_overview_cross_vertical",
    ),
]

# Alerts/Notifications system
try:
    from .views_alerts import (
        alerts_list_json,
        alert_mark_read,
        alert_dismiss,
        alerts_mark_all_read,
        alerts_page,
    )

    _alerts_list = alerts_list_json
    _alert_mark_read = alert_mark_read
    _alert_dismiss = alert_dismiss
    _alerts_mark_all = alerts_mark_all_read
    _alerts_page = alerts_page
except Exception:

    def _alerts_list(request):
        return JsonResponse({"alerts": [], "unread_count": 0}, status=501)

    def _alert_mark_read(request, alert_id):
        return JsonResponse({"error": "Not available"}, status=501)

    def _alert_dismiss(request, alert_id):
        return JsonResponse({"error": "Not available"}, status=501)

    def _alerts_mark_all(request):
        return JsonResponse({"error": "Not available"}, status=501)

    def _alerts_page(request):
        return HttpResponse("Alerts not available", status=501)


urlpatterns += [
    path("alerts/", _need_biz(_alerts_page), name="alerts"),
    path("api/alerts/", _need_biz(_alerts_list), name="alerts_list_json"),
    path("api/alerts/<int:alert_id>/read/", _need_biz(_alert_mark_read), name="alert_mark_read"),
    path("api/alerts/<int:alert_id>/dismiss/", _need_biz(_alert_dismiss), name="alert_dismiss"),
    path("api/alerts/mark-all-read/", _need_biz(_alerts_mark_all), name="alerts_mark_all_read"),
]

# ---------------------------------------------------------------------
# REMOVED: Duplicate verticals namespace registration (2026-02-08)
# The verticals namespace is already registered in cc/urls.py at /verticals/
# Having it here at /inventory/verticals/ with the same namespace name "verticals"
# caused Django's URL resolver to behave unpredictably during template rendering.
# Legacy path /inventory/verticals/ is handled by inventory.urls_verticals namespace.
# ---------------------------------------------------------------------

# Import new liquor wizard views (clean 2-step flow with Django forms)
try:
    from . import views_liquor_wizard as _liquor_wizard
except Exception:
    _liquor_wizard = None

# Gamified Add-Product Wizards
urlpatterns += [
    # Liquor product setup and stock-in moved to the unified liquor views
    # (inventory/views_liquor_v3.py). Old URLs redirect so no screen can
    # bypass the category unit rules.
    path("wizard/liquor/", RedirectView.as_view(pattern_name="liquor:v3_product_new"), name="liquor_wizard"),
    path("wizard/liquor/", RedirectView.as_view(pattern_name="liquor:v3_product_new"), name="liquor_wizard_step1"),
    path("wizard/liquor/step2/", RedirectView.as_view(pattern_name="liquor:v3_product_new"), name="liquor_wizard_step2"),
    path(
        "liquor/catalog/<str:category>/",
        manager_required(_need_biz(_liquor_wizard.liquor_catalog if _liquor_wizard else lambda r, category: JsonResponse({"error": "Not implemented"}, status=501))),
        name="liquor_catalog"
    ),
    path("liquor/stock-in/<int:product_id>/", lambda r, product_id: redirect(reverse("liquor:v3_stock_in") + f"?product={product_id}"), name="liquor_stock_in"),
    path("liquor/stock-in/<int:product_id>/submit/", lambda r, product_id: redirect(reverse("liquor:v3_stock_in") + f"?product={product_id}"), name="liquor_stock_in_submit"),
    # Other wizards
    path("wizard/phones/", manager_required(_need_biz(_wizard_views.phones_wizard)), name="phones_wizard"),
    path("wizard/pharmacy/", manager_required(_need_biz(_wizard_views.pharmacy_wizard)), name="pharmacy_wizard"),
    path("wizard/clothing/", manager_required(_need_biz(_wizard_views.clothing_wizard)), name="clothing_wizard"),
    # Wizard submission endpoints - Direct imports (no fallback stubs)
    path(
        "wizard/liquor/submit/",
        RedirectView.as_view(pattern_name="liquor:v3_product_new"),
        name="liquor_wizard_submit",
    ),
    path(
        "wizard/phones/submit/",
        manager_required(_need_biz(_wizard_views.phones_wizard_submit)),
        name="phones_wizard_submit",
    ),
    path(
        "wizard/pharmacy/submit/",
        manager_required(_need_biz(_wizard_views.pharmacy_wizard_submit)),
        name="pharmacy_wizard_submit",
    ),
    path(
        "wizard/clothing/submit/",
        manager_required(_need_biz(_wizard_views.clothing_wizard_submit)),
        name="clothing_wizard_submit",
    ),
    path(
        "check-barcode-duplicate/",
        _need_biz(_wizard_views.check_barcode_duplicate),
        name="check_barcode_duplicate",
    ),
]

# ======================================================================================
# MARKETPLACE ROUTES (Public + Manager)
# ======================================================================================
try:
    from . import views_marketplace
    
    # Public routes (no login required)
    urlpatterns += [
        path("marketplace/", views_marketplace.marketplace_public, name="marketplace_public"),
        path("public/<slug:business_slug>/", views_marketplace.business_public_page, name="business_public_page"),
        path("marketplace/enquiry/<int:listing_id>/", views_marketplace.submit_enquiry, name="submit_enquiry"),
        path("marketplace/contact/<int:listing_id>/<str:kind>/", views_marketplace.track_listing_contact, name="marketplace_contact_click"),
    ]
    
    # Manager routes (login + business required)
    urlpatterns += [
        path("marketplace/manage/", manager_required(_need_biz(views_marketplace.manage_listings)), name="manage_listings"),
        path("marketplace/storefront/", manager_required(_need_biz(views_marketplace.storefront_settings)), name="marketplace_storefront_settings"),
        path("marketplace/orders/", manager_required(_need_biz(views_marketplace.marketplace_orders)), name="marketplace_orders"),
        path("marketplace/create/", manager_required(_need_biz(views_marketplace.create_listing)), name="create_listing"),
        path("marketplace/edit/<int:listing_id>/", manager_required(_need_biz(views_marketplace.edit_listing)), name="edit_listing"),
        path("marketplace/media-diagnostics/<int:listing_id>/", views_marketplace.marketplace_media_diagnostics, name="marketplace_media_diagnostics"),
        path("marketplace/delete/<int:listing_id>/", manager_required(_need_biz(views_marketplace.delete_listing)), name="delete_listing"),
        path("marketplace/toggle-status/<int:listing_id>/", manager_required(_need_biz(views_marketplace.toggle_listing_status)), name="marketplace_toggle_status"),
        path("marketplace/image/upload/<int:listing_id>/", manager_required(_need_biz(views_marketplace.upload_listing_image)), name="marketplace_upload_image"),
        path("marketplace/enquiries/", manager_required(_need_biz(views_marketplace.view_enquiries)), name="view_enquiries"),
        path("marketplace/enquiry/<int:enquiry_id>/read/", manager_required(_need_biz(views_marketplace.mark_enquiry_read)), name="mark_enquiry_read"),
        path("marketplace/leads/", manager_required(_need_biz(views_marketplace.marketplace_leads)), name="marketplace_leads"),
        path("marketplace/leads/<int:lead_id>/update/", manager_required(_need_biz(views_marketplace.update_marketplace_lead)), name="marketplace_lead_update"),
    ]
except ImportError:
    pass  # Marketplace views not available

# ======================================================================================
# URL COMPATIBILITY ALIASES (SSOT)
# Import compatibility URL patterns from cc.urls_compat to ensure consistent naming
# across all URLConfs. This allows tests using reverse('stock'), reverse('sell'), etc.
# to work correctly when inventory URLConf is loaded.
# ======================================================================================
try:
    from cc.urls_compat import get_compat_urlpatterns
    urlpatterns += get_compat_urlpatterns()
except ImportError:
    pass  # If cc.urls_compat not available, skip (shouldn't happen in normal operation)

# ---------------------------------------------------------------------
# Phones: dealer credit (give phones now, get paid later)
# ---------------------------------------------------------------------
from . import views_phone_credit as _phone_credit  # noqa: E402

urlpatterns += [
    path("phones/credit/", _phone_credit.credit_home, name="phone_credit"),
    path("phones/credit/new/", _phone_credit.credit_new, name="phone_credit_new"),
    path("phones/credit/stock/", _phone_credit.stock_search, name="phone_credit_stock"),
    path("phones/credit/<int:credit_id>/", _phone_credit.credit_detail, name="phone_credit_detail"),
    path("phones/credit/<int:credit_id>/pay/", _phone_credit.credit_pay, name="phone_credit_pay"),
    path("phones/credit/payment/<int:payment_id>/undo/", _phone_credit.payment_reverse, name="phone_credit_payment_undo"),
]
