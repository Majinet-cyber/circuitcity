# tests/test_phones_premium_dashboard.py
"""
Tests for the premium PHONES dashboard with KPIs, business panel, and charts.
"""
import pytest
from decimal import Decimal
from datetime import timedelta

from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.urls import reverse

from tenants.models import Business, Membership
from inventory.models import InventoryItem, Product, Location
from inventory.business_kinds import BusinessKind

User = get_user_model()


@pytest.mark.django_db
class TestPhonesPremiumDashboard(TestCase):
    """Test the premium PHONES dashboard KPIs and metrics"""
    
    def setUp(self):
        """Set up test data"""
        # Create business
        self.business = Business.objects.create(
            name="Test Phones Store",
            kind=BusinessKind.PHONES,
            is_active=True
        )
        
        # Create location
        self.location = Location.objects.create(
            business=self.business,
            name="Main Store",
            is_default=True
        )
        
        # Create manager
        self.manager = User.objects.create_user(
            username="manager@test.com",
            email="manager@test.com",
            password="testpass123"
        )
        
        # Create membership
        self.membership = Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="manager"
        )
        
        # Create agent
        self.agent = User.objects.create_user(
            username="agent@test.com",
            email="agent@test.com",
            password="testpass123"
        )
        
        Membership.objects.create(
            user=self.agent,
            business=self.business,
            role="agent"
        )
        
        # Create product
        self.product = Product.objects.create(
            code="TECNO_SPARK40_4_128",
            name="TECNO Spark 40",
            brand="TECNO",
            model="Spark 40",
            variant="4+128",
            cost_price=Decimal("450000.00"),
            sale_price=Decimal("550000.00")
        )
        
        self.client = Client()
    
    # The phones dashboard (inventory_verticals:phones_dashboard; /inventory/dashboard/
    # forwards there) exposes its figures as dashboard_kpis / fast_models / top_agents.
    # It replaced the older "premium" panel (phones_kpis, business_panel, ...); the
    # same numbers are checked against it here.

    def _next_imei(self):
        self._imei_seq = getattr(self, "_imei_seq", 0) + 1
        return self._imei_seq

    def _sold(self, n, when, product=None, agent="default", price="550000.00", cost="450000.00", prefix="12345678"):
        for i in range(n):
            InventoryItem.objects.create(
                business=self.business, imei=f"{prefix}{self._next_imei():07d}",
                product=product or self.product, current_location=self.location,
                assigned_agent=self.agent if agent == "default" else agent,
                order_price=Decimal(cost), selling_price=Decimal(price), status="SOLD", sold_at=when)

    def _dashboard(self, range_key):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("inventory_verticals:phones_dashboard") + f"?range={range_key}")
        self.assertEqual(response.status_code, 200)
        return response

    def test_dashboard_shows_today_kpis(self):
        self._sold(3, timezone.now())
        kpis = self._dashboard("today").context["dashboard_kpis"]
        self.assertEqual(kpis["units_sold"], 3)
        self.assertEqual(kpis["revenue"], Decimal("1650000.00"))  # 3 x 550,000
        self.assertEqual(kpis["revenue"] - kpis["cost_of_goods"], Decimal("300000.00"))  # 3 x 100k gross

    def test_dashboard_shows_7_day_kpis(self):
        now = timezone.now()
        for day in range(7):
            self._sold(2, now - timedelta(days=day), prefix=f"1234{day:02d}56")
        kpis = self._dashboard("7d").context["dashboard_kpis"]
        self.assertEqual(kpis["units_sold"], 14)  # 7 days x 2
        self.assertEqual(kpis["revenue"], Decimal("7700000.00"))  # 14 x 550k

    def test_dashboard_shows_stock_on_hand(self):
        for i in range(5):
            InventoryItem.objects.create(
                business=self.business, imei=f"99999999999999{i}", product=self.product,
                current_location=self.location, order_price=Decimal("450000.00"),
                selling_price=Decimal("550000.00"), status="IN_STOCK")
        kpis = self._dashboard("mtd").context["dashboard_kpis"]
        self.assertEqual(kpis["stock_on_hand"], 5)
        self.assertEqual(kpis["stock_cost_value"], Decimal("2250000.00"))  # 5 x 450k
        self.assertEqual(kpis["stock_selling_value"], Decimal("2750000.00"))  # 5 x 550k
        self.assertEqual(kpis["stock_potential_profit"], Decimal("500000.00"))  # 5 x 100k

    def test_dashboard_shows_business_panel_metrics(self):
        """Average selling price and gross profit per unit over the period."""
        now = timezone.now()
        for i in range(10):
            self._sold(1, now - timedelta(days=i), prefix=f"88{i:02d}8888")
        kpis = self._dashboard("30d").context["dashboard_kpis"]
        self.assertEqual(kpis["units_sold"], 10)
        self.assertEqual(kpis["revenue"] / kpis["units_sold"], Decimal("550000.00"))
        self.assertEqual((kpis["revenue"] - kpis["cost_of_goods"]) / kpis["units_sold"], Decimal("100000.00"))

    def test_dashboard_shows_fast_moving_models(self):
        now = timezone.now()
        product2 = Product.objects.create(code="ITEL_A90_3_128", name="ITEL A90", brand="ITEL", model="A90",
                                          variant="3+128", cost_price=Decimal("350000.00"),
                                          sale_price=Decimal("450000.00"))
        for i in range(8):
            self._sold(1, now - timedelta(days=i), prefix=f"11{i:02d}1111")
        for i in range(3):
            self._sold(1, now - timedelta(days=i), product=product2, price="450000.00", cost="350000.00",
                       prefix=f"22{i:02d}2222")
        fast = self._dashboard("30d").context["fast_models"]
        self.assertEqual([(m["brand"], m["model"], m["units"]) for m in fast[:2]],
                         [("TECNO", "Spark 40", 8), ("ITEL", "A90", 3)])

    def test_dashboard_shows_top_agents(self):
        now = timezone.now()
        agent2 = User.objects.create_user(username="agent2@test.com", email="agent2@test.com",
                                          password="testpass123")
        Membership.objects.create(user=agent2, business=self.business, role="agent")
        for i in range(10):
            self._sold(1, now - timedelta(days=i), prefix=f"33{i:02d}3333")
        for i in range(5):
            self._sold(1, now - timedelta(days=i), agent=agent2, prefix=f"44{i:02d}4444")
        top = self._dashboard("30d").context["top_agents"]
        self.assertEqual([(a["units"], a["revenue"]) for a in top[:2]],
                         [(10, Decimal("5500000.00")), (5, Decimal("2750000.00"))])


@pytest.mark.django_db
def test_phones_sidebar_includes_scan_and_sell():
    """
    Test that PHONES vertical sidebar includes the "Sell" link to the one-screen sell page.
    """
    from inventory.utils_verticals import get_vertical_sidebar_items
    
    # Get PHONES sidebar items
    sidebar_items = get_vertical_sidebar_items("phones")
    
    # Find the Sell item (on the main menu, not tucked away on Settings & tools)
    scan_sell_item = next(
        (item for item in sidebar_items if item.get("key") == "sell" and not item.get("hub_only")),
        None
    )

    # Should exist
    assert scan_sell_item is not None, "Sell should be in PHONES sidebar"
    assert scan_sell_item["label"] == "Sell"
    
    # Should point to the one-screen sell page
    assert scan_sell_item["url"] == "inventory:phone_pos"
    
    # Should be in MAIN section
    assert scan_sell_item["section"] == "MAIN"
    
    # Should not require manager
    assert scan_sell_item.get("require_manager", False) is False


@pytest.mark.django_db
def test_phone_sale_wizard_url_resolves(client, django_user_model):
    """
    Test that the phone sale wizard URL is accessible.
    """
    # Create business
    business = Business.objects.create(
        name="Test Phones Wizard",
        kind=BusinessKind.PHONES,
        is_active=True
    )
    
    # Create location
    Location.objects.create(
        business=business,
        name="Wizard Store",
        is_default=True
    )
    
    # Create user
    user = django_user_model.objects.create_user(
        username="wizard_user",
        password="wizard_pass",
        email="wizard@test.com",
    )
    Membership.objects.create(
        user=user,
        business=business,
        role="MANAGER",
        status="ACTIVE"
    )
    
    # Login and activate business
    client.login(username="wizard_user", password="wizard_pass")
    session = client.session
    session["active_business_id"] = business.id
    session.save()
    
    # Hit phone sale wizard URL
    response = client.get(reverse("inventory:phone_sale_wizard"))
    
    # Should return 200 (page exists)
    assert response.status_code == 200, f"Expected 200, got {response.status_code}"
