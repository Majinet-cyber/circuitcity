# core/urls_app_router.py
"""
App router URL configuration for shared application routes.
This module provides routes under the /app/ prefix for cross-vertical features.
"""
from django.urls import path

# Import analytics views
from inventory import views_analytics

app_name = "app_router"

from inventory import views_router

urlpatterns = [
    # Business-aware shortcuts: each reads the active business's vertical and
    # redirects to that vertical's own page (so /app/sell/ never sends a
    # clothing shop to the phones sell screen). Listed before the compat
    # aliases so these names win in reverse().
    path("home/", views_router.app_home, name="home"),
    path("scan/", views_router.app_scan, name="scan"),
    path("sell/", views_router.app_sell, name="sell"),
    path("stock/", views_router.app_stock, name="stock"),
    path("wallet/", views_router.app_wallet, name="wallet"),
    path("sim/", views_router.app_sim, name="sim"),
    path("analytics/", views_analytics.analytics_dashboard, name="analytics"),
    # Analytics API endpoints
    path("analytics/api/kpis/", views_analytics.api_kpis, name="analytics_api_kpis"),
    path("analytics/api/sales_trend/", views_analytics.api_sales_trend, name="analytics_api_sales_trend"),
    path("analytics/api/profit_trend/", views_analytics.api_profit_trend, name="analytics_api_profit_trend"),
    path("analytics/api/payment_mix/", views_analytics.api_payment_mix, name="analytics_api_payment_mix"),
    path("analytics/api/top_products/", views_analytics.api_top_products, name="analytics_api_top_products"),
    path("analytics/api/top_agents/", views_analytics.api_top_agents, name="analytics_api_top_agents"),
    path("analytics/api/stock_overview/", views_analytics.api_stock_overview, name="analytics_api_stock_overview"),
    path("analytics/api/cost_breakdown/", views_analytics.api_cost_breakdown, name="analytics_api_cost_breakdown"),
    path("analytics/api/alerts/", views_analytics.api_alerts, name="analytics_api_alerts"),
    path("analytics/api/export_csv/", views_analytics.api_export_csv, name="analytics_api_export_csv"),
]

# ======================================================================================
# URL COMPATIBILITY ALIASES (SSOT)
# Import compatibility URL patterns from cc.urls_compat to ensure consistent naming
# across all URLConfs. This allows tests using reverse('stock'), reverse('sell'), etc.
# to work correctly when app_router URLConf is loaded.
# ======================================================================================
try:
    from cc.urls_compat import get_compat_urlpatterns
    # reverse() uses the LAST pattern with a name, so drop aliases that the
    # business-aware routes above replace.
    _own = {getattr(p, "name", None) for p in urlpatterns}
    urlpatterns += [p for p in get_compat_urlpatterns() if getattr(p, "name", None) not in _own]
except ImportError:
    pass  # If cc.urls_compat not available, skip (shouldn't happen in normal operation)