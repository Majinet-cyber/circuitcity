# hq/urls.py
from django.urls import path
from django.views.generic import RedirectView

from . import views
from . import views_business_directory as v

# Bug Monitor and Accounts views (always available)
try:
    from . import views_bugmonitor
except ImportError:
    views_bugmonitor = None

try:
    from . import views_accounts
except ImportError:
    views_accounts = None

# Optional imports with defensive handling
try:
    from . import views_currency_settings
except ImportError:
    views_currency_settings = None

try:
    from . import views_contracts
except ImportError:
    views_contracts = None

try:
    from . import views_esignature
except ImportError:
    views_esignature = None

try:
    from . import views_business_detail
except ImportError:
    views_business_detail = None

try:
    from . import views_account_support
except ImportError:
    views_account_support = None

try:
    from . import views_marketplace_leads
except ImportError:
    views_marketplace_leads = None

# All URLs are namespaced as 'hq:<name>'
app_name = "hq"

urlpatterns = [
    # =========================
    # Canonical HQ Dashboard
    # =========================
    # /hq/ -> /hq/dashboard/
    path("", RedirectView.as_view(pattern_name="hq:dashboard", permanent=False)),
    path("dashboard/", views.dashboard, name="dashboard"),
    # Alias (same view)
    path("home/", views.dashboard, name="home"),
    # =========================
    # Lists
    # =========================
    # Direct view (NO redirect) - prevents redirect loops
    path("businesses/", v.business_directory, name="business_directory"),
    path("subscriptions/", views.subscriptions, name="subscriptions"),
    path("invoices/", views.invoices, name="invoices"),
    path("agents/", views.agents, name="agents"),
    path("stock-trends/", views.stock_trends, name="stock_trends"),
    path("offline-sync/", __import__("offline.views", fromlist=["hq_devices"]).hq_devices, name="offline_devices"),
    path("business-credit-scores/", views.business_credit_scores, name="business_credit_scores"),
    # =========================
    # Details
    # =========================
    path("businesses/<int:pk>/", v.business_detail, name="business_detail"),
    # =========================
    # API Endpoints
    # =========================
    path("api/monthly-drill-down/", views.monthly_drill_down_api, name="monthly_drill_down_api"),
    path("api/wallet/income", views.api_wallet_income, name="hq_wallet_income_api_noslash"),
    path("api/wallet/income/", views.api_wallet_income, name="hq_wallet_income_api"),
    path("api/analytics/data.json", views.api_analytics_data, name="hq_analytics_data"),
    path("analytics/", views.hq_analytics, name="hq_analytics"),
    path("marketplace/leads/", views_marketplace_leads.marketplace_leads_dashboard, name="marketplace_leads") if views_marketplace_leads else path("marketplace/leads/", views.dashboard, name="marketplace_leads"),
    # Notifications API (support both slash and no-slash)
    path("api/notifications", views.hq_notifications_api, name="hq_notifications_api_noslash"),
    path("api/notifications/", views.hq_notifications_api, name="hq_notifications_api"),
    # =========================
    # Wallet (HQ shell)
    # =========================
    path("wallet/", views.wallet_home, name="wallet"),
    path("wallet/mark-paid/", views.wallet_mark_paid, name="wallet_mark_paid"),
    # ==================================================================
    # Subscription Admin Actions (used by HQ Subscriptions table buttons)
    #  - Provide endpoints for both UUID and INT primary keys.
    #  - Provide short aliases so templates can use stable names.
    # ==================================================================
    # ---- Extend trial / dates ----
    path("subscriptions/<uuid:pk>/extend/", views.sub_extend, name="sub_extend"),
    path("subscriptions/<int:pk>/extend/", views.sub_extend, name="sub_extend_int"),
    # ---- Revoke trial (or pause) ----
    path("subscriptions/<uuid:pk>/revoke/", views.sub_revoke_trial, name="sub_revoke_trial"),
    path("subscriptions/<int:pk>/revoke/", views.sub_revoke_trial, name="sub_revoke_trial_int"),
    # Friendly alias (same view) for templates that expect 'sub_revoke'
    path("subscriptions/<uuid:pk>/revoke-now/", views.sub_revoke_trial, name="sub_revoke"),
    path("subscriptions/<int:pk>/revoke-now/", views.sub_revoke_trial, name="sub_revoke_int"),
    # ---- Activate immediately ----
    path("subscriptions/<uuid:pk>/activate-now/", views.sub_activate_now, name="sub_activate_now"),
    path("subscriptions/<int:pk>/activate-now/", views.sub_activate_now, name="sub_activate_now_int"),
    # Friendly alias
    path("subscriptions/<uuid:pk>/activate/", views.sub_activate_now, name="sub_activate"),
    path("subscriptions/<int:pk>/activate/", views.sub_activate_now, name="sub_activate_int"),
    # ---- Change / set plan ----
    path("subscriptions/<uuid:pk>/set-plan/", views.sub_set_plan, name="sub_set_plan"),
    path("subscriptions/<int:pk>/set-plan/", views.sub_set_plan, name="sub_set_plan_int"),
    # =========================
    # Invoice actions
    # =========================
    path("invoices/<int:pk>/refund/", views.invoice_refund, name="invoice_refund"),
    path("invoices/create/", views.invoice_create, name="invoice_create"),
    # =========================
    # Trial adjustment / cancel (INT pk in your codebase)
    # =========================
    path("subscriptions/<int:pk>/adjust-trial/", views.sub_adjust_trial, name="sub_adjust_trial"),
    path("subscriptions/<int:pk>/cancel/", views.sub_cancel, name="sub_cancel"),
    # =========================
    # Business Directory API endpoints and actions
    # =========================
    path("api/business-search/", v.business_search_api, name="business_search_api"),
    path("businesses/<int:business_id>/quick-action/", v.quick_action, name="quick_action"),
]

if views_marketplace_leads is not None:
    urlpatterns.extend([
        path("marketplace/leads/<int:lead_id>/", views_marketplace_leads.marketplace_lead_detail, name="marketplace_lead_detail"),
        path("marketplace/leads/<int:lead_id>/update/", views_marketplace_leads.marketplace_lead_update, name="marketplace_lead_update"),
        path("marketplace/leads/<int:lead_id>/mark-paid/", views_marketplace_leads.marketplace_lead_mark_paid, name="marketplace_lead_mark_paid"),
        path("marketplace/leads/<int:lead_id>/mark-waived/", views_marketplace_leads.marketplace_lead_mark_waived, name="marketplace_lead_mark_waived"),
        path("marketplace/leads/<int:lead_id>/initiate-payment/", views_marketplace_leads.marketplace_lead_initiate_payment, name="marketplace_lead_initiate_payment"),
        # Listing moderation
        path("marketplace/listings/", views_marketplace_leads.marketplace_listings_moderation, name="marketplace_listings_moderation"),
        path("marketplace/listings/<int:listing_id>/moderate/", views_marketplace_leads.marketplace_listing_moderate, name="marketplace_listing_moderate"),
    ])

# =========================
# Communications centre (Sender.net)
# =========================
from . import views_comms, views_messaging, views_search  # noqa: E402

urlpatterns.extend([
    path("messaging/", views_messaging.messaging, name="messaging"),
    path("search/", views_search.global_search, name="global_search"),
    path("comms/", views_comms.comms_home, name="comms_home"),
    path("comms/check-provider/", views_comms.comms_check_provider, name="comms_check_provider"),
    path("comms/pause/", views_comms.comms_pause, name="comms_pause"),
    path("comms/new/", views_comms.comms_compose, name="comms_new"),
    path("comms/<int:pk>/", views_comms.comms_detail, name="comms_detail"),
    path("comms/<int:pk>/edit/", views_comms.comms_compose, name="comms_edit"),
    path("comms/<int:pk>/preview/", views_comms.comms_preview, name="comms_preview"),
    path("comms/<int:pk>/test/", views_comms.comms_test, name="comms_test"),
    path("comms/<int:pk>/send/", views_comms.comms_send, name="comms_send"),
    path("comms/<int:pk>/refresh/", views_comms.comms_refresh, name="comms_refresh"),
    path("comms/<int:pk>/discard/", views_comms.comms_cancel, name="comms_cancel"),
])

# =========================
# Bug Monitor routes
# =========================
if views_bugmonitor is not None:
    urlpatterns.extend([
        path("bugs/",                  views_bugmonitor.bugs_list,    name="bugs_list"),
        path("bugs/<uuid:pk>/",        views_bugmonitor.bug_detail,   name="bug_detail"),
        path("bugs/<uuid:pk>/action/", views_bugmonitor.bug_action,   name="bug_action"),
        path("bugs/bulk-action/",      views_bugmonitor.bug_bulk_action, name="bug_bulk_action"),
        path("audit/",                 views_bugmonitor.audit_log,    name="audit_log"),
    ])

# =========================
# Accounts management routes
# =========================
if views_accounts is not None:
    urlpatterns.extend([
        path("accounts/",                       views_accounts.accounts_list,          name="accounts_list"),
        path("accounts/<int:user_id>/",         views_accounts.account_detail,         name="account_detail"),
        path("accounts/<int:user_id>/groups/",  views_accounts.account_assign_groups,  name="account_assign_groups"),
        path("accounts/<int:user_id>/toggle/",  views_accounts.account_toggle_active,  name="account_toggle_active"),
    ])

# Conditionally add optional routes
if views_currency_settings is not None:
    urlpatterns.append(
        path("settings/currency/", views_currency_settings.currency_settings, name="currency_settings"),
    )

if views_business_detail is not None:
    urlpatterns.extend(
        [
            path(
                "businesses/<int:business_id>/command-center/",
                views_business_detail.business_command_center,
                name="business_command_center",
            ),
            path(
                "businesses/<int:business_id>/add-note/",
                views_business_detail.add_business_note,
                name="add_business_note",
            ),
        ]
    )

if views_account_support is not None:
    urlpatterns.extend(
        [
            path(
                "businesses/<int:business_id>/account-support/",
                views_account_support.account_support_home,
                name="account_support",
            ),
            path(
                "businesses/<int:business_id>/users/<int:user_id>/force-logout/",
                views_account_support.force_logout_user,
                name="force_logout_user",
            ),
            path(
                "businesses/<int:business_id>/users/<int:user_id>/unlock/",
                views_account_support.unlock_account,
                name="unlock_account",
            ),
            path(
                "businesses/<int:business_id>/users/<int:user_id>/reset-password/",
                views_account_support.reset_password_for_user,
                name="reset_password_for_user",
            ),
            path(
                "businesses/<int:business_id>/users/<int:user_id>/resend-otp/",
                views_account_support.resend_otp,
                name="resend_otp",
            ),
            path(
                "businesses/<int:business_id>/users/<int:user_id>/sessions/",
                views_account_support.user_sessions,
                name="user_sessions",
            ),
        ]
    )

if views_contracts is not None:
    urlpatterns.extend(
        [
            path("contracts/", views_contracts.contracts_list, name="contracts_list"),
            path("contracts/template/", views_contracts.contract_template, name="contract_template"),
            path("contracts/<int:business_id>/", views_contracts.contracts_detail, name="contracts_detail"),
            path("contracts/<int:contract_id>/download/", views_contracts.contract_download, name="contract_download"),
            path("contracts/<int:contract_id>/delete/", views_contracts.contract_delete, name="contract_delete"),
            # HQ Staff Tour Guide
            path("staff/tour-guide/", views_contracts.staff_tour_guide, name="staff_tour_guide"),
            path("staff/tour-guide.pdf", views_contracts.staff_tour_guide_pdf, name="staff_tour_guide_pdf"),
            # Generate per-merchant contract PDF
            path("contracts/<int:business_id>/generate-pdf/", views_contracts.generate_merchant_contract_pdf, name="generate_merchant_contract_pdf"),
        ]
    )

if views_esignature is not None:
    urlpatterns.extend(
        [
            # Merchant-facing e-signature portal (accessible with valid token, requires login)
            path("contracts/sign/<uuid:token>/", views_esignature.merchant_contract_portal, name="contract_sign_portal"),
            path("contracts/sign/<uuid:token>/submit/", views_esignature.merchant_contract_sign, name="contract_sign_submit"),
            # HQ action: mark contract as sent
            path("contracts/<int:contract_id>/send/", views_esignature.contract_send_to_merchant, name="contract_send_to_merchant"),
        ]
    )

# ======================================================================================
# URL COMPATIBILITY ALIASES (SSOT)
# Import compatibility URL patterns from cc.urls_compat to ensure consistent naming
# across all URLConfs. This allows tests using reverse('stock'), reverse('sell'), etc.
# to work correctly when HQ URLConf is loaded in test context.
# ======================================================================================
try:
    from cc.urls_compat import get_compat_urlpatterns
    # Never let an alias take a name a real HQ page already uses: "hq:wallet"
    # was resolving to the agent wallet alias instead of the HQ wallet page.
    _hq_names = {getattr(p, "name", None) for p in urlpatterns}
    urlpatterns += [p for p in get_compat_urlpatterns() if getattr(p, "name", None) not in _hq_names]
except ImportError:
    pass  # If cc.urls_compat not available, skip (shouldn't happen in normal operation)
