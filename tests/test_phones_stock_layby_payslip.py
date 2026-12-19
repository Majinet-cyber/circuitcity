"""
Phone shop stock page, phones till categories, layby and the payslip signature.

- The stock page of a phone shop covers phones, laptops, desktops and accessories.
- The till always offers Phones / Laptops / Desktops / Accessories.
- Layby: a business only sees its own orders and its own stock; payments cannot
  exceed the balance; a layby closes when it is paid off; a new layby can be
  created from the stock picker.
- Payslips: a manager stores a permanent signature that is printed on the PDF;
  agents cannot change it.
"""
import io
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


def _shop(name, user, role="MANAGER"):
    from inventory.models import Location
    from tenants.models import Business, Membership

    biz = Business.objects.create(name=name, business_kind="phones", created_by=user)
    Membership.objects.create(user=user, business=biz, role=role, status="ACTIVE")
    loc = Location.ensure_default_for_business(biz)
    return biz, loc


def _phone(biz, loc, imei, price="200000"):
    from inventory.models import InventoryItem, Product

    product, _ = Product.objects.get_or_create(brand="Tecno", model=f"Spark {imei[-3:]}", variant="8+256",
                                               defaults={"name": "Tecno Spark", "sale_price": Decimal(price)})
    return InventoryItem.objects.create(imei=imei, business=biz, product=product, current_location=loc,
                                        status="IN_STOCK", order_price=Decimal("150000"),
                                        selling_price=Decimal(price))


class PhoneShopPagesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="mgr", email="mgr@example.test", password="pw-test-123")
        self.biz, self.loc = _shop("Phones A", self.user)
        _phone(self.biz, self.loc, "351111111111111")
        self.client.force_login(self.user)

    def test_stock_page_covers_every_kind_of_stock(self):
        r = self.client.get("/inventory/list/", follow=True)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        for key in ("phones", "laptops", "desktops", "accessories"):
            self.assertIn(f'data-testid="stock-cat-{key}"', html)
        self.assertIn('data-testid="phone-stock-hero"', html)

    def test_till_always_offers_computers_and_accessories(self):
        r = self.client.get(reverse("inventory:phone_pos"))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        for c in ("phones", "laptops", "desktops"):
            self.assertIn(f'data-c="{c}"', html)
        self.assertIn('data-testid="pos-cat-accessories"', html)
        # Laptop serials contain letters, so the box must not force a number pad.
        self.assertNotIn('id="imei" inputmode="numeric"', html)


class LaybyTests(TestCase):
    def setUp(self):
        from layby.models import LaybyOrder

        self.user = User.objects.create_user(username="lb-mgr", email="lb@example.test", password="pw-test-123")
        self.biz, self.loc = _shop("Layby Shop", self.user)
        self.item = _phone(self.biz, self.loc, "352222222222222", price="300000")

        other = User.objects.create_user(username="other", email="other@example.test", password="pw-test-123")
        self.other_biz, other_loc = _shop("Other Shop", other)
        _phone(self.other_biz, other_loc, "353333333333333")
        self.other_order = LaybyOrder.objects.create(ref="OTHER1", created_by=other, customer_name="Not Yours",
                                                     item_name="Phone", sku="X", total_price=Decimal("1000"),
                                                     deposit_amount=Decimal("100"))
        self.order = LaybyOrder.objects.create(ref="MINE1", created_by=self.user, customer_name="Chikondi",
                                               item_name="Tecno Spark", sku="352222222222222",
                                               total_price=Decimal("300000"), deposit_amount=Decimal("100000"))
        self.client.force_login(self.user)

    def test_dashboard_shows_only_this_business(self):
        r = self.client.get(reverse("layby:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Chikondi")
        self.assertNotContains(r, "Not Yours")
        self.assertContains(r, "MK 200,000")  # still to collect
        self.assertNotContains(r, "K0.00")

    def test_product_choices_are_this_business_stock_only(self):
        r = self.client.get(reverse("layby:new"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "352222222222222")
        self.assertNotContains(r, "353333333333333")
        self.assertContains(r, 'name="product"')

    def test_create_layby_from_stock_uses_the_stock_price(self):
        from layby.models import LaybyOrder

        form = self.client.get(reverse("layby:new")).context["form"]
        value = next(v for v, _ in form.fields["product"].choices if v.startswith("352222222222222|"))
        r = self.client.post(reverse("layby:new"), {
            "customer_name": "Thoko", "customer_phone": "0999000111", "product": value,
            "total_price": "1",  # tampered hidden field is ignored
            "term_months": "3", "deposit_amount": "50000",
            "id_number": "12345678", "kin1_name": "K1", "kin1_phone": "0999000112",
            "kin2_name": "K2", "kin2_phone": "0999000113",
        })
        self.assertEqual(r.status_code, 302, getattr(r, "context", {}) and r.context["form"].errors)
        order = LaybyOrder.objects.get(customer_name="Thoko")
        self.assertEqual(order.total_price, Decimal(value.split("|")[2]))
        self.assertEqual(order.sku, "352222222222222")

    def test_payment_above_balance_is_refused(self):
        url = reverse("layby:detail", args=[self.order.pk])
        r = self.client.post(url, {"add_payment": "1", "amount": "250000", "method": "cash"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "more than the balance")
        self.assertEqual(self.order.payments.count(), 0)

    def test_paying_the_balance_completes_the_layby(self):
        url = reverse("layby:detail", args=[self.order.pk])
        r = self.client.post(url, {"add_payment": "1", "amount": "200000", "method": "airtel_money"})
        self.assertEqual(r.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "completed")
        # A completed layby takes no more payments.
        r = self.client.post(url, {"add_payment": "1", "amount": "1", "method": "cash"})
        self.assertEqual(self.order.payments.count(), 1)

    def test_other_business_order_is_not_reachable(self):
        r = self.client.get(reverse("layby:detail", args=[self.other_order.pk]))
        self.assertEqual(r.status_code, 404)


def _signature_png() -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (400, 140), "white")
    ImageDraw.Draw(img).line((20, 100, 380, 30), fill="black", width=6)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


class PayslipSignatureTests(TestCase):
    def setUp(self):
        self.mgr = User.objects.create_user(username="pay-mgr", email="pm@example.test", password="pw-test-123")
        self.biz, _ = _shop("Payroll Shop", self.mgr)
        self.agent = User.objects.create_user(username="pay-agent", email="pa@example.test", password="pw-test-123")
        from tenants.models import Membership

        Membership.objects.create(user=self.agent, business=self.biz, role="AGENT", status="ACTIVE")
        self.url = reverse("wallet:payslip_signature")

    def _upload(self, data=None, name="sig.jpg"):
        return self.client.post(self.url, {
            "action": "upload", "signer_name": "Chikondi Banda", "signer_title": "Director",
            "signature": SimpleUploadedFile(name, data or _signature_png(), content_type="image/jpeg"),
        })

    def test_manager_uploads_a_permanent_signature(self):
        from wallet.models import PayslipSignature

        self.client.force_login(self.mgr)
        r = self._upload()
        self.assertEqual(r.status_code, 302)
        sig = PayslipSignature.objects.get(business=self.biz)
        self.assertTrue(bytes(sig.image_png).startswith(b"\x89PNG"))  # re-encoded as PNG
        self.assertEqual(sig.signer_title, "Director")
        r = self.client.get(self.url)
        self.assertEqual(r["Content-Type"], "image/png")
        page = self.client.get(reverse("wallet:admin_payslips"))
        self.assertContains(page, 'data-testid="payslip-signature-card"')
        self.assertContains(page, "Chikondi Banda")

    def test_non_image_is_refused(self):
        from wallet.models import PayslipSignature

        self.client.force_login(self.mgr)
        self._upload(data=b"<script>alert(1)</script>", name="sig.png")
        self.assertFalse(PayslipSignature.objects.filter(business=self.biz).exists())

    def test_agent_cannot_change_or_read_the_signature(self):
        from wallet.models import PayslipSignature

        self.client.force_login(self.agent)
        self.assertEqual(self._upload().status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertFalse(PayslipSignature.objects.filter(business=self.biz).exists())

    def test_signature_is_printed_on_the_payslip_pdf(self):
        from wallet.models import Payslip
        from wallet.views import _render_payslip_pdf

        self.client.force_login(self.mgr)
        p = Payslip.objects.create(business=self.biz, agent=self.agent, year=2026, month=11,
                                   base_salary=Decimal("150000"), created_by=self.mgr)
        req = self.client.get(reverse("wallet:admin_payslips")).wsgi_request
        without = _render_payslip_pdf(p, req)
        self.assertEqual(without["Content-Type"], "application/pdf")
        self._upload()
        with_sig = _render_payslip_pdf(p, req)
        self.assertIn(b"/Subtype /Image", with_sig.content)
        self.assertNotIn(b"/Subtype /Image", without.content)
