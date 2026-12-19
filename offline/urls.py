from django.urls import path

from . import views

app_name = "offline"
urlpatterns = [
    path("api/offline/ping/", views.ping, name="ping"),
    path("api/offline/bootstrap/", views.bootstrap, name="bootstrap"),
    path("api/offline/sync/", views.sync, name="sync"),
    path("offline/status/", views.status, name="status"),
    path("offline/resolve/<int:op_id>/", views.resolve, name="resolve"),
    path("offline/unavailable/", views.fallback, name="fallback"),
    path("offline-sw.js", views.service_worker, name="sw"),
]
