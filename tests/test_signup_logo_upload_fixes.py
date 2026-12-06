# tests/test_signup_logo_upload_fixes.py
"""
Signup must never crash because of a logo file.

The signup used to have a logo upload step (step 3) and these tests checked
that bad files did not break it. The logo step was removed (logos are set
later in business settings); the final step is "agree & create". The same
guarantee is tested against today's flow: whatever file a browser sends with
the final step -- invalid, corrupt, oversized, or one whose processing would
raise -- signup completes, never returns 500, and no logo is stored.
"""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from tenants.models import Business
from tests.signup_flow import post_step1, post_step2, post_step3

User = get_user_model()


class SignupLogoUploadDefensiveTestCase(TestCase):
    def setUp(self):
        self.client = Client()

    def _steps_1_and_2(self, name="Logo Test Store", email="logotest@example.com"):
        self.assertEqual(post_step1(self.client, email).status_code, 302)
        self.assertEqual(post_step2(self.client, name, "phones").status_code, 302)

    def _finish_with(self, upload, name="Logo Test Store"):
        response = post_step3(self.client, files={"logo": upload})
        self.assertNotEqual(response.status_code, 500)
        self.assertEqual(response.status_code, 302)
        business = Business.objects.get(name=name)
        self.assertFalse(getattr(business, "logo", None), "no logo is stored during signup")
        return response

    def test_logo_upload_with_invalid_file_does_not_crash(self):
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("test.jpg", b"This is not a valid image file", content_type="image/jpeg"))

    def test_logo_upload_with_oversized_file_does_not_crash(self):
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("big.jpg", b"\xFF\xD8\xFF\xE0" + b"\x00" * (6 * 1024 * 1024),
                                             content_type="image/jpeg"))

    def test_logo_upload_with_corrupt_image_does_not_crash(self):
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("corrupt.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, content_type="image/png"))

    @patch("circuitcity.accounts.forms.process_avatar", side_effect=Exception("Image processing failed"))
    def test_logo_processing_exception_handled_gracefully(self, mock_process):
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("test.jpg", b"\xFF\xD8\xFF\xE0" + b"\x00" * 100, content_type="image/jpeg"))
        mock_process.assert_not_called()  # signup does not process logos any more

    def test_logo_skip_behavior_preserved(self):
        self._steps_1_and_2()
        response = post_step3(self.client)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(email="logotest@example.com").exists())

    def test_unexpected_error_logged_and_handled(self):
        """A hostile upload (an executable dressed as an image) cannot break signup.
        (Patching base64 globally, as this test used to, breaks Django's own
        session encoding rather than anything in the signup.)"""
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("logo.jpg.exe", b"MZ" + bytes(66),
                                             content_type="application/x-msdownload"))

    def test_logo_not_saved_on_error(self):
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("x.jpg", b"garbage", content_type="image/jpeg"))

    def test_valid_logo_upload_still_works(self):
        """A real image sent with the final step does not get in the way."""
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        Image.new("RGB", (32, 32), "white").save(buf, "PNG")
        self._steps_1_and_2()
        self._finish_with(SimpleUploadedFile("logo.png", buf.getvalue(), content_type="image/png"))
