# inventory/urls_mixed_retail.py
"""URL routing for Mixed Retail vertical."""
from django.urls import path

from inventory.verticals import mixed_retail, mixed_retail_pick

app_name = "mixed_retail"

urlpatterns = [
    path("dashboard/", mixed_retail.dashboard, name="dashboard"),
    path("products/", mixed_retail.products_list, name="products"),
    path("products/add/", mixed_retail.product_add, name="product_add"),
    path("products/add/items/", mixed_retail_pick.api_items, name="pick_items"),
    path("products/add/match/", mixed_retail_pick.api_match, name="pick_match"),
    path("products/add/save/", mixed_retail_pick.api_save, name="pick_save"),
    path("products/add/sizes/", mixed_retail_pick.api_also_sizes, name="pick_sizes"),
    path("products/<int:product_id>/edit/", mixed_retail.product_edit, name="product_edit"),
    path("stock-in/", mixed_retail.stock_in, name="stock_in"),
    path("sell/", mixed_retail.sell, name="sell"),
    path("sales/", mixed_retail.sales_history, name="sales"),
    path("sales/<str:receipt_ref>/reverse/", mixed_retail.reverse_sale, name="reverse_sale"),
    path("expenses/", mixed_retail.expenses, name="expenses"),
    path("departments/", mixed_retail.departments, name="departments"),
    path("reports/", mixed_retail.reports, name="reports"),
    path("api/products/", mixed_retail.api_product_lookup, name="api_products"),
    path("api/categories/", mixed_retail.api_categories, name="api_categories"),
    path("api/departments/enable/", mixed_retail.api_department_enable, name="api_department_enable"),
    path("api/product-templates/", mixed_retail.api_product_templates, name="api_product_templates"),
]
