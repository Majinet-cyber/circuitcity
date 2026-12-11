import pytest


@pytest.fixture(scope="module", autouse=True)
def _catalog_seeded(django_db_setup, django_db_blocker):
    """The suite builds tables without migrations, so load the (idempotent) seed for these
    modules only, then remove it so other test modules still start from empty reference tables."""
    with django_db_blocker.unblock():
        from catalog.models import Brand, Category, Template
        from catalog.seed import seed_catalog, seed_vehicles
        from inventory.models_car_dealer import CarMake, CarModel

        seed_catalog()
        seed_vehicles()
        yield
        Template.objects.all().delete()
        Brand.objects.all().delete()
        for depth in range(3):
            Category.objects.filter(children__isnull=True).delete()
        Category.objects.all().delete()
        CarModel.objects.all().delete()
        CarMake.objects.all().delete()
