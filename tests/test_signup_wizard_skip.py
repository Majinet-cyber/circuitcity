# tests/test_signup_wizard_skip.py
"""
Manager signup, final step.

These tests used to cover a step 3 "brand / logo" page with a Skip button and
a step 4 "create". The logo step was removed: step 3 is now "agree & create"
and old step-4 links redirect to it. The guarantees they protected still
hold and are tested here: signup finishes without any logo, the old URLs keep
working, steps cannot be skipped, and nothing on the way returns a 500.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from tenants.models import Business
from tests.signup_flow import complete_signup, post_step1, post_step2, post_step3, signup_url

User = get_user_model()


class TestSignupWizardStep3(TestCase):
    def setUp(self):
        self.client = Client()
        post_step1(self.client, "skiptest@example.com")
        post_step2(self.client, "Skip Test Business", "phones", "skiptestbiz")

    def test_step3_get_returns_200_with_skip_button(self):
        """Final step renders (no logo step to skip any more)."""
        response = self.client.get(f"{signup_url()}?step=3")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="agree"')

    def test_step3_logo_upload_is_disabled(self):
        """There is no logo upload in the signup any more."""
        response = self.client.get(f"{signup_url()}?step=3")
        self.assertNotContains(response, 'type="file"')

    def test_step3_skip_button_advances_to_step4(self):
        """Old step-4 links land on the final step."""
        response = self.client.get(f"{signup_url()}?step=4")
        self.assertEqual(response.status_code, 302)
        self.assertIn("step=3", response.url)

    def test_step3_skip_does_not_require_file(self):
        response = post_step3(self.client)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Business.objects.filter(name="Skip Test Business").exists())

    def test_step3_next_button_also_works_without_file(self):
        response = post_step3(self.client, extra={"action": "next"})
        self.assertIn(response.status_code, (200, 302))
        self.assertNotEqual(response.status_code, 500)

    def test_step3_back_button_returns_to_step2(self):
        response = self.client.post(f"{signup_url()}?step=3", {"step": "3", "action": "back"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("step=2", response.url)

    def test_step3_requires_previous_steps_completed(self):
        fresh = Client()
        response = fresh.get(f"{signup_url()}?step=3")
        self.assertEqual(response.status_code, 302)
        self.assertIn("step=1", response.url)

    def test_step3_no_500_errors(self):
        for step in ("1", "2", "3", "4"):
            response = self.client.get(f"{signup_url()}?step={step}")
            self.assertNotEqual(response.status_code, 500, f"step {step}")


class TestSignupWizardStep3Integration(TestCase):
    def test_complete_wizard_flow_with_skip(self):
        client = Client()
        _, _, final = complete_signup(client, "flowskip@example.com", "Flow Skip Store", "gym", "flowskip")
        self.assertEqual(final.status_code, 302)
        user = User.objects.get(email="flowskip@example.com")
        business = Business.objects.get(name="Flow Skip Store")
        self.assertEqual(business.business_kind, "gym")
        self.assertTrue(business.memberships.filter(user=user, role="MANAGER").exists())
