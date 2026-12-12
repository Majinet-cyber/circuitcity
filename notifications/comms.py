"""
HQ communications: audience selection, branded rendering, test sends and
Sender.net campaigns.

Rules enforced here (not just in the UI):
- Bulk email only reaches people who opted in (NotificationPreference.marketing_emails)
  and have not unsubscribed; someone unsubscribed on Sender is switched off here too.
- A campaign can only be sent after a test send, with SENDER_BULK_ENABLED on,
  and with the approver typing the exact recipient count.
- Test sends go only to the approving admin's own address or SENDER_TEST_EMAILS,
  never to a customer list.
"""
from __future__ import annotations

import html as html_lib
import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from cc.services.sender_client import SenderClient, SenderError, idempotency_key, is_configured

logger = logging.getLogger("emajinet.comms")

SITE = "https://emajinet.africa"
PLACEHOLDERS = {"first_name", "business_name", "vertical"}
_PH = re.compile(r"\{\{\s*(\w+)\s*\}\}")
UNSUB_SALT = "emajinet.marketing.unsubscribe"
ACTIVE_DAYS = 30


@dataclass
class Recipient:
    user_id: int
    email: str
    first_name: str
    business_name: str
    vertical: str


# ---------------------------------------------------------------- audience
def audience_options() -> dict:
    from tenants.models import Business
    from billing.models import Subscription
    return {
        "verticals": [c for c in Business._meta.get_field("business_kind").choices if c[0]],
        "subscription_statuses": [
            ("trial", "On trial"), ("active", "Paying"), ("grace", "Grace period"),
            ("expired", "Expired"), ("canceled", "Cancelled"),
        ],
        "business_state": [("active", "Active businesses"), ("inactive", "Inactive (suspended) businesses"),
                           ("all", "Active and inactive")],
        "activity": [("", "Everyone"), ("active", f"Signed in within {ACTIVE_DAYS} days"),
                     ("inactive", f"Not signed in for {ACTIVE_DAYS} days")],
        "_sub_model": Subscription,
    }


def eligible_recipients(audience: dict | None = None) -> list[Recipient]:
    """Business owners/managers who opted in to HQ emails, one row per person."""
    from tenants.models import Membership

    audience = audience or {}
    qs = (Membership.objects
          .filter(status="ACTIVE", role__in=["MANAGER", "BAR_MANAGER"],
                  user__is_active=True,
                  user__email_notification_preference__marketing_emails=True,
                  user__email_notification_preference__marketing_unsubscribed_at__isnull=True)
          .exclude(user__email="")
          .select_related("user", "business"))
    # Businesses: active by default; "inactive" = suspended/closed workspaces
    # (their people still opted in, e.g. for a "come back" note); "all" = both.
    state = audience.get("business_state") or "active"
    if state == "active":
        qs = qs.filter(business__status="ACTIVE")
    elif state == "inactive":
        qs = qs.exclude(business__status="ACTIVE")
    # Specific people (an individual email): still only those who opted in.
    people = [e.strip().lower() for e in (audience.get("emails") or []) if e and "@" in e]
    if people:
        from django.db.models import Q
        q = Q()
        for e in people[:200]:
            q |= Q(user__email__iexact=e)
        qs = qs.filter(q)
    verticals = [v for v in (audience.get("verticals") or []) if v]
    if verticals:
        qs = qs.filter(business__business_kind__in=verticals)
    statuses = [s for s in (audience.get("subscription_statuses") or []) if s]
    if statuses:
        expanded = set(statuses)
        if "trial" in expanded:
            expanded |= {"trialing"}
        if "canceled" in expanded:
            expanded |= {"cancelled"}
        qs = qs.filter(business__subscription__status__in=expanded)
    activity = audience.get("activity") or ""
    cutoff = timezone.now() - timedelta(days=ACTIVE_DAYS)
    if activity == "active":
        qs = qs.filter(user__last_login__gte=cutoff)
    elif activity == "inactive":
        from django.db.models import Q
        qs = qs.filter(Q(user__last_login__lt=cutoff) | Q(user__last_login__isnull=True))

    seen: dict[str, Recipient] = {}
    for m in qs.order_by("user_id", "business_id"):
        email = (m.user.email or "").strip().lower()
        if not email or "@" not in email or email in seen:
            continue
        seen[email] = Recipient(
            user_id=m.user_id, email=email,
            first_name=(m.user.first_name or "").strip(),
            business_name=m.business.name,
            vertical=(m.business.get_business_kind_display() if m.business.business_kind else ""),
        )
    return list(seen.values())


# ---------------------------------------------------------------- rendering
def unsubscribe_url(user_id: int) -> str:
    token = signing.dumps({"u": user_id}, salt=UNSUB_SALT)
    return SITE + reverse("notifications:marketing_unsubscribe", args=[token])


def user_from_unsubscribe_token(token: str):
    try:
        data = signing.loads(token, salt=UNSUB_SALT, max_age=60 * 60 * 24 * 365)
    except signing.BadSignature:
        return None
    return get_user_model().objects.filter(pk=data.get("u")).first()


def _fill(text: str, values: dict) -> str:
    return _PH.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def body_to_html(body: str, values: dict) -> str:
    """Escape the plain-text body, fill placeholders, paragraphs + links."""
    safe_values = {k: html_lib.escape(v) for k, v in values.items()}
    escaped = _fill(html_lib.escape(body), safe_values)
    escaped = re.sub(r"(https://[^\s<]+)", r'<a href="\1" style="color:#E8590C">\1</a>', escaped)
    paras = [p.strip() for p in re.split(r"\n\s*\n", escaped) if p.strip()]
    return "".join(f'<p style="margin:0 0 16px">{p.replace(chr(10), "<br>")}</p>' for p in paras)


def render_email(*, subject: str, preheader: str, body: str, values: dict, unsubscribe: str) -> tuple[str, str, str]:
    """(subject, html, text) in the Emajinet branded layout."""
    subj = _fill(subject, values)
    html = render_to_string("emails/branded_base.html", {
        "subject": subj, "preheader": _fill(preheader, values),
        "content_html": body_to_html(body, values), "unsubscribe_url": unsubscribe, "site": SITE,
    })
    text = _fill(body, values) + (f"\n\n--\nEmajinet · {SITE}\nUnsubscribe: {unsubscribe}\n" if unsubscribe else "")
    return subj, html, text


def sample_values(r: Recipient | None = None) -> dict:
    if r is None:
        return {"first_name": "Chikondi", "business_name": "Sample Shop", "vertical": "Phones"}
    return {"first_name": r.first_name or "there", "business_name": r.business_name, "vertical": r.vertical}


def campaign_html(campaign) -> str:
    """One HTML for the whole Sender campaign: first name becomes Sender's
    merge tag, other placeholders get neutral wording, Sender's own
    unsubscribe tag goes in the footer (Sender refuses campaigns without it)."""
    values = {"first_name": "{{ firstname }}", "business_name": "your business", "vertical": "your business"}
    _s, html, _t = render_email(subject=campaign.subject, preheader=campaign.preheader, body=campaign.body,
                                values=values, unsubscribe="{{unsubscribe_link}}")
    return html


# ---------------------------------------------------------------- test send
def allowed_test_addresses(user) -> list[str]:
    allowed = [e.lower() for e in getattr(settings, "SENDER_TEST_EMAILS", []) or []]
    if getattr(user, "email", ""):
        allowed.append(user.email.lower())
    return sorted(set(allowed))


def send_test(campaign, *, to: str, by_user) -> None:
    to = (to or "").strip().lower()
    if to not in allowed_test_addresses(by_user):
        raise ValueError("Test emails go only to your own address or a designated test address.")
    subject, html, text = render_email(subject=campaign.subject, preheader=campaign.preheader,
                                       body=campaign.body, values=sample_values(),
                                       unsubscribe=SITE + "/")
    msg = EmailMultiAlternatives(f"[Test] {subject}", text, settings.DEFAULT_FROM_EMAIL, [to],
                                 headers={"X-Idempotency-Key": f"comms-test-{campaign.pk}-{timezone.now().timestamp()}"})
    msg.attach_alternative(html, "text/html")
    msg.send(fail_silently=False)
    campaign.test_sent_to = to
    campaign.test_sent_at = timezone.now()
    campaign.save(update_fields=["test_sent_to", "test_sent_at", "updated_at"])


# ---------------------------------------------------------------- readiness
PROVIDER_CACHE_KEY = "hq:comms:sender-ping"
PROVIDER_OK_KEY = "hq:comms:sender-last-ok"


def bulk_paused() -> bool:
    try:
        from hq.models import PlatformSwitch

        return PlatformSwitch.is_active(PlatformSwitch.COMMS_BULK_PAUSED)
    except Exception:  # table missing during a deploy: fail safe (paused)
        logger.warning("comms pause switch unreadable; treating as paused")
        return True


def check_provider(force: bool = False, client: SenderClient | None = None) -> dict:
    """Ask Sender.net whether the token and account work. Cached for 10 minutes.

    Returns {"state": ok|blocked|unknown, "detail": str, "checked_at": dt, "last_ok": dt|None}.
    Never includes the token.
    """
    from django.core.cache import cache

    if not force:
        hit = cache.get(PROVIDER_CACHE_KEY)
        if hit:
            return hit
    now = timezone.now()
    if not is_configured():
        out = {"state": "unknown", "detail": "Not checked: Sender.net is not switched on in Emajinet.",
               "checked_at": now}
    else:
        try:
            (client or SenderClient()).ping()
            cache.set(PROVIDER_OK_KEY, now, 60 * 60 * 24 * 30)
            out = {"state": "ok", "detail": "Sender.net accepted Emajinet's token.", "checked_at": now}
        except SenderError as exc:
            status = getattr(exc, "status", 0)
            if status in (401, 403):
                detail = (f"Sender.net refused the token ({exc}). If the account is suspended or the token "
                          "was revoked, only Sender.net support or a new API token fixes this; Emajinet cannot "
                          "override it.")
            elif status == 0:
                detail = f"Could not reach Sender.net ({exc}). Try again in a few minutes."
            else:
                detail = f"Sender.net answered with an error ({exc})."
            out = {"state": "blocked" if status in (401, 403) else "unknown", "detail": detail, "checked_at": now}
    out["last_ok"] = cache.get(PROVIDER_OK_KEY)
    cache.set(PROVIDER_CACHE_KEY, out, 600)
    return out


def audience_breakdown() -> dict:
    """Why the opted-in audience is the size it is (counts only, no personal data)."""
    from tenants.models import Membership

    base = (Membership.objects.filter(status="ACTIVE", role__in=["MANAGER", "BAR_MANAGER"], user__is_active=True,
                                      business__status="ACTIVE")
            .exclude(user__email=""))
    people = base.values("user_id").distinct().count()
    opted = (base.filter(user__email_notification_preference__marketing_emails=True,
                         user__email_notification_preference__marketing_unsubscribed_at__isnull=True)
             .values("user_id").distinct().count())
    unsubscribed = (base.filter(user__email_notification_preference__marketing_unsubscribed_at__isnull=False)
                    .values("user_id").distinct().count())
    return {"managers_with_email": people, "opted_in": opted, "unsubscribed": unsubscribed,
            "never_opted_in": max(people - opted - unsubscribed, 0)}


def readiness(force_provider: bool = False) -> dict:
    """Every prerequisite for a bulk campaign, each with its source and the fix."""
    sender_on = bool(getattr(settings, "SENDER_ENABLED", False))
    token = bool(getattr(settings, "SENDER_API_TOKEN", ""))
    bulk_env = bool(getattr(settings, "SENDER_BULK_ENABLED", False))
    paused = bulk_paused()
    provider = check_provider(force=force_provider)
    aud = audience_breakdown()
    tests = list(getattr(settings, "SENDER_TEST_EMAILS", []) or [])
    checks = [
        {"key": "sender", "label": "Sender.net switched on", "source": "Emajinet setting",
         "state": "ok" if sender_on else "blocked",
         "detail": "SENDER_ENABLED is on." if sender_on else "Set SENDER_ENABLED=1 on Render."},
        {"key": "token", "label": "API token present", "source": "Emajinet setting",
         "state": "ok" if token else "blocked",
         "detail": "A token is set (never shown here)." if token else "Set SENDER_API_TOKEN on Render."},
        {"key": "provider", "label": "Sender.net account accepts the token", "source": "Sender.net, live",
         "state": provider["state"], "detail": provider["detail"],
         "checked_at": provider.get("checked_at"), "last_ok": provider.get("last_ok")},
        {"key": "sender_identity", "label": "Sender identity", "source": "Emajinet setting",
         "state": "ok",
         "detail": f"From {getattr(settings, 'SENDER_FROM_NAME', '')} <{getattr(settings, 'SENDER_FROM_EMAIL', '')}>, "
                   f"replies to {getattr(settings, 'SENDER_REPLY_TO', '')}. The domain must be verified in Sender.net."},
        {"key": "bulk_switch", "label": "Bulk sending safety switch", "source": "Emajinet setting",
         "state": "ok" if bulk_env else "blocked",
         "detail": ("SENDER_BULK_ENABLED is on." if bulk_env else
                    "Off by design until test sends look right. The platform owner sets SENDER_BULK_ENABLED=1 "
                    "on Render; it cannot be switched on from this page.")},
        {"key": "pause", "label": "HQ emergency pause", "source": "HQ switch",
         "state": "blocked" if paused else "ok",
         "detail": "Paused from this page. Resume below." if paused else "Not paused."},
        {"key": "audience", "label": "People who agreed to HQ emails", "source": "Emajinet records",
         "state": "ok" if aud["opted_in"] else "blocked",
         "detail": (f"{aud['opted_in']} of {aud['managers_with_email']} managers opted in; "
                    f"{aud['never_opted_in']} never ticked the box; {aud['unsubscribed']} unsubscribed. "
                    "Consent is never assumed.")},
        {"key": "tests", "label": "Test addresses", "source": "Emajinet setting",
         "state": "ok" if tests else "warn",
         "detail": (f"{len(tests)} test address(es) set." if tests else
                    "No SENDER_TEST_EMAILS set: tests go only to your own HQ email.")},
    ]
    blocking = [c for c in checks if c["state"] == "blocked"]
    return {"checks": checks, "ready": not blocking, "blocking": blocking, "paused": paused,
            "audience": aud, "limit": int(getattr(settings, "SENDER_MAX_CAMPAIGN_RECIPIENTS", 2000))}


# ---------------------------------------------------------------- bulk send
class CampaignBlocked(Exception):
    pass


def check_can_send(campaign, typed_count: str) -> list[Recipient]:
    from notifications.models import CommsCampaign
    if campaign.status != CommsCampaign.Status.DRAFT:
        raise CampaignBlocked("This campaign has already been sent or is sending.")
    if not getattr(settings, "SENDER_BULK_ENABLED", False) or not is_configured():
        raise CampaignBlocked("Bulk sending is switched off. Ask the platform owner to enable it.")
    if bulk_paused():
        raise CampaignBlocked("Sending is paused by HQ. Resume it on the Communications page first.")
    if not campaign.test_sent_at:
        raise CampaignBlocked("Send yourself a test first and check it on your phone.")
    recipients = eligible_recipients(campaign.audience)
    if not recipients:
        raise CampaignBlocked("Nobody in this audience has agreed to receive HQ emails.")
    limit = int(getattr(settings, "SENDER_MAX_CAMPAIGN_RECIPIENTS", 2000))
    if len(recipients) > limit:
        raise CampaignBlocked(f"{len(recipients)} recipients is over the {limit} limit for one campaign.")
    if str(typed_count).strip() != str(len(recipients)):
        raise CampaignBlocked(f"Type {len(recipients)} to confirm the number of people this goes to.")
    return recipients


def send_campaign(campaign, *, approved_by, typed_count: str, client: SenderClient | None = None) -> int:
    """Approve and send through Sender.net. Returns the number of recipients."""
    from notifications.models import CommsCampaign, NotificationPreference

    with transaction.atomic():
        campaign = CommsCampaign.objects.select_for_update().get(pk=campaign.pk)
        recipients = check_can_send(campaign, typed_count)
        campaign.status = CommsCampaign.Status.SENDING
        campaign.approved_by = approved_by
        campaign.approved_at = timezone.now()
        campaign.recipient_count = len(recipients)
        campaign.save()

    client = client or SenderClient()
    try:
        group_id = campaign.sender_group_id or client.create_group(f"Emajinet HQ #{campaign.pk} {campaign.title}")
        campaign.sender_group_id = group_id
        campaign.save(update_fields=["sender_group_id", "updated_at"])
        added = 0
        for r in recipients:
            res = client.upsert_subscriber(email=r.email, firstname=r.first_name, groups=[group_id])
            status = (((res.data.get("data") or {}).get("status") or {}).get("email") or "").lower()
            if status == "unsubscribed":
                NotificationPreference.objects.filter(user_id=r.user_id).update(
                    marketing_emails=False, marketing_unsubscribed_at=timezone.now())
                continue
            added += 1
        if not added:
            raise CampaignBlocked("Everyone in this audience has unsubscribed on Sender.")
        cid = campaign.sender_campaign_id or client.create_campaign(
            title=f"Emajinet HQ #{campaign.pk} {campaign.title}", subject=campaign.subject,
            html=campaign_html(campaign), groups=[group_id], preheader=campaign.preheader,
            idem_key=idempotency_key("hq-campaign", campaign.pk))
        campaign.sender_campaign_id = cid
        campaign.save(update_fields=["sender_campaign_id", "updated_at"])
        client.send_campaign(cid, idem_key=idempotency_key("hq-campaign-send", campaign.pk))
    except (SenderError, CampaignBlocked) as exc:
        campaign.status = CommsCampaign.Status.FAILED if campaign.sender_campaign_id else CommsCampaign.Status.DRAFT
        campaign.last_error = str(exc)[:300]
        campaign.save(update_fields=["status", "last_error", "updated_at"])
        logger.warning("campaign %s not sent: %s", campaign.pk, exc)
        raise CampaignBlocked(str(exc)) from exc

    campaign.status = CommsCampaign.Status.SENT
    campaign.recipient_count = added
    campaign.sent_at = timezone.now()
    campaign.last_error = ""
    campaign.save(update_fields=["status", "recipient_count", "sent_at", "last_error", "updated_at"])
    logger.info("campaign %s sent to %s recipients", campaign.pk, added)
    return added


def refresh_stats(campaign, client: SenderClient | None = None) -> dict:
    if not campaign.sender_campaign_id or not is_configured():
        return campaign.stats or {}
    data = (client or SenderClient()).get_campaign(campaign.sender_campaign_id)
    keep = {k: data.get(k) for k in ("sent_count", "opens", "clicks", "bounces_count",
                                      "unsubscribes", "unsubscribed_count", "status") if k in data}
    keep["updated"] = timezone.now().isoformat()
    campaign.stats = keep
    campaign.save(update_fields=["stats", "updated_at"])
    return keep
