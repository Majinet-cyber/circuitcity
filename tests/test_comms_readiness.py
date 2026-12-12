"""HQ communications readiness: every blocker visible with its source, provider
refusals explained, emergency pause audited and enforced. No real sends."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cc.services.sender_client import SenderError
from hq.models import PlatformSwitch
from notifications import comms

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(client):
    admin = get_user_model().objects.create_superuser("hqa", "hqa@example.com", "pw-Hqa-123456")
    client.force_login(admin)
    return client


class _Refusing:
    def ping(self):
        raise SenderError("Sender.net 403: account suspended", 403, False)


class _Fine:
    def ping(self):
        return object()


def test_provider_refusal_is_explained(settings):
    settings.SENDER_ENABLED, settings.SENDER_API_TOKEN = True, "tok-not-shown"
    r = comms.check_provider(force=True, client=_Refusing())
    assert r["state"] == "blocked" and "cannot override" in r["detail"]
    assert "tok-not-shown" not in r["detail"]
    ok = comms.check_provider(force=True, client=_Fine())
    assert ok["state"] == "ok" and ok["last_ok"] is not None


def test_readiness_lists_safety_switch_as_blocker(settings):
    settings.SENDER_ENABLED, settings.SENDER_API_TOKEN, settings.SENDER_BULK_ENABLED = False, "", False
    r = comms.readiness()
    keys = {c["key"] for c in r["blocking"]}
    assert {"sender", "token", "bulk_switch"} <= keys and not r["ready"]


def test_pause_is_audited_and_blocks_sending(admin_client):
    from hq.models import AdminAuditLog

    admin_client.post(reverse("hq:comms_pause"), {"action": "pause"})
    assert PlatformSwitch.is_active(PlatformSwitch.COMMS_BULK_PAUSED)
    assert comms.bulk_paused()
    # Resume requires a reason
    admin_client.post(reverse("hq:comms_pause"), {"action": "resume"})
    assert PlatformSwitch.is_active(PlatformSwitch.COMMS_BULK_PAUSED)
    admin_client.post(reverse("hq:comms_pause"), {"action": "resume", "reason": "Provider confirmed fixed"})
    assert not PlatformSwitch.is_active(PlatformSwitch.COMMS_BULK_PAUSED)
    logs = AdminAuditLog.objects.filter(action__in=["COMMS_PAUSE", "COMMS_RESUME"])
    assert logs.count() == 2 and logs.filter(after__reason="Provider confirmed fixed").exists()


def test_paused_campaign_cannot_send(settings):
    from notifications.models import CommsCampaign

    settings.SENDER_ENABLED, settings.SENDER_API_TOKEN, settings.SENDER_BULK_ENABLED = True, "t", True
    PlatformSwitch.objects.create(key=PlatformSwitch.COMMS_BULK_PAUSED, is_on=True)
    c = CommsCampaign.objects.create(title="t", subject="s", body="b")
    with pytest.raises(comms.CampaignBlocked, match="paused"):
        comms.check_can_send(c, "0")


def test_home_renders_readiness_without_secrets(admin_client, settings):
    settings.SENDER_ENABLED, settings.SENDER_API_TOKEN = False, "secret-token-value"
    html = admin_client.get(reverse("hq:comms_home")).content.decode()
    assert 'data-testid="comms-readiness"' in html and "Bulk sending safety switch" in html
    assert "secret-token-value" not in html
