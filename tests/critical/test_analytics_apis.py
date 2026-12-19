"""The shared analytics page (/app/analytics/) and every one of its data APIs
answer for every business type (pharmacy's stock overview used to 500 on
field names that do not exist on PharmacyBatch)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from inventory.business_kinds import BusinessKind
from tenants.models import Business, Membership

pytestmark = pytest.mark.critical
APIS = ["kpis", "sales_trend", "profit_trend", "payment_mix", "top_products", "top_agents",
        "stock_overview", "cost_breakdown", "alerts", "export_csv"]


def _manager_of(kind):
    user = get_user_model().objects.create_user(username=f"an-{kind}", email=f"an-{kind}@example.com",
                                                password="An-Check-2026!")
    biz = Business.objects.create(name=f"Analytics {kind}", business_kind=kind, created_by=user)
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    return user, biz


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [k.value for k in BusinessKind])
def test_analytics_page_and_apis_answer(client, kind):
    user, _ = _manager_of(kind)
    client.force_login(user)
    assert client.get("/app/analytics/").status_code == 200
    bad = [f"{a}:{r.status_code}" for a in APIS
           for r in [client.get(f"/app/analytics/api/{a}/?period=30d")] if r.status_code != 200]
    assert not bad, f"{kind}: {bad}"


@pytest.mark.django_db
def test_pharmacy_stock_overview_values(client):
    from inventory.models import MerchProduct
    from inventory.models_pharmacy import PharmacyBatch

    user, biz = _manager_of("pharmacy")
    product = MerchProduct.objects.create(business=biz, kind="pharmacy", name="Paracetamol 500mg", is_active=True)
    PharmacyBatch.objects.create(merch_product=product, business=biz, batch_number="B1", quantity=100,
                                 cost_price=Decimal("20"), selling_price=Decimal("50"),
                                 expiry_date=timezone.localdate() + timedelta(days=300))
    PharmacyBatch.objects.create(merch_product=product, business=biz, batch_number="B2", quantity=4,
                                 cost_price=Decimal("25"), selling_price=Decimal("50"),
                                 expiry_date=timezone.localdate() + timedelta(days=300))
    client.force_login(user)
    data = client.get("/app/analytics/api/stock_overview/?period=30d").json()
    overview = data.get("stock_overview", data)
    assert Decimal(str(overview["stock_value"])) == Decimal("2100")        # 100x20 + 4x25
    assert Decimal(str(overview["stock_retail_value"])) == Decimal("5200")  # 104x50
    assert overview["low_stock_count"] == 1                                  # batch B2 (4 left)
