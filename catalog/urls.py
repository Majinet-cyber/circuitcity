from django.urls import path

from . import views

app_name = "catalog"
urlpatterns = [
    path("", views.browse, name="browse"),
    path("api/search/", views.api_search, name="search"),
    path("api/template/<int:pk>/", views.api_template, name="template"),
    path("api/template/<int:pk>/use/", views.api_use, name="use"),
    path("api/departments/", views.api_departments, name="departments"),
    path("api/vehicles/makes/", views.api_vehicle_makes, name="vehicle_makes"),
    path("api/vehicles/models/", views.api_vehicle_models, name="vehicle_models"),
    path("api/contribute/", views.api_contribute, name="contribute"),
]
