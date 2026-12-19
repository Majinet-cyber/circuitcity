"""
Sender.net integration: client safety (timeouts, retries, idempotency, no
secrets in logs), the Django backend with fallback, opt-in audiences,
campaign approval gates, HQ permissions and unsubscribe. No real HTTP.
"""
import json
import logging

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from cc.services.sender_client import SenderClient, SenderError

pytestmark = pytest.mark.django_db

TOKEN = "tok_SECRET_123"


class FakeResp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code = status
        self._data = data if data is not None else {"success": True, "message": "Email sent"}
        self.content = json.dumps(self._data).encode()
        self.headers = headers or {}
        self.reason = "x"

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, json=None, params=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "json": json, "headers": headers, "timeout": timeout})
        r = self.responses.pop(0) if self.responses else FakeResp()
        return r


def client_with(*responses):
    s = FakeSession(*responses)
    return SenderClient(token=TOKEN, session=s, sleep=lambda _s: None), s


# ------------------------------------------------------------------ client
def test_transactional_payload_headers_and_timeout():
    c, s = client_with(FakeResp(200, {"success": True, "message": "Email sent", "emailId": "e1"}))
    res = c.send_transactional(to_email="a@x.com", to_name="A", subject="Hi", html="<p>x</p>", text="x")
    assert res.ok and res.data["emailId"] == "e1"
    call = s.calls[0]
    assert call["url"].endswith("/message/send") and call["method"] == "POST"
    assert call["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert call["headers"]["Idempotency-Key"].startswith("em-")
    assert call["timeout"]
    assert call["json"]["to"] == {"email": "a@x.com", "name": "A"}
    assert call["json"]["from"]["email"]


def test_retries_429_then_succeeds_with_same_key():
    c, s = client_with(FakeResp(429, {"message": "Too many"}, {"Retry-After": "2"}), FakeResp(200))
    c.send_transactional(to_email="a@x.com", subject="Hi", text="x")
    assert len(s.calls) == 2
    assert s.calls[0]["headers"]["Idempotency-Key"] == s.calls[1]["headers"]["Idempotency-Key"]


def test_validation_error_is_not_retried():
    c, s = client_with(FakeResp(422, {"message": "The to.email field is invalid."}))
    with pytest.raises(SenderError) as e:
        c.send_transactional(to_email="bad", subject="Hi", text="x")
    assert e.value.status == 422 and len(s.calls) == 1


def test_logs_never_contain_token_or_body(caplog):
    caplog.set_level(logging.DEBUG, logger="emajinet.sender")
    c, _ = client_with(FakeResp(500, {"message": "boom"}), FakeResp(500), FakeResp(500))
    with pytest.raises(SenderError):
        c.send_transactional(to_email="person@x.com", subject="Private subject", html="<p>SECRET BODY</p>")
    logs = caplog.text
    assert TOKEN not in logs and "SECRET BODY" not in logs and "Private subject" not in logs
    assert "person@x.com" not in logs


# ------------------------------------------------------------------ backend
@override_settings(EMAIL_BACKEND="cc.email_backends.SenderEmailBackend",
                   EMAIL_FALLBACK_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   SENDER_ENABLED=True, SENDER_API_TOKEN=TOKEN)
def test_backend_sends_each_recipient_through_sender(monkeypatch):
    sent = []
    monkeypatch.setattr(SenderClient, "send_transactional", lambda self, **kw: sent.append(kw) or None)
    n = mail.send_mail("Receipt", "Thanks", "Emajinet <no-reply@emajinet.africa>", ["a@x.com", "b@x.com"])
    assert n == 1
    assert [k["to_email"] for k in sent] == ["a@x.com", "b@x.com"]
    assert sent[0]["idem_key"] != sent[1]["idem_key"]
    assert sent[0]["from_name"] == "Emajinet"
    assert mail.outbox == []


@override_settings(EMAIL_BACKEND="cc.email_backends.SenderEmailBackend",
                   EMAIL_FALLBACK_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   SENDER_ENABLED=True, SENDER_API_TOKEN=TOKEN)
def test_backend_falls_back_when_sender_fails(monkeypatch):
    def boom(self, **kw):
        raise SenderError("down", 503, True)
    monkeypatch.setattr(SenderClient, "send_transactional", boom)
    assert mail.send_mail("Reset your password", "link", None, ["a@x.com"]) == 1
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["a@x.com"]


@override_settings(EMAIL_BACKEND="cc.email_backends.SenderEmailBackend",
                   EMAIL_FALLBACK_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   SENDER_ENABLED=False, SENDER_API_TOKEN=TOKEN)
def test_backend_switched_off_uses_previous_provider(monkeypatch):
    monkeypatch.setattr(SenderClient, "send_transactional", lambda *a, **k: pytest.fail("Sender used while off"))
    mail.send_mail("Welcome", "hi", None, ["a@x.com"])
    assert len(mail.outbox) == 1


# ------------------------------------------------------------------ audience / campaigns
@pytest.fixture
def people(django_user_model):
    from notifications.models import NotificationPreference
    from tenants.models import Business, Membership

    def make(username, kind, opted_in=True, unsub=False, role="MANAGER"):
        u = django_user_model.objects.create_user(username=username, email=f"{username}@x.com",
                                                  password="x", first_name=username.title())
        b = Business.objects.create(name=f"{username} shop", slug=f"{username}-shop", business_kind=kind)
        Membership.objects.create(user=u, business=b, role=role, status="ACTIVE")
        p = NotificationPreference.get_or_create_default(u)
        p.marketing_emails = opted_in
        p.marketing_unsubscribed_at = timezone.now() if unsub else None
        p.save()
        return u

    return {
        "phones": make("tadala", "phones"),
        "bar": make("mphatso", "liquor"),
        "no": make("kondwani", "phones", opted_in=False),
        "unsub": make("chimwemwe", "phones", unsub=True),
        "agent": make("agentx", "phones", role="AGENT"),
    }


def test_only_opted_in_owners_and_managers_are_eligible(people):
    from notifications.comms import eligible_recipients
    emails = {r.email for r in eligible_recipients({})}
    assert emails == {"tadala@x.com", "mphatso@x.com"}
    assert {r.email for r in eligible_recipients({"verticals": ["liquor"]})} == {"mphatso@x.com"}


def test_marketing_consent_defaults_to_off(django_user_model):
    from notifications.models import NotificationPreference
    u = django_user_model.objects.create_user(username="new", email="new@x.com", password="x")
    assert NotificationPreference.get_or_create_default(u).marketing_emails is False


@pytest.fixture
def campaign(people):
    from notifications.models import CommsCampaign
    return CommsCampaign.objects.create(title="Launch", subject="News for {{ first_name }}",
                                        body="Hello {{ first_name }}", audience={})


class FakeSender:
    def __init__(self, unsubscribed=()):
        self.unsubscribed = set(unsubscribed)
        self.subscribers, self.sent = [], []

    def create_group(self, title):
        return "g1"

    def upsert_subscriber(self, *, email, firstname="", groups=()):
        from cc.services.sender_client import SenderResult
        self.subscribers.append(email)
        st = "unsubscribed" if email in self.unsubscribed else "active"
        return SenderResult(True, 200, {"data": {"status": {"email": st}}})

    def create_campaign(self, **kw):
        self.campaign_kw = kw
        return "c1"

    def send_campaign(self, cid, idem_key=None):
        self.sent.append(cid)


@override_settings(SENDER_ENABLED=True, SENDER_API_TOKEN=TOKEN, SENDER_BULK_ENABLED=True)
def test_campaign_gates(campaign, admin_user):
    from notifications import comms
    with pytest.raises(comms.CampaignBlocked, match="test"):
        comms.send_campaign(campaign, approved_by=admin_user, typed_count="2", client=FakeSender())
    campaign.test_sent_at = timezone.now(); campaign.save()
    with pytest.raises(comms.CampaignBlocked, match="Type 2"):
        comms.send_campaign(campaign, approved_by=admin_user, typed_count="5", client=FakeSender())
    with override_settings(SENDER_BULK_ENABLED=False):
        with pytest.raises(comms.CampaignBlocked, match="switched off"):
            comms.send_campaign(campaign, approved_by=admin_user, typed_count="2", client=FakeSender())
    campaign.refresh_from_db()
    assert campaign.status == "draft"


@override_settings(SENDER_ENABLED=True, SENDER_API_TOKEN=TOKEN, SENDER_BULK_ENABLED=True)
def test_campaign_sends_and_honours_sender_unsubscribes(campaign, admin_user, people):
    from notifications import comms
    from notifications.models import NotificationPreference
    campaign.test_sent_at = timezone.now(); campaign.save()
    fake = FakeSender(unsubscribed={"mphatso@x.com"})
    n = comms.send_campaign(campaign, approved_by=admin_user, typed_count="2", client=fake)
    assert n == 1 and fake.sent == ["c1"]
    assert "{{ firstname }}" in fake.campaign_kw["html"] and "{{unsubscribe_link}}" in fake.campaign_kw["html"]
    campaign.refresh_from_db()
    assert campaign.status == "sent" and campaign.approved_by == admin_user
    assert not NotificationPreference.objects.get(user=people["bar"]).marketing_emails
    with pytest.raises(comms.CampaignBlocked, match="already"):
        comms.send_campaign(campaign, approved_by=admin_user, typed_count="1", client=fake)


def test_test_send_only_to_own_or_designated_address(campaign, admin_user):
    from notifications import comms
    admin_user.email = "boss@emajinet.africa"; admin_user.save()
    with pytest.raises(ValueError):
        comms.send_test(campaign, to="tadala@x.com", by_user=admin_user)
    comms.send_test(campaign, to="boss@emajinet.africa", by_user=admin_user)
    assert mail.outbox[-1].to == ["boss@emajinet.africa"]
    assert mail.outbox[-1].subject.startswith("[Test] ")


def test_body_is_escaped_in_the_email():
    from notifications.comms import render_email
    _s, html, _t = render_email(subject="s", preheader="", body="<script>alert(1)</script> {{ first_name }}",
                                values={"first_name": "<b>A</b>"}, unsubscribe="")
    assert "<script>" not in html and "&lt;script&gt;" in html and "<b>A</b>" not in html


# ------------------------------------------------------------------ views
def test_comms_centre_is_hq_only(client, people):
    client.force_login(people["phones"])
    assert client.get("/hq/comms/").status_code in (302, 403)


def test_hq_admin_can_compose_and_preview(client, admin_user, people):
    from notifications.models import CommsCampaign
    client.force_login(admin_user)
    assert client.get("/hq/comms/").status_code == 200
    r = client.post("/hq/comms/new/", {"title": "Hello", "subject": "Hi {{ first_name }}", "body": "Body",
                                       "verticals": ["phones"], "activity": ""})
    c = CommsCampaign.objects.get(title="Hello")
    assert r.status_code == 302 and c.audience["verticals"] == ["phones"]
    page = client.get(f"/hq/comms/{c.pk}/").content.decode()
    assert "Send yourself a test" in page and "Send to 1 person" in page
    assert "Chikondi" in client.get(f"/hq/comms/{c.pk}/preview/").content.decode()


def test_unsubscribe_link_needs_a_click(client, people):
    from notifications.comms import unsubscribe_url
    from notifications.models import NotificationPreference
    path = unsubscribe_url(people["phones"].pk).replace("https://emajinet.africa", "")
    assert client.get(path).status_code == 200
    assert NotificationPreference.objects.get(user=people["phones"]).marketing_emails
    client.post(path)
    p = NotificationPreference.objects.get(user=people["phones"])
    assert not p.marketing_emails and p.marketing_unsubscribed_at
    assert client.get("/notifications/email/unsubscribe/forged/").status_code == 200


@override_settings(SENDER_TEST_EMAILS=["qa@emajinet.africa"], SENDER_API_TOKEN=TOKEN)
def test_test_command_refuses_undesignated_address(monkeypatch):
    with pytest.raises(CommandError, match="SENDER_TEST_EMAILS"):
        call_command("sender_test_email", "--to", "customer@x.com")
    sent = []
    from cc.services.sender_client import SenderResult
    monkeypatch.setattr(SenderClient, "send_transactional",
                        lambda self, **kw: sent.append(kw) or SenderResult(True, 200, {"message": "Email sent"}))
    call_command("sender_test_email", "--to", "qa@emajinet.africa")
    assert sent[0]["to_email"] == "qa@emajinet.africa"


def test_preferences_page_opt_in_and_out(client, people):
    from notifications.models import NotificationPreference
    u = people["no"]
    client.force_login(u)
    assert client.get("/notifications/email/preferences/").status_code == 200
    client.post("/notifications/email/preferences/", {"marketing_emails": "1"})
    p = NotificationPreference.objects.get(user=u)
    assert p.marketing_emails and p.marketing_consent_at
    client.post("/notifications/email/preferences/", {})
    assert not NotificationPreference.objects.get(user=u).marketing_emails


def test_compose_page_renders(client, admin_user):
    client.force_login(admin_user)
    page = client.get("/hq/comms/new/").content.decode()
    assert "{{ first_name }}" in page


def test_settings_page_keeps_disabled_alerts_off_and_saves_news_opt_in(client, people):
    from notifications.models import NotificationPreference
    u = people["no"]
    client.force_login(u)
    p = NotificationPreference.objects.get(user=u)
    p.instant_sale_email = False; p.save()
    page = client.get("/accounts/settings/").content.decode()
    assert not __import__("re").search(r'name="instant_sale_email"[^>]*checked', page)
    client.post("/accounts/settings/", {"save_notifications": "1", "daily_summary_email": "on", "marketing_emails": "on"})
    p.refresh_from_db()
    assert p.instant_sale_email is False and p.marketing_emails and p.marketing_consent_at


@pytest.mark.django_db
def test_audience_business_state_and_individual_email():
    from django.contrib.auth import get_user_model
    from notifications import comms
    from notifications.models import NotificationPreference
    from tenants.models import Business, Membership

    U = get_user_model()

    def person(email, slug, status="ACTIVE"):
        u = U.objects.create_user(username=email, email=email, password="x-Test-123")
        b = Business.objects.create(name=slug, slug=slug)
        Business.objects.filter(pk=b.pk).update(status=status)
        Membership.objects.create(user=u, business=b, role="MANAGER", status="ACTIVE")
        NotificationPreference.objects.update_or_create(user=u, defaults={"marketing_emails": True})
        return u

    person("a@x.co", "aa"); person("b@x.co", "bb"); person("s@x.co", "ss", status="SUSPENDED")
    got = lambda aud: sorted(r.email for r in comms.eligible_recipients(aud))
    assert got({}) == ["a@x.co", "b@x.co"]
    assert got({"business_state": "inactive"}) == ["s@x.co"]
    assert got({"business_state": "all"}) == ["a@x.co", "b@x.co", "s@x.co"]
    assert got({"emails": ["B@x.co"]}) == ["b@x.co"]
