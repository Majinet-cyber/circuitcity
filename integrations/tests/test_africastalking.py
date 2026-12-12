import json
from decimal import Decimal

import pytest
from django.core import mail
from django.urls import reverse

from integrations import africastalking as at
from integrations.models import OutboundMessage, WebhookEvent

pytestmark = pytest.mark.django_db


class FakeResp:
    def __init__(self, status=201, payload=None, ctype="application/json"):
        self.status_code, self._p = status, payload or {}
        self.text = json.dumps(self._p)

    def json(self):
        return self._p


@pytest.fixture
def at_on(settings):
    settings.EMAJINET_AFRICASTALKING = True
    settings.AFRICASTALKING_USERNAME = "sandbox"
    settings.AFRICASTALKING_API_KEY = "test-key-not-real"
    settings.AFRICASTALKING_SENDER_ID = ""
    settings.AFRICASTALKING_DATA_PRODUCT = "Emajinet"
    settings.AFRICASTALKING_AIRTIME_MAX = "5000"
    settings.AFRICASTALKING_AIRTIME_DAILY_MAX = "6000"
    settings.AFRICASTALKING_CALLBACK_TOKEN = "cb-secret"
    return settings


@pytest.mark.parametrize("raw,expected", [
    ("0991234567", "+265991234567"), ("0888 123 456", "+265888123456"), ("+265991234567", "+265991234567"),
    ("265991234567", "+265991234567"), ("00265991234567", "+265991234567"), ("991234567", "+265991234567"),
    ("+254711000111", "+254711000111"),
])
def test_normalize(raw, expected):
    assert at.normalize_msisdn(raw) == expected


def test_normalize_rejects_garbage():
    with pytest.raises(at.ATError):
        at.normalize_msisdn("call me")
    good, bad = at.parse_numbers("0991234567, 0991234567\nxyz; 0888123456")
    assert good == ["+265991234567", "+265888123456"] and bad == ["xyz"]


def test_off_by_default(settings):
    settings.EMAJINET_AFRICASTALKING = False
    with pytest.raises(at.ATError, match="switched off"):
        at.send_sms(["0991234567"], "hi")


def test_sms_request_shape_and_log(at_on, monkeypatch):
    seen = []

    def fake_post(url, data=None, headers=None, timeout=None):
        seen.append((url, data, headers))
        return FakeResp(201, {"SMSMessageData": {"Message": "Sent to 2/2 Total Cost: MWK 30", "Recipients": [
            {"number": "+265991234567", "status": "Success", "statusCode": 101, "cost": "MWK 15", "messageId": "a1"},
            {"number": "+265888123456", "status": "Success", "statusCode": 101, "cost": "MWK 15", "messageId": "a2"},
        ]}})

    monkeypatch.setattr(at.requests, "post", fake_post)
    r = at.send_sms(["0991234567", "0888 123 456"], "Hello from Emajinet")
    url, data, headers = seen[0]
    assert url == "https://api.sandbox.africastalking.com/version1/messaging"
    assert data == {"username": "sandbox", "to": "+265991234567,+265888123456", "message": "Hello from Emajinet",
                    "bulkSMSMode": 1}
    assert headers["apiKey"] == "test-key-not-real" and headers["Accept"] == "application/json"
    assert r.ok and r.sent == 2 and r.failed == 0
    entry = OutboundMessage.objects.get(pk=r.log_ids[0])
    assert entry.kind == "sms" and entry.status == "sent" and "test-key" not in json.dumps(entry.response)


def test_sms_batches_of_100_and_live_host(at_on, monkeypatch):
    at_on.AFRICASTALKING_USERNAME = "majinet-test"
    urls = []
    monkeypatch.setattr(at.requests, "post", lambda url, data=None, headers=None, timeout=None: (
        urls.append((url, data["to"].count(",") + 1)), FakeResp(201, {"SMSMessageData": {"Recipients": []}}))[1])
    numbers = [f"+265991{i:06d}" for i in range(150)]
    r = at.send_sms(numbers, "x")
    assert [u for u, _ in urls] == ["https://api.africastalking.com/version1/messaging"] * 2
    assert [n for _, n in urls] == [100, 50] and not r.ok and r.failed == 150


def test_sms_provider_error_is_logged_not_raised(at_on, monkeypatch):
    monkeypatch.setattr(at.requests, "post", lambda *a, **k: FakeResp(401, {"error": "bad key"}))
    r = at.send_sms(["0991234567"], "x")
    assert not r.ok and "401" in r.error
    assert OutboundMessage.objects.get().status == "failed"


def test_airtime_shape_limits_and_idempotency(at_on, monkeypatch):
    seen = []

    def fake_post(url, data=None, headers=None, timeout=None):
        seen.append((url, data, headers))
        return FakeResp(201, {"errorMessage": "None", "numSent": 1, "totalAmount": "MWK 500",
                              "responses": [{"phoneNumber": "+265991234567", "amount": "MWK 500",
                                             "status": "Sent", "requestId": "ATQid_1", "errorMessage": "None"}]})

    monkeypatch.setattr(at.requests, "post", fake_post)
    r = at.send_airtime([("0991234567", "500")], idempotency_key="k1")
    url, data, headers = seen[0]
    assert url == "https://api.sandbox.africastalking.com/version1/airtime/send"
    assert json.loads(data["recipients"]) == [{"phoneNumber": "+265991234567", "amount": "MWK 500"}]
    assert headers["Idempotency-Key"] == "k1"
    assert r.ok and r.sent == 1
    # same key again: nothing sent, no second charge
    r2 = at.send_airtime([("0991234567", "500")], idempotency_key="k1")
    assert len(seen) == 1 and "Already processed" in r2.error
    assert OutboundMessage.objects.filter(kind="airtime").count() == 1
    with pytest.raises(at.ATError, match="per-person"):
        at.send_airtime([("0991234567", "5001")], idempotency_key="k2")
    with pytest.raises(at.ATError, match="Daily airtime limit"):
        at.send_airtime([("0991234567", "3000"), ("0888123456", "3000")], idempotency_key="k3")
    with pytest.raises(at.ATError):
        at.send_airtime([("0991234567", "-5")], idempotency_key="k4")
    with pytest.raises(at.ATError, match="idempotency"):
        at.send_airtime([("0991234567", "5")], idempotency_key="")
    assert at.airtime_sent_today() == Decimal("500")


def test_failed_airtime_does_not_count_toward_daily_limit(at_on, monkeypatch):
    monkeypatch.setattr(at.requests, "post", lambda *a, **k: FakeResp(500, {}))
    r = at.send_airtime([("0991234567", "5000")], idempotency_key="f1")
    assert not r.ok and at.airtime_sent_today() == Decimal("0")


def test_data_bundle_shape(at_on, monkeypatch):
    seen = []

    def fake_post(url, data=None, headers=None, timeout=None):
        seen.append((url, data, headers))
        return FakeResp(201, {"entries": [{"phoneNumber": "+265991234567", "provider": "Airtel",
                                           "status": "Queued", "transactionId": "ATPid_1", "value": "MWK 100"}]})

    monkeypatch.setattr(at.requests, "post", fake_post)
    r = at.send_data([("0991234567", 50, "MB", "Day")], idempotency_key="d1")
    url, body, headers = seen[0]
    assert url == "https://bundles.sandbox.africastalking.com/mobile/data/request"
    assert headers["Content-Type"] == "application/json"
    payload = json.loads(body)
    assert payload["username"] == "sandbox" and payload["productName"] == "Emajinet"
    assert payload["recipients"][0] == {"phoneNumber": "+265991234567", "quantity": 50.0, "unit": "MB",
                                        "validity": "Day", "metadata": {"source": "emajinet"}}
    assert r.ok and r.sent == 1
    with pytest.raises(at.ATError, match="Unit"):
        at.send_data([("0991234567", 50, "KB", "Day")], idempotency_key="d2")
    with pytest.raises(at.ATError, match="Validity"):
        at.send_data([("0991234567", 50, "MB", "Year")], idempotency_key="d3")


def test_bulk_email_one_copy_each(at_on):
    r = at.send_bulk_email(["a@example.com", "B@example.com", "a@example.com"], "Hello", "Body")
    assert r.ok and r.sent == 2 and len(mail.outbox) == 2
    assert all(len(m.to) == 1 for m in mail.outbox)
    with pytest.raises(at.ATError):
        at.send_bulk_email(["not-an-email"], "s", "b")


def test_ussd_menu_and_token(at_on, client, monkeypatch):
    sent = []
    monkeypatch.setattr(at, "send_sms", lambda nums, msg, **k: sent.append((nums, msg)))
    url = reverse("integrations:at_ussd", args=["cb-secret"])
    base = {"sessionId": "s1", "serviceCode": "*384*1#", "phoneNumber": "+265991234567", "networkCode": "65001"}
    r = client.post(url, {**base, "text": ""})
    assert r.status_code == 200 and r["Content-Type"].startswith("text/plain") and r.content.startswith(b"CON ")
    assert client.post(url, {**base, "text": "1"}).content.startswith(b"END ")
    assert client.post(url, {**base, "text": "9"}).content == b"END Sorry, that is not on the menu."
    client.post(url, {**base, "text": "3"})
    client.post(url, {**base, "text": "3"})
    assert len(sent) == 1  # link SMS rate limited per phone per day
    client.post(url, {**base, "text": "2"})
    assert WebhookEvent.objects.filter(event_type="ussd_option_2").count() == 1
    assert client.post(reverse("integrations:at_ussd", args=["wrong"]), {**base, "text": ""}).status_code == 404


def test_callbacks_404_without_configured_token(settings, client):
    settings.AFRICASTALKING_CALLBACK_TOKEN = ""
    assert client.post(reverse("integrations:at_ussd", args=["anything"]), {"text": ""}).status_code == 404


def test_delivery_report_logged(at_on, client):
    r = client.post(reverse("integrations:at_sms_delivery", args=["cb-secret"]),
                    {"id": "a1", "status": "Success", "phoneNumber": "+265991234567"})
    assert r.status_code == 200
    assert WebhookEvent.objects.get(event_type="sms_delivery").payload["status"] == "Success"


def test_hq_messaging_page_permissions_and_send(at_on, client, django_user_model, monkeypatch):
    url = reverse("hq:messaging")
    user = django_user_model.objects.create_user("plain", "p@example.com", "pw-test-123")
    client.force_login(user)
    assert client.get(url).status_code in (302, 403)
    admin = django_user_model.objects.create_superuser("boss", "b@example.com", "pw-test-123")
    client.force_login(admin)
    r = client.get(url + "?tab=airtime")
    assert r.status_code == 200 and b"real airtime" in r.content
    monkeypatch.setattr(at.requests, "post", lambda *a, **k: FakeResp(201, {"responses": [
        {"status": "Sent", "requestId": "x"}]}))
    # without confirmation nothing is sent
    client.post(url, {"tab": "airtime", "rows": "0991234567, 100", "key": "hk1"})
    assert not OutboundMessage.objects.exists()
    client.post(url, {"tab": "airtime", "rows": "0991234567, 100", "key": "hk1", "confirm": "yes"})
    client.post(url, {"tab": "airtime", "rows": "0991234567, 100", "key": "hk1", "confirm": "yes"})  # double click
    assert OutboundMessage.objects.filter(kind="airtime").count() == 1
