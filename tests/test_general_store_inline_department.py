"""General Store: a merchant adds their first (or another) department from the
product form, without a trip to settings. Only enables/creates; never disables."""
import pytest
from django.urls import reverse

from inventory.business_kinds import BusinessKind
from inventory.mixed_retail_seed import get_departments_for_business, seed_mixed_retail_catalog
from inventory.models_mixed_retail import RetailBusinessDepartment, RetailDepartment, RetailProduct

pytestmark = pytest.mark.django_db


@pytest.fixture
def store():
    from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client

    seed_mixed_retail_catalog()
    user, business, location = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    return setup_authenticated_client(user, business, location), business


def test_form_offers_departments_inline_instead_of_warning(store):
    c, business = store
    RetailBusinessDepartment.objects.filter(business=business).update(is_enabled=False)
    r = c.get(reverse("mixed_retail:product_add"))
    html = r.content.decode()
    assert r.status_code == 200
    assert "No departments enabled yet" not in html and "Enable departments first" not in html
    assert 'data-testid="first-department"' in html and "Office &amp; Stationery" in html
    assert "Motor Oils &amp; Lubricants" in html


def test_enable_seeded_department_by_slug(store):
    c, business = store
    r = c.post(reverse("mixed_retail:api_department_enable"), {"slug": "motor-oils-lubricants"})
    data = r.json()
    assert r.status_code == 200 and data["ok"] and data["department"]["name"] == "Motor Oils & Lubricants"
    assert any(cat["name"] == "Engine Oil" for cat in data["department"]["categories"])
    assert any(d.slug == "motor-oils-lubricants" for d in get_departments_for_business(business))
    # idempotent
    assert c.post(reverse("mixed_retail:api_department_enable"), {"slug": "motor-oils-lubricants"}).json()["ok"]
    assert RetailBusinessDepartment.objects.filter(business=business, department__slug="motor-oils-lubricants").count() == 1


def test_custom_department_is_private_and_not_duplicated(store):
    c, business = store
    url = reverse("mixed_retail:api_department_enable")
    d1 = c.post(url, {"name": "Bicycle spares"}).json()["department"]
    d2 = c.post(url, {"name": "Bicycle spares"}).json()["department"]
    assert d1["id"] == d2["id"]
    assert RetailDepartment.objects.get(pk=d1["id"]).business == business


def test_cannot_enable_another_business_custom_department(store):
    from tests.critical.conftest import bootstrap_business_with_user

    c, business = store
    _, other, _ = bootstrap_business_with_user(BusinessKind.MIXED_RETAIL, role="MANAGER")
    theirs = RetailDepartment.objects.create(business=other, name="Secret", slug="secret", is_enabled=False)
    r = c.post(reverse("mixed_retail:api_department_enable"), {"dept_id": theirs.pk})
    assert r.status_code == 404
    theirs.refresh_from_db()
    assert theirs.is_enabled is False


def test_product_saves_with_new_department_and_without_one(store):
    c, business = store
    dept = c.post(reverse("mixed_retail:api_department_enable"), {"slug": "office-stationery"}).json()["department"]
    c.post(reverse("mixed_retail:product_add"), {"name": "A4 printing paper 80gsm", "department_id": dept["id"],
                                                 "cost_price": "6500", "selling_price": "8000",
                                                 "stock_quantity": "10", "unit": "pcs"})
    p = RetailProduct.objects.get(business=business, name="A4 printing paper 80gsm")
    assert p.department_id == dept["id"]
    c.post(reverse("mixed_retail:product_add"), {"name": "Custom thing", "cost_price": "1", "selling_price": "2",
                                                 "stock_quantity": "1", "unit": "pcs"})
    assert RetailProduct.objects.get(business=business, name="Custom thing").department_id is None


def test_requires_login(client):
    assert client.post(reverse("mixed_retail:api_department_enable"), {"slug": "electronics"}).status_code in (302, 403)
