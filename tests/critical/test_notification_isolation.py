"""One owner, three businesses: notifications only appear in their own workspace."""
import pytest
from django.contrib.auth import get_user_model

from notifications.models import Notification
from notifications.services import scoped_notifications
from tenants.models import Business, Membership

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def test_owner_sees_only_active_workspace_notifications(client):
    owner = get_user_model().objects.create_user(username="multi", email="multi@example.com", password="Multi-Check-2026!")
    bar, shop, phones = (Business.objects.create(name=n, business_kind=k, created_by=owner)
                         for n, k in (("Bar", "liquor"), ("Shop", "clothing"), ("Phones", "phones")))
    for b in (bar, shop, phones):
        Membership.objects.create(user=owner, business=b, role="MANAGER", status="ACTIVE")
    Notification.objects.create(audience="ADMIN", user=owner, business=phones, message="Sale recorded: A10 (IMEI: 1)")
    legacy = Notification.objects.create(audience="ADMIN", user=owner, message="Sale recorded: A20 (IMEI: 2)",
                                         meta={"type": "new_sale", "imei": "2"})  # old row, no business
    Notification.objects.create(audience="ADMIN", user=owner, business=bar, message="Low stock: Green")
    general = Notification.objects.create(audience="ADMIN", user=owner, message="Welcome to Emajinet")

    bar_msgs = set(scoped_notifications(owner, bar).values_list("message", flat=True))
    assert bar_msgs == {"Low stock: Green", "Welcome to Emajinet"}
    assert legacy.message not in set(scoped_notifications(owner, shop).values_list("message", flat=True))
    phone_msgs = set(scoped_notifications(owner, phones).values_list("message", flat=True))
    assert "Sale recorded: A10 (IMEI: 1)" in phone_msgs and general.message in phone_msgs

    client.force_login(owner)
    s = client.session; s["active_business_id"] = bar.pk; s.save()
    r = client.get("/notifications/", follow=True)
    html = r.content.decode()
    assert "IMEI" not in html
    client.post("/notifications/read-all/", follow=True)
    assert Notification.objects.filter(business=phones, read_at__isnull=True).count() == 1  # other workspace untouched
