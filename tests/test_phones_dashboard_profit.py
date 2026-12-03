# tests/test_phones_dashboard_profit.py
"""
Tests for profit and payment mix on phones dashboard.
"""
import pytest
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from tenants.models import Business, Membership
from inventory.models import Product, Location
from inventory.models import MerchProduct, InventoryItem
from sales.models import Sale, PaymentMethod
from wallet.models import WalletTransaction, Ledger, TxnType

User = get_user_model()


@pytest.mark.django_db
class TestPhonesDashboardProfit(TestCase):
    """Test profit and payment mix on phones dashboard."""

    def setUp(self):
        """Set up test fixtures."""
        # Create business
        self.business = Business.objects.create(
            name="Test Phone Shop",
            business_kind="PHONES",
            slug="test-phone-shop",
        )
        
        # Create location
        # The business's default location (created with it): the manager's pages are scoped to it
        self.location = (Location.objects.filter(business=self.business).order_by("-is_default", "pk").first()
                         or Location.objects.create(business=self.business, name="Main Store"))
        
        # Create manager user
        self.manager = User.objects.create_user(
            username="manager@test.com",
            email="manager@test.com",
            password="testpass123",
        )
        
        # Create manager membership
        self.manager_membership = Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="MANAGER",
            status="ACTIVE",
        )
        
        # Create product
        # Phones stock (InventoryItem) points at the global phone catalogue Product
        self.product = Product.objects.create(
            brand="Samsung",
            model="Galaxy S21",
        )
        
        self.client = Client()
        
    def test_dashboard_shows_profit_with_sales(self):
        """Test dashboard shows profit when there are sales."""
        # Create some inventory items and sales
        for i in range(3):
            item = InventoryItem.objects.create(
                business=self.business,
                product=self.product,
                current_location=self.location,
                imei=f"351000000000{i:03d}",  # InventoryItem is keyed by IMEI
                order_price=Decimal("500.00"),
                selling_price=Decimal("750.00"),
                status="SOLD",
                sold_at=timezone.now(),  # InventoryItem.sold_at is a DateTimeField
            )
            
            Sale.objects.create(
                item=item,
                agent=self.manager,
                location=self.location,
                sold_at=timezone.localdate(),
                price=Decimal("750.00"),
                payment_method=PaymentMethod.CASH,
            )
        
        # Add some costs
        WalletTransaction.objects.create(
            business=self.business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_ONCE_OFF,
            amount=Decimal("-100.00"),
            note="Test cost",
            effective_date=timezone.localdate(),
        )
        
        # Login and access dashboard
        self.client.login(username="manager@test.com", password="testpass123")
        
        # Set active business in session
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        response = self.client.get(reverse('inventory_verticals:phones_dashboard'))
        
        # Should return 200
        self.assertEqual(response.status_code, 200)
        
        # Profit = revenue - cost of the phones sold - business costs
        kpis = response.context['dashboard_kpis']
        self.assertEqual(kpis['revenue'], Decimal("2250.00"))         # 3 x 750
        self.assertEqual(kpis['cost_of_goods'], Decimal("1500.00"))   # 3 x 500
        self.assertEqual(kpis['business_costs'], Decimal("100.00"))
        self.assertEqual(kpis['total_costs'], Decimal("1600.00"))
        self.assertEqual(kpis['profit'], Decimal("650.00"))
        
    def test_dashboard_shows_payment_mix(self):
        """Test dashboard shows payment mix breakdown."""
        # Create sales with different payment methods
        payment_data = [
            (PaymentMethod.CASH, Decimal("500.00")),
            (PaymentMethod.CASH, Decimal("600.00")),
            (PaymentMethod.BANK, Decimal("700.00")),
            (PaymentMethod.MOBILE_MONEY, Decimal("800.00")),
        ]
        
        for i, (method, price) in enumerate(payment_data):
            item = InventoryItem.objects.create(
                business=self.business,
                product=self.product,
                current_location=self.location,
                imei=f"352000000000{i:03d}",  # InventoryItem is keyed by IMEI
                order_price=Decimal("300.00"),
                selling_price=price,
                payment_method=method,  # the dashboard's payment mix reads the phone record
                status="SOLD",
                sold_at=timezone.now(),  # InventoryItem.sold_at is a DateTimeField
            )
            
            Sale.objects.create(
                item=item,
                agent=self.manager,
                location=self.location,
                sold_at=timezone.localdate(),
                price=price,
                payment_method=method,
            )
        
        # Login and access dashboard
        self.client.login(username="manager@test.com", password="testpass123")
        
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        response = self.client.get(reverse('inventory_verticals:phones_dashboard'))
        
        # Payment mix is part of dashboard_kpis: one row per method, summing to revenue
        kpis = response.context['dashboard_kpis']
        payment_mix = {row['method_code']: row['amount'] for row in kpis['payment_mix']}
        self.assertEqual(payment_mix['CASH'], Decimal("1100.00"))  # 500 + 600
        self.assertEqual(payment_mix['BANK'], Decimal("700.00"))
        self.assertEqual(payment_mix['MOBILE_MONEY'], Decimal("800.00"))
        self.assertEqual(sum(payment_mix.values()), Decimal("2600.00"))
        self.assertEqual(kpis['revenue'], Decimal("2600.00"))
        
    def test_dashboard_works_with_no_sales(self):
        """Test dashboard still works when there are no sales."""
        self.client.login(username="manager@test.com", password="testpass123")
        
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        response = self.client.get(reverse('inventory_verticals:phones_dashboard'))
        
        # Should still return 200
        self.assertEqual(response.status_code, 200)
        
        # Profit should be 0 or negative (just costs)
        self.assertLessEqual(response.context['dashboard_kpis']['profit'], Decimal("0.00"))
        
    def test_profit_calculation_accuracy(self):
        """Test that profit calculation is accurate."""
        # Create 5 sales
        for i in range(5):
            item = InventoryItem.objects.create(
                business=self.business,
                product=self.product,
                current_location=self.location,
                imei=f"353000000000{i:03d}",  # InventoryItem is keyed by IMEI
                order_price=Decimal("400.00"),
                selling_price=Decimal("600.00"),
                status="SOLD",
                sold_at=timezone.now(),  # InventoryItem.sold_at is a DateTimeField
            )
            
            Sale.objects.create(
                item=item,
                agent=self.manager,
                location=self.location,
                sold_at=timezone.localdate(),
                price=Decimal("600.00"),
                payment_method=PaymentMethod.CASH,
            )
        
        # Add recurring cost
        WalletTransaction.objects.create(
            business=self.business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_RECURRING,
            amount=Decimal("-200.00"),
            note="Monthly rent",
            effective_from=timezone.localdate().replace(day=1),
            is_recurring=True,
        )
        
        # Add once-off cost
        WalletTransaction.objects.create(
            business=self.business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_ONCE_OFF,
            amount=Decimal("-150.00"),
            note="Equipment purchase",
            effective_date=timezone.localdate(),
            is_recurring=False,
        )
        
        self.client.login(username="manager@test.com", password="testpass123")
        
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        response = self.client.get(reverse('inventory_verticals:phones_dashboard'))
        
        # Revenue: 5 * 600 = 3000
        kpis = response.context['dashboard_kpis']
        self.assertEqual(kpis['revenue'], Decimal("3000.00"))         # 5 x 600
        self.assertEqual(kpis['cost_of_goods'], Decimal("2000.00"))   # 5 x 400
        self.assertEqual(kpis['business_costs'], Decimal("350.00"))   # 200 + 150
        self.assertEqual(kpis['profit'], Decimal("650.00"))           # 3000 - 2000 - 350
        # Profit margin: 650 / 3000 = 21.67%
        self.assertAlmostEqual(float(kpis['profit_margin']), 21.67, places=1)

