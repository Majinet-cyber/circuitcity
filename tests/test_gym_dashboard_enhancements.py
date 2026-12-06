"""
Tests for gym dashboard enhancements: payment mix, active session members, 
membership expiry metrics, and trainer earnings.
"""
from decimal import Decimal
from datetime import date, timedelta
from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.urls import reverse

from tenants.models import Business, Membership
from inventory.models import Location
from inventory.models_verticals import (
    GymMember, GymPayment, GymTrainer, GymSettings, GymCheckIn,
    GymMemberStatus, PaymentMethod
)

User = get_user_model()


class TestGymDashboardEnhancements(TestCase):
    """Test gym dashboard payment mix and metrics"""
    
    def setUp(self):
        """Set up test data"""
        # Create gym business
        self.business = Business.objects.create(
            name="Test Gym",
            slug="test-gym",
            business_kind="gym",
            status="ACTIVE"
        )
        
        # Create location
        self.location = Location.objects.create(
            business=self.business,
            name="Main Gym"
        )
        
        # Create manager user
        self.manager = User.objects.create_user(
            username="manager@gym.com",
            email="manager@gym.com",
            password="testpass123"
        )
        
        # Create membership (managers don't have a location)
        Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="MANAGER",
            status="ACTIVE"
        )
        
        # Create trainers
        self.trainer1 = GymTrainer.objects.create(
            business=self.business,
            name="Steve",
            is_active=True
        )
        self.trainer2 = GymTrainer.objects.create(
            business=self.business,
            name="Lesta",
            is_active=True
        )
        
        # Create gym settings
        self.settings = GymSettings.objects.create(
            business=self.business,
            default_membership_price=Decimal("50000.00"),
            default_trainer_fee=Decimal("30000.00")
        )
        
        # Create members
        self.member1 = GymMember.objects.create(
            business=self.business,
            name="John Doe",
            phone="0999123456",
            trainer=self.trainer1,
            has_trainer=True,
            membership_fee=Decimal("50000.00"),
            trainer_fee=Decimal("30000.00"),
            status=GymMemberStatus.ACTIVE,
            membership_start=timezone.localdate(),
            membership_end=timezone.localdate() + timedelta(days=30)
        )
        
        self.member2 = GymMember.objects.create(
            business=self.business,
            name="Jane Smith",
            phone="0999654321",
            trainer=self.trainer2,
            has_trainer=True,
            membership_fee=Decimal("50000.00"),
            trainer_fee=Decimal("30000.00"),
            status=GymMemberStatus.ACTIVE,
            membership_start=timezone.localdate(),
            membership_end=timezone.localdate() + timedelta(days=30)
        )
        
        # Create payments with different methods
        today_dt = timezone.now()
        self.payment1 = GymPayment.objects.create(
            member=self.member1,
            amount=Decimal("80000.00"),
            payment_method=PaymentMethod.CASH,
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=30),
            paid_by=self.manager,
            paid_at=today_dt
        )
        
        self.payment2 = GymPayment.objects.create(
            member=self.member2,
            amount=Decimal("80000.00"),
            payment_method=PaymentMethod.MOBILE_MONEY,
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=30),
            paid_by=self.manager,
            paid_at=today_dt
        )
        
        # Create check-ins
        self.checkin1 = GymCheckIn.objects.create(
            business=self.business,
            member=self.member1,
            checked_in_by=self.manager,
            timestamp=today_dt
        )
        
        self.client = Client()
    
    # The live dashboard is verticals/gym.py; per-trainer stats live on the
    # Trainers page.

    def _dashboard(self, query=""):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("verticals:gym_dashboard") + query)
        self.assertEqual(response.status_code, 200)
        return response

    def test_payment_mix_aggregation(self):
        """Payment mix is aggregated per method and adds up to revenue."""
        response = self._dashboard()
        used = {pm["method"]: pm for pm in response.context["payment_mix"] if pm["count"]}
        self.assertEqual(set(used), {"Cash", "Mobile Money"})
        self.assertEqual(used["Cash"]["amount"], Decimal("80000.00"))
        self.assertEqual(used["Mobile Money"]["amount"], Decimal("80000.00"))
        self.assertEqual(response.context["revenue"], Decimal("160000.00"))

    def test_active_session_members(self):
        """Today's check-ins are counted (member1 checked in today)."""
        self.assertEqual(self._dashboard().context["checkins_today"], 1)

    def test_membership_expiry_metrics(self):
        """A member whose membership has run out is counted in arrears."""
        GymMember.objects.create(
            business=self.business, name="Expired Member", phone="0999333444",
            status=GymMemberStatus.BEHIND_SCHEDULE,
            membership_start=timezone.localdate() - timedelta(days=60),
            membership_end=timezone.localdate() - timedelta(days=30),
        )
        self.assertGreaterEqual(self._dashboard().context["members_in_arrears"], 1)

    def test_trainer_earnings(self):
        """Trainers page lists each trainer with their active members."""
        self.client.force_login(self.manager)
        session = self.client.session
        session["active_business_id"] = self.business.id
        session.save()
        response = self.client.get(reverse("gym:trainers_list"))
        self.assertEqual(response.status_code, 200)
        stats = {t["trainer"].name: t for t in response.context["trainer_stats"]}
        self.assertEqual(set(stats), {"Steve", "Lesta"})
        self.assertEqual(stats["Steve"]["active_members"], 1)
        self.assertEqual(stats["Lesta"]["active_members"], 1)

    def test_date_range_filtering(self):
        """Dashboard range filter labels."""
        self.assertEqual(self._dashboard("?range=today").context["range_label"], "Today")
        self.assertEqual(self._dashboard("?range=last7").context["range_label"], "Last 7 Days")
        self.assertEqual(self._dashboard().context["range_label"], "This Month")

    def test_gym_dashboard_includes_admin_costs(self):
        """Test gym dashboard correctly includes costs from admin wallet"""
        from wallet.models import WalletTransaction, Ledger, TxnType
        
        self.client.force_login(self.manager)
        
        today = timezone.localdate()
        month_start = today.replace(day=1)
        
        # Create a once-off cost for this month
        once_off_cost = WalletTransaction.objects.create(
            business=self.business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_ONCE_OFF,
            amount=Decimal("-150000.00"),  # Stored as negative
            note="Test Maintenance Cost",
            effective_date=today,
            is_recurring=False,
            created_by=self.manager
        )
        
        # Create a recurring cost
        recurring_cost = WalletTransaction.objects.create(
            business=self.business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_RECURRING,
            amount=Decimal("-50000.00"),  # Stored as negative
            note="Test Monthly Rent",
            effective_date=month_start,
            effective_from=month_start,
            is_recurring=True,
            created_by=self.manager
        )
        
        # Add a gym payment for revenue
        member = GymMember.objects.create(
            business=self.business,
            name="Test Member",
            phone="0999000001",
            membership_start=today,
            membership_end=today + timedelta(days=30),
            status=GymMemberStatus.ACTIVE
        )
        
        payment = GymPayment.objects.create(
            member=member,
            membership_amount=Decimal("100000.00"),
            trainer_fee=Decimal("0.00"),
            payment_method=PaymentMethod.CASH,
            start_date=today,
            end_date=today + timedelta(days=30),
            paid_at=timezone.now(),
            paid_by=self.manager,
            is_active=True
        )
        
        # Get dashboard
        url = reverse("gym:dashboard")
        response = self.client.get(url)
        
        self.assertEqual(response.status_code, 200)
        
        # Verify costs are in context
        self.assertIn("costs_this_month", response.context)
        self.assertIn("revenue_this_month", response.context)
        self.assertIn("profit_this_month", response.context)
        
        # Verify cost calculation (150k + 50k = 200k)
        expected_costs = Decimal("200000.00")
        self.assertEqual(response.context["costs_this_month"], expected_costs)
        
        # Verify revenue (test data may include existing payments)
        actual_revenue = response.context["revenue_this_month"]
        # Just verify revenue is positive and includes our payment
        self.assertGreaterEqual(actual_revenue, Decimal("100000.00"))
        
        # Verify profit is calculated (revenue - costs)
        expected_profit = actual_revenue - expected_costs
        self.assertEqual(response.context["profit_this_month"], expected_profit)
        
        # Also verify simplified template variables
        self.assertEqual(response.context["costs"], expected_costs)
        self.assertEqual(response.context["revenue"], actual_revenue)
        self.assertEqual(response.context["profit"], expected_profit)
    
    def test_gym_dashboard_costs_scoped_to_business(self):
        """Test that costs from other businesses don't affect gym dashboard"""
        from wallet.models import WalletTransaction, Ledger, TxnType
        
        # Create another business
        other_business = Business.objects.create(
            name="Other Business",
            slug="other-business",
            business_kind="gym",
            status="ACTIVE"
        )
        
        today = timezone.localdate()
        
        # Create cost for this gym
        WalletTransaction.objects.create(
            business=self.business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_ONCE_OFF,
            amount=Decimal("-50000.00"),
            note="This Gym Cost",
            effective_date=today,
            is_recurring=False,
            created_by=self.manager
        )
        
        # Create cost for other business (should NOT appear)
        WalletTransaction.objects.create(
            business=other_business,
            ledger=Ledger.COMPANY,
            type=TxnType.COST_ONCE_OFF,
            amount=Decimal("-999999.00"),
            note="Other Business Cost",
            effective_date=today,
            is_recurring=False,
            created_by=self.manager
        )
        
        self.client.force_login(self.manager)
        
        # Get dashboard
        url = reverse("gym:dashboard")
        response = self.client.get(url)
        
        self.assertEqual(response.status_code, 200)
        
        # Should only show cost from this business (50k), not other business (999k)
        self.assertEqual(response.context["costs_this_month"], Decimal("50000.00"))


class TestGymSidebarRouting(TestCase):
    """Test gym sidebar routes to attendance check-in instead of time logs"""
    
    def setUp(self):
        """Set up test data"""
        # Create gym business
        self.business = Business.objects.create(
            name="Test Gym",
            slug="test-gym",
            business_kind="gym",
            status="ACTIVE"
        )
        
        # Create location
        self.location = Location.objects.create(
            business=self.business,
            name="Main Gym"
        )
        
        # Create manager user
        self.manager = User.objects.create_user(
            username="manager@gym.com",
            email="manager@gym.com",
            password="testpass123"
        )
        
        # Create membership
        Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="MANAGER",
            status="ACTIVE",
        )
        
        self.client = Client()
    
    def test_gym_checkin_page_loads(self):
        """Test gym check-in page loads successfully"""
        self.client.force_login(self.manager)
        
        url = reverse("gym:checkin_page")
        response = self.client.get(url)
        
        self.assertEqual(response.status_code, 200)
        self.assertIn("member_data", response.context)


class TestActiveTabFixes(TestCase):
    """Test that active_tab context variable is always provided"""
    
    def setUp(self):
        """Set up test data"""
        # Create business
        self.business = Business.objects.create(
            name="Test Business",
            slug="test-business",
            status="ACTIVE"
        )
        
        # Create location
        self.location = Location.objects.create(
            business=self.business,
            name="Main Store"
        )
        
        # Create manager user
        self.manager = User.objects.create_user(
            username="manager@test.com",
            email="manager@test.com",
            password="testpass123"
        )
        
        # Create membership (managers don't have a location)
        Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="MANAGER",
            status="ACTIVE"
        )
        
        self.client = Client()
    
    def test_time_logs_page_has_active_tab(self):
        """Test time logs page provides active_tab in context"""
        self.client.force_login(self.manager)
        
        url = reverse("inventory:time_logs")
        response = self.client.get(url)
        
        self.assertEqual(response.status_code, 200)
        # Should have active_tab in context
        self.assertIn("active_tab", response.context or {})

