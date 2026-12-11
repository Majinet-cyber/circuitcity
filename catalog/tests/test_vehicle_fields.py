from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.models_car_dealer import CarDealerVehicle, CarMake, CarModel

pytestmark = pytest.mark.django_db


@pytest.fixture
def dealer():
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    user, business, location = bootstrap_business_with_user(BusinessKind.CAR_DEALER, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def test_landed_cost_and_reference_picture():
    v = CarDealerVehicle(buying_price=Decimal("8000000"), clearing_cost=Decimal("2500000"),
                         transport_cost=Decimal("300000"), body_type="pickup")
    assert v.landed_cost == Decimal("10800000")
    assert v.reference_picture.endswith("vehicle-truck.svg")
    assert CarDealerVehicle().landed_cost is None


def test_stock_in_saves_optional_fields_only_when_filled(dealer, settings):
    c, business = dealer
    honda = CarMake.objects.get(name="Honda")
    fit = CarModel.objects.get(make=honda, name="Fit")
    url = reverse("car_dealer:stock_in")
    assert b"landed-costs" not in c.get(url).content
    settings.EMAJINET_CATALOG = True
    assert b"landed-costs" in c.get(url).content
    c.post(url, {"make_id": honda.pk, "model_id": fit.pk, "year": "2013", "buying_price": "6000000",
                 "selling_price": "9500000", "condition": "used", "clearing_cost": "2,100,000",
                 "repair_cost": "-5", "registration_no": "BT 1234", "generation": "GE6"})
    v = CarDealerVehicle.objects.get(business=business)
    assert v.clearing_cost == Decimal("2100000") and v.repair_cost is None and v.import_cost is None
    assert v.registration_no == "BT 1234" and v.generation == "GE6"
    assert v.buying_price == Decimal("6000000") and v.landed_cost == Decimal("8100000")
