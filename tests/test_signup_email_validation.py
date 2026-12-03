# tests/test_signup_email_validation.py
"""
Tests for signup email validation and password requirements.
"""
import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse

from tenants.models import Business
from tests.signup_flow import complete_signup, post_step1

User = get_user_model()


@pytest.mark.django_db
class TestSignupEmailValidation(TestCase):
    """Test signup email validation and password requirements."""

    def setUp(self):
        """Set up test fixtures."""
        # Create existing user
        self.existing_user = User.objects.create_user(
            username="existing@test.com",
            email="existing@test.com",
            password="testpass123",
        )
        
        self.client = Client()
        
    def test_signup_rejects_existing_email(self):
        """Test that signup rejects emails that already exist."""
        response = self.client.post(reverse('accounts:signup_manager'), {
            'email': 'existing@test.com',  # This email already exists
            'full_name': 'Test User',
            'business_name': 'Test Business',
            'business_kind': 'PHONES',
            'password1': 'testpass123',
            'password2': 'testpass123',
        })
        
        # Should show form with error (not redirect)
        self.assertEqual(response.status_code, 200)
        
        # Check error message
        self.assertContains(
            response,
            "You already have an account with this email",
            status_code=200
        )
        
        # Ensure no new user was created
        user_count = User.objects.filter(email='existing@test.com').count()
        self.assertEqual(user_count, 1)  # Only the original user
        
    def test_signup_accepts_new_email(self):
        """A new email can sign up (through today's 3-step signup)."""
        _, _, final = complete_signup(self.client, "newuser@test.com", "New Business", "phones")
        self.assertEqual(final.status_code, 302)
        self.assertTrue(User.objects.filter(email="newuser@test.com").exists())

    def test_signup_email_case_insensitive(self):
        """Test that email validation is case-insensitive."""
        # Try to signup with different case of existing email
        response = self.client.post(reverse('accounts:signup_manager'), {
            'email': 'EXISTING@TEST.COM',  # Different case
            'full_name': 'Test User',
            'business_name': 'Test Business',
            'business_kind': 'PHONES',
            'password1': 'testpass123',
            'password2': 'testpass123',
        })
        
        # Should show error
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "You already have an account with this email",
            status_code=200
        )
        
    def test_password_minimum_8_characters(self):
        """Test that passwords must be at least 8 characters."""
        # Try with short password
        response = self.client.post(reverse('accounts:signup_manager'), {
            'email': 'short@test.com',
            'full_name': 'Short Password User',
            'business_name': 'Short Pass Business',
            'business_kind': 'PHONES',
            'password1': 'short',  # Only 5 characters
            'password2': 'short',
        })
        
        # Should show error
        self.assertEqual(response.status_code, 200)
        # Django's MinimumLengthValidator should trigger
        
    def test_password_8_characters_accepted(self):
        """Minimum length is 10 with a letter, number and symbol (raised from 8).
        An 8-character password is refused with that explanation; a 10-character
        one that is not common is accepted."""
        short = post_step1(self.client, "shortpass@test.com", password="Mw4!kz9q")
        self.assertEqual(short.status_code, 200)
        self.assertContains(short, "at least 10 characters")
        ok = post_step1(Client(), "validpass@test.com", password="Kalulu-Shop-7319!")
        self.assertEqual(ok.status_code, 302)
        self.assertIn("step=2", ok.url)

    def test_password_mismatch_rejected(self):
        """Test that mismatched passwords are rejected."""
        response = self.client.post(reverse('accounts:signup_manager'), {
            'email': 'mismatch@test.com',
            'full_name': 'Mismatch User',
            'business_name': 'Mismatch Business',
            'business_kind': 'PHONES',
            'password1': 'password123',
            'password2': 'different456',  # Different
        })
        
        # Should show error
        self.assertEqual(response.status_code, 200)
        
    def test_same_user_multiple_businesses(self):
        """A signed-up email cannot create a second account; it adds businesses
        from inside the app instead."""
        _, _, final = complete_signup(self.client, "multibiz@test.com", "First Business", "phones")
        self.assertEqual(final.status_code, 302)
        user = User.objects.get(email="multibiz@test.com")
        self.assertEqual(Business.objects.filter(memberships__user=user).distinct().count(), 1)
        other = Client()
        response = post_step1(other, "multibiz@test.com")
        self.assertEqual(response.status_code, 200)  # stays on step 1 with an error
        self.assertEqual(User.objects.filter(email="multibiz@test.com").count(), 1)

    def test_signup_template_has_gamification(self):
        """The signup shows progress (step x of 3). The old marketing copy
        ("Create your smart shop in 60 seconds") was replaced by the redesign."""
        response = self.client.get(reverse("accounts:signup_manager"))
        self.assertContains(response, "Step 1 of 3", status_code=200)
        self.assertContains(response, "Create your store")

    def test_empty_email_rejected(self):
        """Test that empty email is rejected."""
        response = self.client.post(reverse('accounts:signup_manager'), {
            'email': '',
            'full_name': 'No Email User',
            'business_name': 'No Email Business',
            'business_kind': 'PHONES',
            'password1': 'testpass123',
            'password2': 'testpass123',
        })
        
        # Should show error
        self.assertEqual(response.status_code, 200)
        
    def test_invalid_email_format_rejected(self):
        """Test that invalid email formats are rejected."""
        response = self.client.post(reverse('accounts:signup_manager'), {
            'email': 'not-an-email',
            'full_name': 'Invalid Email User',
            'business_name': 'Invalid Email Business',
            'business_kind': 'PHONES',
            'password1': 'testpass123',
            'password2': 'testpass123',
        })
        
        # Should show error
        self.assertEqual(response.status_code, 200)

