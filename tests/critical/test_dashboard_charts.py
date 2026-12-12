"""
Dashboard charts must draw.

1. Browsers expose every element with an id as a window global, so
   `window.salesTrendChart` is the <canvas id="salesTrendChart"> itself.
   Code that did `if (window.X) window.X.destroy()` threw before drawing and
   every chart showed "Couldn't load chart data". No template may call
   .destroy() on a window global that is also an element id.
2. The chart APIs answer JSON the page can draw, and top models are labelled
   "Brand Model" even when the product name is blank.
"""
import re
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from inventory.models import InventoryItem, Location, Product
from tenants.models import Business, Membership

pytestmark = pytest.mark.critical

DESTROY = re.compile(r"window\.([A-Za-z_$][\w$]*)\.destroy\(")


def test_no_chart_variable_shadowed_by_element_id():
    root = Path(settings.BASE_DIR)
    clashes = []
    for path in list(root.glob("templates/**/*.html")) + list(root.glob("*/templates/**/*.html")) \
            + list(root.glob("static/js/**/*.js")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for name in set(DESTROY.findall(text)):
            if re.search(r"""id=["']%s["']""" % re.escape(name), text):
                clashes.append(f"{path.relative_to(root)}: window.{name}")
    assert not clashes, "window.<id> is the element, not a chart:\n" + "\n".join(clashes)


@pytest.mark.django_db
def test_chart_apis_return_drawable_data_with_brand_model_labels(client):
    user = get_user_model().objects.create_user(username="chart-m", email="chart-m@example.com",
                                                password="Chart-Check-2026!")
    biz = Business.objects.create(name="Chart Check Phones", business_kind="phones", created_by=user)
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    loc = Location.objects.filter(business=biz).order_by("-is_default", "pk").first() or \
        Location.objects.create(business=biz, name="Main")
    product = Product.objects.create(brand="TECNO", model="Spark 40", variant="4+128", name="")  # blank name
    for i in range(3):
        InventoryItem.objects.create(business=biz, product=product, imei=f"35209900176140{i}",
                                     current_location=loc, order_price=Decimal("450000"),
                                     selling_price=Decimal("550000"), status="SOLD", sold_at=timezone.now())
    client.force_login(user)

    top = client.get("/dashboard/api/top-models/?period=month")
    assert top.status_code == 200
    assert top.json() == {"labels": ["TECNO Spark 40"], "values": [3]}

    trend = client.get("/dashboard/api/sales-trend/?period=30d&metric=amount")
    assert trend.status_code == 200
    data = trend.json()
    assert len(data["labels"]) == len(data["values"]) and sum(data["values"]) > 0
