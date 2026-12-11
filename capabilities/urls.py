from django.urls import path

from . import views

app_name = "capabilities"

urlpatterns = [
    path("", views.make_it_yours, name="make_it_yours"),
    path("recommend/", views.recommend_api, name="recommend"),
]
