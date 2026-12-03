# tests/test_phones_products_catalog.py
"""
Tests for the PHONES products catalog functionality.
"""
import pytest
from decimal import Decimal

from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse

from tenants.models import Business, Membership
from inventory.models import Location
from inventory.models_phone_products import PhoneProductCatalog
from inventory.business_kinds import BusinessKind
from inventory.phone_catalog_seed import (
    should_seed_phone_catalog,
    seed_phone_catalog,
    get_brands_for_business,
    get_models_for_brand,
)

User = get_user_model()


@pytest.mark.django_db
class TestPhoneProductCatalog(TestCase):
    """Test the phone products catalog model and seeding"""
    
    def setUp(self):
        """Set up test data"""
        self.business = Business.objects.create(
            name="Test Phones Store",
            kind=BusinessKind.PHONES,
            is_active=True
        )
        
        self.location = Location.objects.create(
            business=self.business,
            name="Main Store",
            is_default=True
        )
        
        self.manager = User.objects.create_user(
            username="manager@test.com",
            email="manager@test.com",
            password="testpass123"
        )
        
        Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="manager"
        )
    
    def test_should_seed_phone_catalog_for_empty_business(self):
        """Test should_seed_phone_catalog returns True for empty PHONES business"""
        result = should_seed_phone_catalog(self.business)
        self.assertTrue(result)
    
    def test_should_not_seed_phone_catalog_for_non_phones_business(self):
        """Test should_seed_phone_catalog returns False for non-PHONES business"""
        liquor_business = Business.objects.create(
            name="Liquor Store",
            kind=BusinessKind.LIQUOR,
            is_active=True
        )
        
        result = should_seed_phone_catalog(liquor_business)
        self.assertFalse(result)
    
    def test_seed_phone_catalog_creates_flagship_phones(self):
        """Test seed_phone_catalog creates all flagship phones"""
        created_count = seed_phone_catalog(self.business, created_by=self.manager)
        
        # Should create multiple products
        self.assertGreater(created_count, 0)
        
        # Check specific brands exist
        tecno_products = PhoneProductCatalog.objects.filter(
            business=self.business,
            brand="TECNO"
        )
        self.assertGreater(tecno_products.count(), 0)
        
        itel_products = PhoneProductCatalog.objects.filter(
            business=self.business,
            brand="ITEL"
        )
        self.assertGreater(itel_products.count(), 0)
        
        samsung_products = PhoneProductCatalog.objects.filter(
            business=self.business,
            brand="SAMSUNG"
        )
        self.assertGreater(samsung_products.count(), 0)
    
    def test_seed_phone_catalog_creates_specific_models(self):
        """Test seed_phone_catalog creates specific expected models"""
        seed_phone_catalog(self.business, created_by=self.manager)
        
        # Check TECNO Spark 40 exists with correct variants
        spark40_4_128 = PhoneProductCatalog.objects.filter(
            business=self.business,
            brand="TECNO",
            model_name__iexact="Spark 40",  # stored as "SPARK 40"
            ram_gb=4,
            rom_gb=128
        ).first()
        self.assertIsNotNone(spark40_4_128)
        self.assertEqual(spark40_4_128.variant_label, "4+128")
        
        spark40_8_256 = PhoneProductCatalog.objects.filter(
            business=self.business,
            brand="TECNO",
            model_name__iexact="Spark 40 Pro",  # the 8+256 Spark 40 in the wholesale list
            ram_gb=8,
            rom_gb=256
        ).first()
        self.assertIsNotNone(spark40_8_256)
        self.assertEqual(spark40_8_256.variant_label, "8+256")
        
        # Check ITEL City 100
        city100 = PhoneProductCatalog.objects.filter(
            business=self.business,
            brand="ITEL",
            model_name="City 100",
            ram_gb=4,
            rom_gb=128
        ).first()
        self.assertIsNotNone(city100)
    
    def test_get_brands_for_business(self):
        """Test get_brands_for_business returns correct brands"""
        seed_phone_catalog(self.business)
        
        brands = get_brands_for_business(self.business)
        
        # Should have TECNO, ITEL, SAMSUNG
        self.assertIn("TECNO", brands)
        self.assertIn("ITEL", brands)
        self.assertIn("SAMSUNG", brands)
    
    def test_get_models_for_brand(self):
        """Test get_models_for_brand returns correct models"""
        seed_phone_catalog(self.business)
        
        tecno_models = get_models_for_brand(self.business, "TECNO")
        
        # Should have multiple TECNO models
        self.assertGreater(len(tecno_models), 0)
        
        # Check structure
        first_model = tecno_models[0]
        self.assertIn("id", first_model)
        self.assertIn("model_name", first_model)
        self.assertIn("variant_label", first_model)
        self.assertIn("ram_gb", first_model)
        self.assertIn("rom_gb", first_model)
    
    def test_phone_product_catalog_unique_constraint(self):
        """Test PhoneProductCatalog enforces unique constraint"""
        # Create a product
        PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            created_by=self.manager
        )
        
        # Try to create duplicate
        with self.assertRaises(Exception):  # IntegrityError
            PhoneProductCatalog.objects.create(
                business=self.business,
                brand="TECNO",
                model_name="Spark 40",
                ram_gb=4,
                rom_gb=128,
                created_by=self.manager
            )
    
    def test_phone_product_catalog_auto_variant_label(self):
        """Test PhoneProductCatalog auto-generates variant_label"""
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            created_by=self.manager
        )
        
        # Should auto-generate variant_label
        self.assertEqual(product.variant_label, "4+128")


@pytest.mark.django_db
class TestPhoneProductsViews(TestCase):
    """Test the phone products catalog views"""
    
    def setUp(self):
        """Set up test data"""
        self.business = Business.objects.create(
            name="Test Phones Store",
            kind=BusinessKind.PHONES,
            is_active=True
        )
        
        self.location = Location.objects.create(
            business=self.business,
            name="Main Store",
            is_default=True
        )
        
        self.manager = User.objects.create_user(
            username="manager@test.com",
            email="manager@test.com",
            password="testpass123"
        )
        
        Membership.objects.create(
            user=self.manager,
            business=self.business,
            role="manager"
        )
        
        self.client = Client()
    
    # The products page is brand-first (inventory/add_product_phones_v2.html):
    # one panel per supported brand with the business's recent models and the
    # built-in flagship suggestions; products are added by brand + model +
    # "storage+RAM" specs. It does not seed the catalogue on first visit.

    def _login(self):
        self.client.login(username="manager@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()

    def _panels(self, response):
        return {p["config"]["display"].upper(): p for p in response.context["brands_with_models"]}

    def test_phone_products_list_auto_seeds(self):
        """An empty business still gets flagship suggestions to pick from."""
        self._login()
        self.assertEqual(PhoneProductCatalog.objects.filter(business=self.business).count(), 0)
        response = self.client.get(reverse('inventory:phone_products'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self._panels(response)["TECNO"]["flagship_models"])

    def test_phone_products_list_shows_products(self):
        seed_phone_catalog(self.business, created_by=self.manager)
        self._login()
        response = self.client.get(reverse('inventory:phone_products'))
        self.assertEqual(response.status_code, 200)
        panels = self._panels(response)
        self.assertIn("TECNO", panels)
        self.assertIn("ITEL", panels)
        self.assertTrue(panels["TECNO"]["recent_models"])

    def test_phone_products_list_filters_by_brand(self):
        """Each brand panel only lists that brand's models."""
        seed_phone_catalog(self.business, created_by=self.manager)
        self._login()
        panels = self._panels(self.client.get(reverse('inventory:phone_products')))
        self.assertTrue(all(m.brand.upper() == "TECNO" for m in panels["TECNO"]["recent_models"]))
        self.assertTrue(all(m.brand.upper() == "ITEL" for m in panels["ITEL"]["recent_models"]))

    def test_phone_product_create_success(self):
        self._login()
        # The add-product form on the products page posts back to that page
        response = self.client.post(reverse('inventory:phone_products'), {
            'brand': 'tecno',
            'model_name': 'Camon 50',
            'model_number': 'CM50',
            'specs': '256+8',            # storage + RAM
            'order_price': '480000.00',
        })
        self.assertEqual(response.status_code, 302)
        product = PhoneProductCatalog.objects.filter(
            business=self.business, brand__iexact="TECNO", model_name__iexact="Camon 50",
            ram_gb=8, rom_gb=256).first()
        self.assertIsNotNone(product)
        self.assertEqual(product.model_number, "CM50")
        self.assertEqual(product.default_cost_price, Decimal("480000.00"))

    def test_phone_product_edit_success(self):
        """Editing happens inline on the products page; the edit URL leads there."""
        seed_phone_catalog(self.business, created_by=self.manager)
        product = PhoneProductCatalog.objects.filter(business=self.business).first()
        self._login()
        response = self.client.get(reverse('inventory:phone_product_edit', args=[product.id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('inventory:phone_products'))

    def test_update_phone_product_prices_manager_success(self):
        """Test manager can update product prices"""
        # Create a product
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            variant_label="4+128",
            default_cost_price=Decimal("350000.00"),
            default_selling_price=Decimal("450000.00"),
            is_active=True
        )
        
        self.client.login(username="manager@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        # Update prices
        response = self.client.post(
            reverse('inventory:phone_product_update_prices', args=[product.id]),
            {
                'order_price': '360000',
                'selling_price': '460000'
            }
        )
        
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['ok'])
        
        # Verify prices updated
        product.refresh_from_db()
        self.assertEqual(product.default_cost_price, Decimal("360000.00"))
        self.assertEqual(product.default_selling_price, Decimal("460000.00"))
    
    def test_update_phone_product_prices_non_manager_forbidden(self):
        """Test non-manager cannot update prices (403)"""
        # Create agent user
        agent = User.objects.create_user(
            username="agent@test.com",
            email="agent@test.com",
            password="testpass123"
        )
        Membership.objects.create(
            user=agent,
            business=self.business,
            role="agent"
        )
        
        # Create a product
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            variant_label="4+128",
            default_cost_price=Decimal("350000.00"),
            default_selling_price=Decimal("450000.00"),
            is_active=True
        )
        
        self.client.login(username="agent@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        # Try to update prices
        response = self.client.post(
            reverse('inventory:phone_product_update_prices', args=[product.id]),
            {
                'order_price': '360000',
                'selling_price': '460000'
            }
        )
        
        self.assertEqual(response.status_code, 403)
        data = response.json()
        self.assertFalse(data['ok'])
        self.assertIn('Manager access required', data['error'])
        
        # Verify prices NOT updated
        product.refresh_from_db()
        self.assertEqual(product.default_cost_price, Decimal("350000.00"))
        self.assertEqual(product.default_selling_price, Decimal("450000.00"))
    
    def test_update_phone_product_prices_parses_commas(self):
        """Test price parsing handles commas and spaces"""
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            variant_label="4+128",
            default_cost_price=Decimal("350000.00"),
            default_selling_price=Decimal("450000.00"),
            is_active=True
        )
        
        self.client.login(username="manager@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        # Update with comma-separated price
        response = self.client.post(
            reverse('inventory:phone_product_update_prices', args=[product.id]),
            {
                'order_price': '3,500',
                'selling_price': '4,500'
            }
        )
        
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['ok'])
        
        # Verify prices parsed correctly
        product.refresh_from_db()
        self.assertEqual(product.default_cost_price, Decimal("3500.00"))
        self.assertEqual(product.default_selling_price, Decimal("4500.00"))
    
    def test_update_phone_product_prices_rejects_negative(self):
        """Test negative prices are rejected"""
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            variant_label="4+128",
            default_cost_price=Decimal("350000.00"),
            default_selling_price=Decimal("450000.00"),
            is_active=True
        )
        
        self.client.login(username="manager@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        # Try to update with negative price
        response = self.client.post(
            reverse('inventory:phone_product_update_prices', args=[product.id]),
            {
                'order_price': '-1000',
                'selling_price': '450000'
            }
        )
        
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertFalse(data['ok'])
        self.assertIn('negative', data['error'].lower())
        
        # Verify prices NOT updated
        product.refresh_from_db()
        self.assertEqual(product.default_cost_price, Decimal("350000.00"))
        self.assertEqual(product.default_selling_price, Decimal("450000.00"))
    
    def test_update_phone_product_prices_allows_below_cost(self):
        """Test selling price below order price is allowed (with warning)"""
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            variant_label="4+128",
            default_cost_price=Decimal("350000.00"),
            default_selling_price=Decimal("450000.00"),
            is_active=True
        )
        
        self.client.login(username="manager@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        # Update with selling price below cost (clearance sale)
        response = self.client.post(
            reverse('inventory:phone_product_update_prices', args=[product.id]),
            {
                'order_price': '350000',
                'selling_price': '300000'  # Below cost
            }
        )
        
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['ok'])
        self.assertIn('warning', data)  # Should have warning
        
        # Verify prices updated (even though selling < cost)
        product.refresh_from_db()
        self.assertEqual(product.default_cost_price, Decimal("350000.00"))
        self.assertEqual(product.default_selling_price, Decimal("300000.00"))


    def test_phone_product_delete_deactivates(self):
        """Test deleting a phone product deactivates it"""
        # Create product
        product = PhoneProductCatalog.objects.create(
            business=self.business,
            brand="TECNO",
            model_name="Spark 40",
            ram_gb=4,
            rom_gb=128,
            is_active=True,
            created_by=self.manager
        )
        
        self.client.login(username="manager@test.com", password="testpass123")
        session = self.client.session
        session['active_business_id'] = self.business.id
        session.save()
        
        # Delete product
        response = self.client.post(
            reverse('inventory:phone_product_delete', args=[product.id])
        )
        
        # Should redirect
        self.assertEqual(response.status_code, 302)
        
        # Product should be deactivated (soft delete)
        product.refresh_from_db()
        self.assertFalse(product.is_active)

