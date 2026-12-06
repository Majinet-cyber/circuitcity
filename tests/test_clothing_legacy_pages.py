"""Old /clothing/ stock pages render and archive/restore land on a real page."""
import pytest
from decimal import Decimal

from inventory.business_kinds import BusinessKind
from inventory.models import MerchProduct
from tests.critical.conftest import bootstrap_business_with_user, setup_authenticated_client


@pytest.fixture
def shop(db):
    user, business, location = bootstrap_business_with_user(BusinessKind.CLOTHING, role="MANAGER")
    return business, setup_authenticated_client(user, business, location)


def test_stock_archive_restore_and_sales_pages(shop):
    business, client = shop
    p = MerchProduct.objects.create(business=business, name="Denim Jacket", kind=BusinessKind.CLOTHING,
                                    price_per_bottle=Decimal("30000"), is_active=True)
    r = client.get("/clothing/stock/")
    assert r.status_code == 200 and b"Denim Jacket" in r.content
    r = client.post(f"/clothing/product/{p.pk}/archive/")
    assert r.status_code == 302 and r["Location"].endswith("/clothing/stock/")
    p.refresh_from_db()
    assert p.is_archived
    r = client.get("/clothing/stock/archived/")
    assert r.status_code == 200 and b"Denim Jacket" in r.content and b"Restore" in r.content
    client.post(f"/clothing/product/{p.pk}/restore/")
    p.refresh_from_db()
    assert not p.is_archived
    r = client.get("/clothing/sales/")
    assert r.status_code == 302 and r["Location"].endswith("/verticals/clothing/sales/")
