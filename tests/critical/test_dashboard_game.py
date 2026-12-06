"""The dashboard game layer reports real numbers for phones and liquor."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from inventory.models import InventoryItem, Location, MerchProduct, Product
from inventory.models_verticals import LiquorSale, MonthlySalesTarget
from inventory.services.dashboard_game import game_summary
from tenants.models import Business, Membership

pytestmark = pytest.mark.critical
D = Decimal


def _biz(kind):
    User = get_user_model()
    m = User.objects.create_user(username=f"g-m-{kind}", email=f"g-m-{kind}@example.com", password="G-pass-2026!",
                                 first_name="Mary", last_name="Banda")
    a = User.objects.create_user(username=f"g-a-{kind}", email=f"g-a-{kind}@example.com", password="G-pass-2026!",
                                 first_name="John", last_name="Phiri")
    b = Business.objects.create(name=f"Game {kind}", business_kind=kind, created_by=m)
    Membership.objects.create(user=m, business=b, role="MANAGER", status="ACTIVE")
    Membership.objects.create(user=a, business=b, role="AGENT", status="ACTIVE")
    loc = Location.objects.filter(business=b).first() or Location.objects.create(business=b, name="Main")
    return b, m, a, loc


def _at(days_ago):
    return timezone.now() - timedelta(days=days_ago)


@pytest.mark.django_db
def test_liquor_streak_today_target_leaderboard():
    b, m, a, _ = _biz("liquor")
    p = MerchProduct.objects.create(business=b, kind="liquor", name="Game Lager", category="beer", is_active=True)

    def sell(days_ago, qty, who):
        LiquorSale.objects.create(business=b, product=p, unit="bottle", quantity=qty, unit_price=D("1000"),
                                  total_price=D("1000") * qty, payment_method="cash", sold_by=who,
                                  sold_at=_at(days_ago))

    today = timezone.localdate()
    for d in range(4):                       # today and the 3 days before: 4-day streak
        sell(d, 2, a)
    sell(0, 5, m)                            # today: 2 + 5 units
    sell(6, 1, a)                            # gap on day 4-5 ends the streak there
    MonthlySalesTarget.objects.create(business=b, vertical="liquor", year=today.year, month=today.month,
                                      target_revenue=D("20000"))

    g = game_summary(business=b, vertical="liquor")
    assert g["today"]["units"] == 7 and g["today"]["revenue"] == D("7000")
    assert g["today"]["yesterday"] == D("2000") and g["today"]["vs_yesterday"] == 250
    assert g["streak"] == 4
    assert g["target"]["source"] == "set" and g["target"]["amount"] == D("20000")
    assert g["month"]["revenue"] == sum(
        (D("1000") * q for d, q in ((0, 2), (1, 2), (2, 2), (3, 2), (0, 5), (6, 1))
         if (today - timedelta(days=d)).month == today.month), D("0"))
    assert len(g["strip"]) == 14 and g["strip"][-1]["is_today"] and all(s["height"] >= 6 for s in g["strip"])
    names = [r["name"] for r in g["leaderboard"]]
    assert set(names) <= {"John Phiri", "Mary Banda"} and names
    assert g["milestones"][0]["earned"]                      # earned ones first
    assert any(not x["earned"] for x in g["milestones"])     # always something to aim for

    mine = game_summary(business=b, vertical="liquor", agent=m)
    assert mine["scope"] == "agent" and mine["today"]["units"] == 5 and mine["streak"] == 1


@pytest.mark.django_db
def test_phones_auto_target_from_last_month_and_empty_business_has_no_blanks():
    b, m, a, loc = _biz("phones")
    g = game_summary(business=b, vertical="phones")
    assert g["today"]["units"] == 0 and g["streak"] == 0
    assert g["target"]["source"] == "none"
    assert len(g["strip"]) == 14 and all(s["height"] == 6 for s in g["strip"])
    assert g["level"]["name"] == "Starter" and g["level"]["next"] == "Bronze"
    assert g["milestones"] and not g["milestones"][0]["earned"]

    today = timezone.localdate()
    last_month_day = today.replace(day=1) - timedelta(days=3)
    product = Product.objects.create(brand="TECNO", model="Spark 40", variant="4+128")
    for i in range(2):
        InventoryItem.objects.create(business=b, product=product, imei=f"35209900176150{i}", current_location=loc,
                                     order_price=D("400000"), selling_price=D("500000"), status="SOLD",
                                     sold_by=a, sold_at=timezone.make_aware(
                                         timezone.datetime.combine(last_month_day, timezone.datetime.min.time())
                                         + timedelta(hours=12)))
    g = game_summary(business=b, vertical="phones")
    assert g["target"]["source"] == "auto" and g["target"]["amount"] == D("1100000")  # last month 1.0M + 10%
    assert g["level"]["name"] == "Bronze"                                             # 1.0M lifetime


@pytest.mark.django_db
@pytest.mark.parametrize("kind,url", [("liquor", "/verticals/liquor/dashboard/"),
                                      ("phones", "/inventory/verticals/phones/")])
def test_dashboards_render_game_panel_and_keep_quotes(client, kind, url):
    b, m, a, _ = _biz(kind)
    for user, who in ((m, "manager"), (a, "agent")):
        client.force_login(user)
        r = client.get(url)
        assert r.status_code == 200, (who, r.status_code)
        html = r.content.decode()
        assert 'data-testid="home-compact"' in html, who            # compact home (today, actions, target, rows)
        assert 'data-testid="home-start-selling"' in html, who
        assert r.context["game"]["scope"] == ("business" if who == "manager" else "agent")
        assert ('name="amount"' in html) == (who == "manager")   # only managers set the target
        client.logout()


@pytest.mark.django_db
def test_manager_sets_month_target_agent_cannot(client):
    b, m, a, _ = _biz("liquor")
    client.force_login(a)
    assert client.post("/inventory/dashboard-game/target/", {"amount": "500000"}).status_code == 403
    client.force_login(m)
    r = client.post("/inventory/dashboard-game/target/", {"amount": "1,500,000", "next": "/verticals/liquor/dashboard/"})
    assert r.status_code == 302 and r.url == "/verticals/liquor/dashboard/"
    g = game_summary(business=b, vertical="liquor")
    assert g["target"]["source"] == "set" and g["target"]["amount"] == D("1500000")


@pytest.mark.django_db
def test_phones_leaderboard_falls_back_to_assigned_agent():
    b, m, a, loc = _biz("phones")
    product = Product.objects.create(brand="ITEL", model="A90", variant="3+128")
    InventoryItem.objects.create(business=b, product=product, imei="352099001761600", current_location=loc,
                                 order_price=D("100000"), selling_price=D("150000"), status="SOLD",
                                 assigned_agent=a, sold_at=timezone.now())   # no sold_by (older record)
    board = game_summary(business=b, vertical="phones")["leaderboard"]
    assert [(r["name"], r["units"]) for r in board] == [("John Phiri", 1)]
