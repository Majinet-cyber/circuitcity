from django.urls import path
from . import views, views_at

app_name = "integrations"

urlpatterns = [
    path("iot/", views.iot_webhook, name="webhook_iot"),
    path("credit/", views.credit_webhook, name="webhook_credit"),
    path("generic/", views.generic_webhook, name="webhook_generic"),
    path("at/<str:token>/ussd/", views_at.ussd_callback, name="at_ussd"),
    path("at/<str:token>/sms-delivery/", views_at.sms_delivery_report, name="at_sms_delivery"),
]
