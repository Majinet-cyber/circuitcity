from django.urls import path

from . import views

app_name = "assetlib"
urlpatterns = [
    path("", views.library, name="library"),
    path("api/search/", views.search_api, name="search"),
    path("api/match/", views.match_api, name="match"),
    path("jersey.svg", views.jersey, name="jersey"),
]
