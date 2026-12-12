"""The IoT dashboard shows only the active business's devices (it used to list
every business's devices and readings to any signed-in user)."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from inventory.models_iot import IoTDevice
from tenants.models import Business

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _client(user, business=None):
    c = Client()
    c.force_login(user)
    if business is not None:
        session = c.session
        session["active_business_id"] = business.id
        session.save()
    return c


def test_each_business_sees_only_its_devices():
    User = get_user_model()
    owner = User.objects.create_user(username="iot-a", email="iot-a@example.com", password="Iot-pass-2026!")
    other = User.objects.create_user(username="iot-b", email="iot-b@example.com", password="Iot-pass-2026!")
    mine = Business.objects.create(name="Solar A", kind="energy", owner=owner)
    theirs = Business.objects.create(name="Solar B", kind="energy", owner=other)
    IoTDevice.objects.create(business=mine, device_id="esp-a", name="Roof inverter A", api_key="k-a")
    IoTDevice.objects.create(business=theirs, device_id="esp-b", name="Borehole pump B", api_key="k-b")

    page = _client(owner, mine).get(reverse("iot:dashboard")).content.decode()
    assert "Roof inverter A" in page and "Borehole pump B" not in page
    assert "Developer-Ready" not in page

    lone = User.objects.create_user(username="iot-c", email="iot-c@example.com", password="Iot-pass-2026!")
    page = _client(lone).get(reverse("iot:dashboard")).content.decode()
    assert "Roof inverter A" not in page and "Borehole pump B" not in page
