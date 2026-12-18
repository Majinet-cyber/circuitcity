# verticals/urls.py
"""
URL patterns for vertical-specific business types.
All real verticals (gym, clothing, liquor, pharmacy) live under /verticals/<slug>/
Phones are NOT a vertical - they use the core /inventory/ routes.
"""
from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.urls import path

from inventory.authz import require_business_kind
from inventory.business_kinds import BusinessKind
from inventory.verticals import (
    car_hire,
    cement,
    clothing,
    clothing_v2,
    fallback,
    farm,
    groceries,
    groceries_v2,
    gym,
    liquor,
    pharmacy,
    phones,
    welding,
)

try:
    from inventory.verticals import mixed_retail as _mixed_retail_module
    _HAS_MIXED_RETAIL = True
except ImportError:
    _mixed_retail_module = None  # type: ignore
    _HAS_MIXED_RETAIL = False

try:
    from inventory.verticals import consultancy as _consultancy_module
    _HAS_CONSULTANCY = True
except ImportError:
    _consultancy_module = None  # type: ignore
    _HAS_CONSULTANCY = False

try:
    from inventory.verticals import energy as _energy_module
    _HAS_ENERGY = True
except ImportError:
    _energy_module = None  # type: ignore
    _HAS_ENERGY = False

try:
    from inventory.verticals import car_dealer as _car_dealer_module
    _HAS_CAR_DEALER = True
except ImportError:
    _car_dealer_module = None  # type: ignore
    _HAS_CAR_DEALER = False

# Import data correction views
from inventory import views_data_correction as data_correction

# Import new Farm modules
from inventory.verticals import farm_sales, farm_expenses, farm_assets, farm_locations, farm_reports
from tenants.utils import require_business

app_name = "verticals"

# Canonical vertical dashboard routes
# NOTE: Detailed sub-routes for each vertical (members, payments, etc.)
# are defined in inventory/urls_gym.py, inventory/urls_clothing.py, etc.
# and are included in the main cc/urls.py at paths like /gym/, /clothing/, etc.
# This file only defines the main dashboard entry points under /verticals/
urlpatterns = [
    # Gym vertical (membership-based, no inventory/fast-sell)
    path("gym/dashboard/", gym.dashboard, name="gym_dashboard"),
    # Note: gym fast-sell removed - gym is members + payments, not products
    # Clothing vertical (LEGACY - keep for backward compatibility)
    path("clothing/dashboard/", clothing.dashboard, name="clothing_dashboard"),
    path("clothing/hub/", clothing.hub, name="clothing_hub"),
    path("clothing/fast-sell/", clothing.fast_sell, name="clothing_fast_sell"),
    path("clothing/scan-in/", clothing.scan_in, name="clothing_scan_in"),
    path("clothing/sell/", clothing.sell, name="clothing_sell"),
    path("clothing/api/resolve/", clothing.resolve_code_api, name="clothing_resolve_code_api"),
    path("clothing/sales/", clothing.sales_history, name="clothing_sales_history"),
    path("clothing/sales/export.csv", clothing.sales_export_csv, name="clothing_sales_export_csv"),
    path("clothing/sales/<int:sale_id>/rollback/", clothing.rollback_sale, name="clothing_rollback_sale"),
    path("clothing/api/sales-trend/", clothing.sales_trend_json, name="clothing_sales_trend_json"),
    path("clothing/api/fast-sell/lookup/", clothing.fast_sell_lookup_api, name="clothing_fast_sell_lookup_api"),
    path("clothing/api/fast-sell/sell/", clothing.fast_sell_create_api, name="clothing_fast_sell_create_api"),
    path("clothing/api/fast-sell/create/", clothing.fast_sell_create_api, name="clothing_fast_sell_create_alias"),
    path(
        "clothing/api/fast-sell/create-product/",
        clothing.fast_sell_create_product_api,
        name="clothing_fast_sell_create_product_api",
    ),
    path("clothing/api/fast-sell/kpis/", clothing.fast_sell_kpis_api, name="clothing_fast_sell_kpis_api"),
    # NEW: Unified Fast Sell endpoints (supports both tracked units AND common stock)
    path("clothing/api/fast-sell/lookup-unified/", clothing.fast_sell_lookup_unified_api, name="clothing_fast_sell_lookup_unified_api"),
    path("clothing/api/fast-sell/sell-unified/", clothing.fast_sell_sell_unified_api, name="clothing_fast_sell_sell_unified_api"),
    path("clothing/api/fast-sell/resolve-product/", clothing.fast_sell_resolve_product_api, name="clothing_fast_sell_resolve_product_api"),
    # NEW: Tracked units list (clickable from Hub)
    path("clothing/products/<int:product_id>/tracked-units/", clothing.tracked_units_list, name="clothing_tracked_units_list"),
    # Clothing V2 (PREMIUM - New gamified experience)
    path("clothing/v2/dashboard/", clothing_v2.dashboard_v2, name="clothing_dashboard_v2"),
    path("clothing/add/", clothing_v2.quick_add_step1, name="clothing_quick_add_step1"),
    # success must come before <category>, or "success" is taken for a category
    path("clothing/add/success/", clothing_v2.quick_add_success, name="clothing_quick_add_success"),
    path("clothing/add/<str:category>/", clothing_v2.quick_add_step2, name="clothing_quick_add_step2"),
    path("clothing/stock-in/fast/", clothing_v2.fast_stock_in, name="clothing_fast_stock_in"),
    path("clothing/stock-in/lookup/", clothing_v2.stock_lookup_api, name="clothing_stock_lookup_api"),
    path("clothing/sell/fast/", clothing_v2.fast_sell, name="clothing_fast_sell_v2"),
    path("clothing/products/", clothing_v2.products_list, name="clothing_products_list"),
    path("clothing/labels/<int:product_id>/", clothing_v2.print_labels, name="clothing_print_labels"),
    path("clothing/scan/<str:token>/", clothing_v2.scan_qr, name="clothing_scan_qr"),
    # Liquor vertical
    path("liquor/dashboard/", liquor.dashboard, name="liquor_dashboard"),
    path("liquor/fast-sell/", liquor.fast_sell_page, name="liquor_fast_sell_page"),
    # Note: Fast Sell removed - liquor uses dedicated sell flow with barman attribution
    path("liquor/barman/invite/", liquor.barman_invite, name="liquor_barman_invite"),
    path("liquor/barman/reconciliation/", liquor.barman_reconciliation, name="liquor_barman_reconciliation"),
    path("liquor/sales/", liquor.sales_history, name="liquor_sales_history"),
    path("liquor/sales/export.csv", liquor.sales_export_csv, name="liquor_sales_export_csv"),
    path("liquor/sales/<int:sale_id>/rollback/", liquor.rollback_sale, name="liquor_rollback_sale"),
    path("liquor/api/sales-trend/", liquor.sales_trend_json, name="liquor_sales_trend_json"),
    path("liquor/api/fast-sell/lookup/", liquor.fast_sell_lookup_api, name="liquor_fast_sell_lookup"),
    path("liquor/api/fast-sell/sell/", liquor.fast_sell_create_api, name="liquor_fast_sell_sell"),
    path("liquor/api/barman/agents/", liquor.barman_agents_api, name="liquor_barman_agents_api"),
    path(
        "liquor/api/barman/reconciliation/toggle/",
        liquor.barman_reconciliation_toggle_api,
        name="liquor_barman_reconciliation_toggle_api",
    ),
    # Pharmacy vertical
    path("pharmacy/dashboard/", pharmacy.dashboard, name="pharmacy_dashboard"),
    path("pharmacy/hub/", pharmacy.hub, name="pharmacy_hub"),
    path("pharmacy/fast-sell/", pharmacy.fast_sell, name="pharmacy_fast_sell"),
    path("pharmacy/sales/", pharmacy.sales_history, name="pharmacy_sales_history"),
    path("pharmacy/sales/export.csv", pharmacy.sales_export_csv, name="pharmacy_sales_export_csv"),
    path("pharmacy/sales/<int:sale_id>/rollback/", pharmacy.rollback_sale, name="pharmacy_rollback_sale"),
    path("pharmacy/api/sales-trend/", pharmacy.sales_trend_json, name="pharmacy_sales_trend_json"),
    path("pharmacy/api/fast-sell/lookup/", pharmacy.fast_sell_lookup_api, name="pharmacy_fast_sell_lookup_api"),
    path("pharmacy/api/fast-sell/sell/", pharmacy.fast_sell_create_api, name="pharmacy_fast_sell_create_api"),
    path("pharmacy/api/fast-sell/kpis/", pharmacy.fast_sell_kpis_api, name="pharmacy_fast_sell_kpis_api"),
    # Groceries vertical (LEGACY - keep for backward compatibility)
    path("groceries/dashboard/", groceries.dashboard, name="groceries_dashboard"),
    path("groceries/stock/", groceries.stock_list, name="groceries_stock_list"),
    path("groceries/stock-in/", groceries.stock_in, name="groceries_stock_in"),
    path("groceries/products/add/", groceries.product_add, name="groceries_product_add"),
    path("groceries/sell/", groceries.sell, name="groceries_sell"),
    path("groceries/analytics/", groceries.analytics, name="groceries_analytics"),
    path("groceries/sales/<int:sale_id>/rollback/", groceries.rollback_sale, name="groceries_rollback_sale"),
    # Phase 2: Groceries intelligence views
    path("groceries/intelligence/", groceries.inventory_intelligence, name="groceries_intelligence"),
    path("groceries/sales-analytics/", groceries.sales_analytics, name="groceries_sales_analytics"),
    path("groceries/restocking/", groceries.smart_restocking, name="groceries_restocking"),
    # Groceries V2 (NEW - Stupid Simple Retail + Wholesale Flow)
    path("groceries/v2/dashboard/", groceries_v2.dashboard_v2, name="groceries_dashboard_v2"),
    path("groceries/v2/products/", groceries_v2.product_list_v2, name="groceries_products_v2"),
    path("groceries/v2/products/add/", groceries_v2.product_add_v2, name="groceries_product_add_v2"),
    path("groceries/v2/stock-in/", groceries_v2.stock_in_v2, name="groceries_stock_in_v2"),
    path("groceries/v2/stock-in/submit/", groceries_v2.stock_in_submit_v2, name="groceries_stock_in_submit_v2"),
    path("groceries/v2/sell/", groceries_v2.sell_v2, name="groceries_sell_v2"),
    path("groceries/v2/sell/submit/", groceries_v2.sell_submit_v2, name="groceries_sell_submit_v2"),
    path("groceries/v2/scan/<str:scan_value>/", groceries_v2.scan_v2, name="groceries_scan_v2"),
    # Phones vertical (sales history + reports)
    path("phones/dashboard/", phones.dashboard, name="phones_dashboard"),
    # Note: Fast Sell removed - phones uses dedicated scan/sell flows
    path("phones/sales/", phones.sales_history, name="phones_sales_history"),
    path("phones/sales/export.csv", phones.sales_export_csv, name="phones_sales_export_csv"),
    path("phones/api/sales-trend/", phones.sales_trend_json, name="phones_sales_trend_json"),
    path("phones/reports/", phones.reports, name="phones_reports"),
    # Phones Accessories (quantity-based, separate from IMEI phones)
    path("phones/accessories/", phones.accessories_dashboard, name="phones_accessories_dashboard"),
    path("phones/accessories/stock-in/", phones.accessories_stock_in, name="phones_accessories_stock_in"),
    path("phones/accessories/fast-sell/", phones.accessories_fast_sell, name="phones_accessories_fast_sell"),
    path(
        "phones/accessories/sell/", phones.accessories_normal_sell, name="phones_accessories_sell"
    ),  # NEW: Normal sell
    path("phones/accessories/api/lookup/", phones.accessories_lookup_api, name="phones_accessories_lookup_api"),
    path("phones/accessories/api/stock-in/", phones.accessories_stock_in_api, name="phones_accessories_stock_in_api"),
    path("phones/accessories/api/sell/", phones.accessories_sell_api, name="phones_accessories_sell_api"),
    # ==========================================================================
    # PHONES DATA CORRECTION (Manager-only feature)
    # Allows managers to fix wrong sales/stock data safely with full audit trail
    # ==========================================================================
    path("phones/data-correction/", data_correction.data_correction_dashboard, name="phones_data_correction"),
    path(
        "phones/data-correction/phone/<int:item_id>/",
        data_correction.phone_item_detail,
        name="phones_data_correction_phone_detail",
    ),
    path(
        "phones/data-correction/phone/<int:item_id>/edit/",
        data_correction.phone_item_edit,
        name="phones_data_correction_phone_edit",
    ),
    path(
        "phones/data-correction/phone/<int:item_id>/void/",
        data_correction.phone_item_void,
        name="phones_data_correction_phone_void",
    ),
    path(
        "phones/data-correction/accessory/<int:stock_id>/",
        data_correction.accessory_stock_detail,
        name="phones_data_correction_accessory_detail",
    ),
    path(
        "phones/data-correction/accessory/<int:stock_id>/edit/",
        data_correction.accessory_stock_edit,
        name="phones_data_correction_accessory_edit",
    ),
    path(
        "phones/data-correction/audit-trail/",
        data_correction.correction_audit_trail,
        name="phones_data_correction_audit_trail",
    ),
    path(
        "phones/data-correction/export.csv",
        data_correction.export_corrections_csv,
        name="phones_data_correction_export",
    ),
    # Data Correction API endpoints
    path(
        "phones/data-correction/api/search/",
        data_correction.api_search_items,
        name="phones_data_correction_api_search",
    ),
    path(
        "phones/data-correction/api/history/<str:model_name>/<int:object_id>/",
        data_correction.api_item_history,
        name="phones_data_correction_api_history",
    ),
    path(
        "phones/data-correction/api/edit-phone/",
        data_correction.api_edit_phone,
        name="phones_data_correction_api_edit_phone",
    ),
    path(
        "phones/data-correction/api/void-phone/",
        data_correction.api_void_phone,
        name="phones_data_correction_api_void_phone",
    ),
    # Cement vertical (building materials, gamified stock + sell)
    path("cement/dashboard/", cement.dashboard, name="cement_dashboard"),
    path("cement/stock/", cement.stock_list, name="cement_stock_list"),
    path("cement/stock-in/", cement.stock_in, name="cement_stock_in"),
    path("cement/sell/", cement.sell, name="cement_sell"),
    path("cement/costs/", cement.costs, name="cement_costs"),
    path("cement/analytics/", cement.analytics, name="cement_analytics"),
    # ==================== FARM VERTICAL ====================
    path("farm/dashboard/", farm.dashboard, name="farm_dashboard"),
    
    # Sales (new premium gamified flow)
    path("farm/sales/", farm_sales.sales_landing, name="farm_sales"),
    path("farm/sales/crops/", farm_sales.sales_crops, name="farm_sales_crops"),
    path("farm/sales/livestock/", farm_sales.sales_livestock, name="farm_sales_livestock"),
    path("farm/sales/record/", farm_sales.sales_record, name="farm_sales_record"),
    
    # Expenses (new premium gamified flow)
    path("farm/expenses/", farm_expenses.expenses_landing, name="farm_expenses"),
    path("farm/expenses/record/", farm_expenses.expenses_record, name="farm_expenses_record"),
    path("farm/expenses/export/", farm_expenses.expenses_export, name="farm_expenses_export"),
    
    # Assets (new premium section)
    path("farm/assets/", farm_assets.assets_landing, name="farm_assets"),
    
    # Locations (new premium section)
    path("farm/locations/", farm_locations.locations_list, name="farm_locations"),
    path("farm/locations/create/", farm_locations.locations_create, name="farm_locations_create"),
    path("farm/locations/<int:location_id>/edit/", farm_locations.locations_edit, name="farm_locations_edit"),
    
    # Legacy ledger URLs (keep for backward compatibility)
    path("farm/ledger/", farm.ledger_list, name="farm_ledger_list"),
    path("farm/ledger/add-expense/", farm.add_expense, name="farm_add_expense"),
    path("farm/ledger/add-sale/", farm.add_sale, name="farm_add_sale"),
    
    # Livestock
    path("farm/livestock/", farm.livestock_list, name="farm_livestock_list"),
    path(
        "farm/livestock/<int:batch_id>/",
        farm.livestock_batch_detail,
        name="farm_livestock_detail",
    ),
    path("farm/livestock/create/", farm.livestock_batch_create, name="farm_livestock_create"),
    path("farm/livestock/add-batch/", farm.livestock_batch_create, name="farm_livestock_add_batch"),
    path("farm/livestock/add-event/", farm.livestock_add_event, name="farm_livestock_add_event"),
    path(
        "farm/livestock/<int:batch_id>/simulate/",
        farm.livestock_simulate,
        name="farm_livestock_simulate",
    ),
    path(
        "farm/livestock/<int:batch_id>/housing-planner/",
        farm.livestock_housing_planner,
        name="farm_livestock_housing_planner",
    ),

    # Egg / Poultry Tracking
    path("farm/eggs/", farm.egg_tracking_list, name="farm_egg_tracking"),
    path("farm/eggs/record/", farm.egg_tracking_record, name="farm_egg_record"),

    # Farm Business Health
    path("farm/business-health/", farm.farm_business_health_view, name="farm_business_health"),

    # Crops/Seasons
    path("farm/crops/", farm.crops_list, name="farm_crops_list"),
    path("farm/crops/create/", farm.crop_season_create, name="farm_crop_create"),
    path("farm/crops/add-season/", farm.crop_season_create, name="farm_add_season"),
    path("farm/crops/<int:season_id>/", farm.crop_season_detail, name="farm_crop_detail"),
    
    # Reports
    path("farm/reports/", farm.reports, name="farm_reports"),
    path("farm/reports/profit-loss/", farm_reports.profit_loss_report, name="farm_report_profit_loss"),
    path("farm/reports/livestock/", farm_reports.livestock_report, name="farm_report_livestock"),
    path("farm/reports/crop-season/", farm_reports.crop_season_report, name="farm_report_crop_season"),
    path("farm/reports/ledger-export/", farm_reports.ledger_export, name="farm_report_ledger_export"),
    path("farm/reports/livestock-export/", farm_reports.livestock_export, name="farm_report_livestock_export"),
    path("farm/reports/crops-export/", farm_reports.crops_export, name="farm_report_crops_export"),
    
    # ==================== WELDING VERTICAL ====================
    path("welding/dashboard/", welding.dashboard, name="welding_dashboard"),
    path("welding/sales/", welding.sales, name="welding_sales"),
    path("welding/revenue/", welding.revenue_list, name="welding_revenue"),
    path("welding/revenue/add/", welding.revenue_add, name="welding_revenue_add"),
    path("welding/costs/", welding.costs_list, name="welding_costs"),
    path("welding/costs/add/", welding.costs_add, name="welding_costs_add"),
    path("welding/materials/", welding.materials_list, name="welding_materials_list"),
    path("welding/materials/<int:material_id>/edit/", welding.material_edit, name="welding_material_edit"),
    path("welding/stock-in/", welding.stock_in, name="welding_stock_in"),
    path("welding/quotes/", welding.quotes_list, name="welding_quotes_list"),
    path("welding/quotes/create/", welding.quote_create, name="welding_quote_create"),
    path("welding/quotes/<int:quote_id>/", welding.quote_detail, name="welding_quote_detail"),
    path("welding/quotes/<int:quote_id>/print/", welding.quote_print, name="welding_quote_print"),
    path("welding/quotes/<int:quote_id>/pdf/", welding.quote_pdf, name="welding_quote_pdf"),
    path("welding/quotes/<int:quote_id>/accept/", welding.quote_accept, name="welding_quote_accept"),
    path("welding/quotes/<int:quote_id>/invoice/", welding.invoice_from_quote, name="welding_invoice_from_quote"),
    # New quote builder endpoints (AJAX)
    path("welding/quotes/<int:quote_id>/add-line-item/", welding.quote_add_line_item, name="welding_quote_add_line_item"),
    path("welding/quotes/<int:quote_id>/line-item/<int:item_id>/update/", welding.quote_update_line_item, name="welding_quote_update_line_item"),
    path("welding/quotes/<int:quote_id>/line-item/<int:item_id>/delete/", welding.quote_delete_line_item, name="welding_quote_delete_line_item"),
    path("welding/quotes/<int:quote_id>/add-cost/", welding.quote_add_cost, name="welding_quote_add_cost"),
    path("welding/quotes/<int:quote_id>/cost/<int:cost_id>/update/", welding.quote_update_cost, name="welding_quote_update_cost"),
    path("welding/quotes/<int:quote_id>/cost/<int:cost_id>/delete/", welding.quote_delete_cost, name="welding_quote_delete_cost"),
    path("welding/jobs/", welding.jobs_list, name="welding_jobs_list"),
    path("welding/jobs/<int:job_id>/", welding.job_detail, name="welding_job_detail"),
    path("welding/jobs/<int:job_id>/status/", welding.job_update_status, name="welding_job_update_status"),
    path("welding/jobs/<int:job_id>/money/", welding.job_money_action, name="welding_job_money"),
    path("welding/invoices/", welding.invoices_list, name="welding_invoices_list"),
    path("welding/invoices/<int:invoice_id>/", welding.invoice_detail, name="welding_invoice_detail"),
    path("welding/reports/", welding.reports, name="welding_reports"),
    path("welding/simulator/", welding.job_simulator, name="welding_job_simulator"),
    path("welding/simulations/", welding.welding_simulations, name="welding_simulations"),
    path("welding/simulations/to-quote/", welding.welding_design_to_quote, name="welding_design_to_quote"),
    path("welding/simulations/list/", welding.welding_design_basket, name="welding_design_basket"),
    path("welding/simulations/saved/", welding.welding_design_saved, name="welding_design_saved"),
    path("welding/simulations/compare/", welding.welding_design_compare, name="welding_design_compare"),
    path("welding/simulations/cut-sheet.pdf", welding.welding_cut_sheet, name="welding_cut_sheet"),
    path("welding/quotes/<int:quote_id>/revise/", welding.welding_quote_revise, name="welding_quote_revise"),
    path("welding/simulator/to-quote/", welding.simulator_to_quote, name="welding_simulator_to_quote"),
    # Phase 2: Welding intelligence
    path("welding/intelligence/", welding.workshop_intelligence, name="welding_intelligence"),
    path("welding/clients/", welding.client_management, name="welding_client_management"),
    path("welding/branding/", welding.branding_settings, name="welding_branding_settings"),
    path("welding/notebook/", welding.notebook_list, name="welding_notebook_list"),
    path("welding/notebook/create/", welding.notebook_create, name="welding_notebook_create"),
    path("welding/notebook/<int:entry_id>/", welding.notebook_detail, name="welding_notebook_detail"),
    path("welding/notebook/<int:entry_id>/edit/", welding.notebook_edit, name="welding_notebook_edit"),
    path("welding/notebook/<int:entry_id>/delete/", welding.notebook_delete, name="welding_notebook_delete"),
    path("welding/marketplace/publish/", welding.marketplace_publish, name="welding_marketplace_publish"),
    
    # ==================== CAR HIRE VERTICAL ====================
    path("car_hire/dashboard/", car_hire.dashboard, name="car_hire_dashboard"),
    
    # Vehicles (Fleet)
    path("car_hire/vehicles/", car_hire.vehicles_list, name="car_hire_vehicles"),
    path("car_hire/vehicles/new/", car_hire.vehicle_add, name="car_hire_vehicle_add"),
    path("car_hire/vehicles/<int:vehicle_id>/", car_hire.vehicle_detail, name="car_hire_vehicle_detail"),
    path("car_hire/vehicles/<int:vehicle_id>/images/<int:image_pk>/delete/", car_hire.delete_hire_vehicle_image, name="car_hire_delete_vehicle_image"),
    path("car_hire/vehicles/<int:vehicle_id>/images/<int:image_pk>/set-cover/", car_hire.set_hire_cover_image, name="car_hire_set_cover_image"),
    
    # Trips / Bookings
    path("car_hire/trips/", car_hire.trips_list, name="car_hire_trips"),
    path("car_hire/trips/new/", car_hire.trip_add, name="car_hire_trip_add"),
    path("car_hire/trips/<int:trip_id>/", car_hire.trip_detail, name="car_hire_trip_detail"),
    path("car_hire/trips/<int:trip_id>/start/", car_hire.trip_start, name="car_hire_trip_start"),
    path("car_hire/trips/<int:trip_id>/complete/", car_hire.trip_complete, name="car_hire_trip_complete"),
    
    # Maintenance
    path("car_hire/maintenance/", car_hire.maintenance_list, name="car_hire_maintenance"),
    path("car_hire/maintenance/add/", car_hire.maintenance_add, name="car_hire_maintenance_add"),
    
    # Revenue
    path("car_hire/revenue/", car_hire.revenue_list, name="car_hire_revenue"),
    path("car_hire/revenue/add/", car_hire.revenue_add, name="car_hire_revenue_add"),
    
    # Costs
    path("car_hire/costs/", car_hire.costs_list, name="car_hire_costs"),
    path("car_hire/costs/add/", car_hire.costs_add, name="car_hire_costs_add"),
    
    # Fallback for businesses without a kind
    path("none/", fallback.no_business, name="no_business"),
]

# Car Dealer vertical — registered under /verticals/ for dashboard routing
if _HAS_CAR_DEALER and _car_dealer_module:
    urlpatterns += [
        path("car_dealer/dashboard/", _car_dealer_module.car_dealer_dashboard, name="car_dealer_dashboard"),
    ]

# Mixed Retail vertical
if _HAS_MIXED_RETAIL and _mixed_retail_module:
    urlpatterns += [
        path("mixed-retail/dashboard/", _mixed_retail_module.dashboard, name="mixed_retail_dashboard"),
        path("mixed-retail/products/", _mixed_retail_module.products_list, name="mixed_retail_products"),
        path("mixed-retail/products/add/", _mixed_retail_module.product_add, name="mixed_retail_product_add"),
        path("mixed-retail/products/<int:product_id>/edit/", _mixed_retail_module.product_edit, name="mixed_retail_product_edit"),
        path("mixed-retail/stock-in/", _mixed_retail_module.stock_in, name="mixed_retail_stock_in"),
        path("mixed-retail/sell/", _mixed_retail_module.sell, name="mixed_retail_sell"),
        path("mixed-retail/sales/", _mixed_retail_module.sales_history, name="mixed_retail_sales"),
        path("mixed-retail/expenses/", _mixed_retail_module.expenses, name="mixed_retail_expenses"),
        path("mixed-retail/departments/", _mixed_retail_module.departments, name="mixed_retail_departments"),
        path("mixed-retail/api/products/", _mixed_retail_module.api_product_lookup, name="mixed_retail_api_products"),
        path("mixed-retail/api/categories/", _mixed_retail_module.api_categories, name="mixed_retail_api_categories"),
    ]

# Consultancy & Services vertical
if _HAS_CONSULTANCY and _consultancy_module:
    urlpatterns += [
        path("consultancy/dashboard/", _consultancy_module.dashboard, name="consultancy_dashboard"),
        path("consultancy/clients/", _consultancy_module.clients_list, name="consultancy_clients"),
        path("consultancy/projects/", _consultancy_module.projects_list, name="consultancy_projects"),
        path("consultancy/projects/add/", _consultancy_module.project_add, name="consultancy_project_add"),
        path("consultancy/projects/<int:project_id>/", _consultancy_module.project_detail, name="consultancy_project_detail"),
        path("consultancy/quotes/", _consultancy_module.quotes_list, name="consultancy_quotes"),
        path("consultancy/quotes/create/", _consultancy_module.quote_create, name="consultancy_quote_create"),
        path("consultancy/quotes/<int:quote_id>/", _consultancy_module.quote_detail, name="consultancy_quote_detail"),
        path("consultancy/invoices/", _consultancy_module.invoices_list, name="consultancy_invoices"),
        path("consultancy/invoices/create/", _consultancy_module.invoice_create, name="consultancy_invoice_create"),
        path("consultancy/invoices/<int:invoice_id>/", _consultancy_module.invoice_detail, name="consultancy_invoice_detail"),
        path("consultancy/expenses/", _consultancy_module.expenses, name="consultancy_expenses"),
    ]

# Renewable Energy vertical (flagship)
if _HAS_ENERGY and _energy_module:
    urlpatterns += [
        path("energy/dashboard/",       _energy_module.dashboard,          name="energy_dashboard"),
        path("energy/sites/",            _energy_module.sites_list,          name="energy_sites"),
        path("energy/sites/new/",        _energy_module.site_create,         name="energy_site_create"),
        path("energy/sites/<int:site_id>/", _energy_module.site_detail,      name="energy_site_detail"),
        path("energy/sites/<int:site_id>/report/pdf/", _energy_module.site_report_pdf, name="energy_site_report_pdf"),
        path("energy/assets/",           _energy_module.assets_list,         name="energy_assets"),
        path("energy/assets/new/",       _energy_module.asset_create,        name="energy_asset_create"),
        path("energy/monitoring/",       _energy_module.monitoring,          name="energy_monitoring"),
        path("energy/maintenance/",      _energy_module.maintenance_list,    name="energy_maintenance"),
        path("energy/maintenance/log/",  _energy_module.maintenance_create,  name="energy_maintenance_create"),
        path("energy/forecasting/",      _energy_module.forecasting,         name="energy_forecasting"),
        path("energy/load-management/",  _energy_module.load_management,     name="energy_load_management"),
        path("energy/sizing/",           _energy_module.system_sizing_list,  name="energy_sizing_list"),
        path("energy/sizing/new/",       _energy_module.system_sizing_create, name="energy_sizing_create"),
        path("energy/sizing/<int:run_id>/", _energy_module.system_sizing_detail, name="energy_sizing_detail"),
        path("energy/sizing/<int:run_id>/pdf/", _energy_module.system_sizing_pdf, name="energy_sizing_pdf"),
        path("energy/sizing/<int:run_id>/clone/", _energy_module.system_sizing_clone, name="energy_sizing_clone"),
        path("energy/sizing/<int:run_id>/recalculate/", _energy_module.system_sizing_recalculate, name="energy_sizing_recalculate"),
        path("energy/economics/",        _energy_module.economics,           name="energy_economics"),
        path("energy/alerts/",           _energy_module.alerts_list,         name="energy_alerts"),
        path("energy/alerts/<int:alert_id>/resolve/", _energy_module.alert_resolve, name="energy_alert_resolve"),
        path("energy/alerts/scan/",      _energy_module.trigger_alert_scan,  name="energy_trigger_alerts"),
        path("energy/technicians/",      _energy_module.technicians,         name="energy_technicians"),
        path("energy/technicians/new/",  _energy_module.technician_visit_create, name="energy_technician_create"),
        path("energy/reports/",          _energy_module.reports,             name="energy_reports"),
        path("energy/api/reading/",      _energy_module.api_add_reading,     name="energy_api_reading"),
        # Phase 2: Scenario comparison
        path("energy/sizing/<int:run_id>/scenarios/", _energy_module.scenario_compare, name="energy_scenario_compare"),
        path("energy/scenarios/<str:group_id>/", _energy_module.scenario_view, name="energy_scenario_view"),
        # Phase 2: Proposal lifecycle
        path("energy/sizing/<int:run_id>/proposal/", _energy_module.proposal_update_status, name="energy_proposal_update"),
        # Phase 2: Portfolio command center
        path("energy/portfolio/", _energy_module.portfolio, name="energy_portfolio"),
        # Phase 2: Energy copilot
        path("energy/copilot/", _energy_module.copilot, name="energy_copilot"),
        # Phase 2: Data upload / ingestion
        path("energy/data-upload/", _energy_module.data_upload, name="energy_data_upload"),
        # Commerce: product catalog, stock-in, sales
        path("energy/products/",   _energy_module.energy_catalog,      name="energy_catalog"),
        path("energy/stock-in/",   _energy_module.energy_stock_in,     name="energy_stock_in"),
        path("energy/sell/",       _energy_module.energy_sell,         name="energy_sell"),
        path("energy/seed/",       _energy_module.energy_seed_catalog, name="energy_seed_catalog"),
        # Simulations — interactive scenario engine
        path("energy/simulations/", _energy_module.energy_simulations, name="energy_simulations"),
        # ── NEW FLAGSHIP ENGINEERING TOOLS ──
        # Wiring Intelligence: 12V/24V/48V system design, series/parallel logic
        path("energy/wiring-intelligence/", _energy_module.wiring_intelligence, name="energy_wiring_intelligence"),
        # Cable Sizing & Voltage Drop: professional IEC-based calculator
        path("energy/cable-sizing/", _energy_module.cable_sizing, name="energy_cable_sizing"),
        # Smart Grid & Mini-Grid Planner: feeder analysis, reliability, distribution
        path("energy/smart-grid/", _energy_module.smart_grid, name="energy_smart_grid"),
    ]
