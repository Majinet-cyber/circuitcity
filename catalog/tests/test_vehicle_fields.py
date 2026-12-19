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


def test_dashboard_profit_uses_landed_cost_and_old_cars_unchanged(dealer):
    """Owner decision 2026-12-11: profit = sale price - landed cost. A car with no
    extra costs recorded has landed cost == buying price, so its profit is unchanged."""
    from django.utils import timezone

    c, business = dealer
    honda = CarMake.objects.get(name="Honda")
    fit = CarModel.objects.get(make=honda, name="Fit")
    now = timezone.now()
    mk = lambda **kw: CarDealerVehicle.objects.create(  # noqa: E731
        business=business, make=honda, model=fit, year=2013, **kw)
    mk(buying_price=Decimal("6000000"), sale_price=Decimal("9000000"), status="sold", sold_at=now)  # old-style
    mk(buying_price=Decimal("6000000"), clearing_cost=Decimal("2000000"), repair_cost=Decimal("250000.50"),
       sale_price=Decimal("9500000"), status="sold", sold_at=now)
    mk(buying_price=Decimal("5000000"), transport_cost=Decimal("400000"), selling_price=Decimal("8000000"),
       status="in_stock")

    stats = c.get(reverse("car_dealer:dashboard")).context["stats"]
    # 3,000,000 + (9,500,000 - 8,250,000.50)
    assert stats["profit_this_month"] == Decimal("4249999.50")
    assert stats["total_profit"] == Decimal("4249999.50")
    assert stats["inventory_cost_basis"] == Decimal("5400000")
    assert CarDealerVehicle.objects.filter(business=business, buying_price=Decimal("6000000")).count() == 2
