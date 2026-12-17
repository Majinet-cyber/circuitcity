# tenants/services/invites.py
from __future__ import annotations

from typing import Iterable, List, Optional, Tuple, Dict
from datetime import timedelta
import uuid
import logging

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from tenants.models import AgentInvite, Business, Membership

logger = logging.getLogger(__name__)
User = get_user_model()


# ---------------------------------------------------------------------------
# Default location helper
# ---------------------------------------------------------------------------

def get_default_location_for_business(business: Business):
    """
    Return a Location instance to use as the default for new AGENT memberships.
    
    Rules:
    1) If there is a location with name equal (case-insensitive) to business.name,
       return that.
    2) Else, if the business has at least one location, return the first one (stable order).
    3) Else, auto-create a new location tied to this business with a sensible default name
       (business.name) and any required fields set.
    
    This function must never return None.
    
    Args:
        business: Business instance
        
    Returns:
        Location instance (guaranteed non-None)
    """
    try:
        Location = apps.get_model("inventory", "Location")
    except Exception as e:
        logger.error(f"Could not import Location model: {e}")
        raise RuntimeError("Location model is required for agent memberships but could not be imported")
    
    # Rule 1: Try to find a location with name matching business name (case-insensitive)
    location = Location.objects.filter(
        business=business,
        name__iexact=business.name
    ).first()
    
    if location:
        logger.info(f"Found location '{location.name}' matching business name for {business.name}")
        return location
    
    # Rule 2: Try to find any existing location for this business
    location = Location.objects.filter(business=business).order_by("id").first()
    
    if location:
        logger.info(f"Using existing location '{location.name}' as default for {business.name}")
        return location
    
    # Rule 3: Create a new location with sensible defaults
    location = Location.objects.create(
        business=business,
        name=business.name,
        city="",  # Optional field, blank is fine
        is_default=True,  # Mark as default since it's the first/only one
    )
    logger.info(f"Created new default location '{location.name}' for {business.name}")
    return location


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------

@transaction.atomic
def create_agent_invite(
    *,
    tenant: Business,
    created_by: User | None,
    invited_name: str = "",
    email: str = "",
    phone: str = "",
    ttl_days: int = 7,
    message: str = "",
    mark_sent: bool = True,
    generate_temp_password: bool = True,
    location=None,
    role: str = "AGENT",  # NEW: Default to AGENT for backward compatibility
) -> Tuple[AgentInvite, Optional[str]]:
    """
    Create a new invite scoped to a tenant.

    - No schema assumptions beyond AgentInvite fields.
    - Returns (invite instance, temp_password_plaintext or None).
    - If mark_sent=True, status -> SENT.
    - If generate_temp_password=True, creates a temp password (returned plaintext).
    - Role can be "AGENT" (default) or "BAR_MANAGER" (liquor only)
    """
    invited_name = (invited_name or "").strip()
    email = (email or "").strip().lower()
    phone = (phone or "").strip()
    role = (role or "AGENT").upper()  # Normalize role

    if role != "AGENT" and not (role == "BAR_MANAGER" and tenant.business_kind == "liquor"):
        raise ValueError("Choose a valid role for this business.")
    if location and location.business_id != tenant.pk:
        raise ValueError("Choose a location in this business.")
    recipient = None
    if email:
        matches = list(User.objects.filter(email__iexact=email)[:2])
        if len(matches) > 1:
            raise ValueError("This address needs an account review before it can receive an invitation.")
        if matches:
            recipient = matches[0]
            generate_temp_password = False
        # A reissue replaces only this store's outstanding invitation.
        AgentInvite.all_objects.filter(
            business=tenant, email__iexact=email, status__in=["PENDING", "SENT"],
        ).update(status="EXPIRED", expires_at=timezone.now())

    expires_at = timezone.now() + timedelta(days=max(1, int(ttl_days)))

    inv = AgentInvite.all_objects.create(
        business=tenant,
        created_by=created_by,
        recipient_user=recipient,
        invited_name=invited_name,
        email=email,
        phone=phone,
        location=location,
        token=uuid.uuid4().hex,
        status="PENDING",
        message=(message or "").strip(),
        expires_at=expires_at,
        role=role,  # NEW: Store role on invite
    )

    temp_password = None
    if generate_temp_password:
        temp_password = inv.create_and_set_temp_password()
        inv.save(update_fields=["temp_password_hash", "temp_password_used"])

    if mark_sent:
        inv.mark_sent(save=True)

    return inv, temp_password


def create_agent_invite_simple(
    *,
    tenant: Business,
    created_by: User | None,
    invited_name: str = "",
    email: str = "",
    phone: str = "",
    ttl_days: int = 7,
    message: str = "",
    mark_sent: bool = True,
) -> AgentInvite:
    """
    Simplified version for backwards compatibility.
    Returns just the invite (no temp password).
    """
    inv, _ = create_agent_invite(
        tenant=tenant,
        created_by=created_by,
        invited_name=invited_name,
        email=email,
        phone=phone,
        ttl_days=ttl_days,
        message=message,
        mark_sent=mark_sent,
        generate_temp_password=False,
    )
    return inv


# ---------------------------------------------------------------------------
# Queries (read-only helpers)
# ---------------------------------------------------------------------------

def invites_for_business(tenant: Business) -> List[AgentInvite]:
    """All invites for a tenant (newest first)."""
    return list(AgentInvite.all_objects.filter(business=tenant).order_by("-created_at", "-id"))


def pending_invites_for_business(tenant: Business) -> List[AgentInvite]:
    """
    Invites considered 'pending' for UI (matches AgentInvite.is_pending()).
    """
    items = invites_for_business(tenant)
    return [i for i in items if i.is_pending()]


def annotate_shares(invites: Iterable[AgentInvite], request) -> List[AgentInvite]:
    """
    Attach share fields computed by the model (keeps templates dumb).
    """
    out: List[AgentInvite] = []
    for inv in invites:
        try:
            payload = inv.share_payload(request)
            inv.share_copy_text = payload["copy_text"]
            inv.share_url = payload["url"]
            inv.share_wa = payload["wa_url"]
            inv.share_mailto = payload["mailto_url"]
        except Exception:
            inv.share_copy_text = ""
            inv.share_url = "#"
            inv.share_wa = "#"
            inv.share_mailto = "#"
        out.append(inv)
    return out


# ---------------------------------------------------------------------------
# Lifecycle operations
# ---------------------------------------------------------------------------

@transaction.atomic
def resend_invite(
    *,
    invite: AgentInvite,
    extend_days: int = 7,
    message: str | None = None,
    regenerate_password: bool = False,
) -> Tuple[AgentInvite, Optional[str]]:
    """
    Resend an invite (no duplication). Optionally extends the expiry window.
    - Keeps the same token so previously shared links still work.
    - Status -> SENT.
    - Returns (invite, new_temp_password or None).
    """
    invite = AgentInvite.all_objects.select_for_update().get(pk=invite.pk)
    if invite.joined_user_id or invite.status not in ("PENDING", "SENT"):
        raise ValueError("This invitation is closed.")
    if extend_days and extend_days > 0:
        invite.expires_at = timezone.now() + timedelta(days=extend_days)

    new_password = None
    if regenerate_password and not invite.recipient_user_id and not (
        invite.email and User.objects.filter(email__iexact=invite.email).exists()
    ):
        new_password = invite.create_and_set_temp_password()
        invite.save(update_fields=["temp_password_hash", "temp_password_used", "expires_at"])
    
    invite.save(update_fields=["expires_at"])
    invite.mark_sent(message=message, save=True)
    return invite, new_password


@transaction.atomic
def revoke_invite(*, invite: AgentInvite) -> AgentInvite:
    """
    Soft-revoke by marking EXPIRED (we don't introduce a new status).
    """
    invite.status = "EXPIRED"
    invite.expires_at = invite.expires_at or timezone.now()
    invite.save(update_fields=["status", "expires_at"])
    return invite


def bulk_mark_expired(*, tenant: Business) -> int:
    """
    Scan and mark expired invites. Returns number updated.
    """
    count = 0
    for inv in invites_for_business(tenant):
        changed = inv.mark_expired_if_needed(save=True)
        if changed:
            count += 1
    return count


# ---------------------------------------------------------------------------
# Redemption
# ---------------------------------------------------------------------------

def matches_recipient(invite, user):
    if not user.is_active or (invite.recipient_user_id and invite.recipient_user_id != user.pk):
        return False
    if not invite.email:
        # Link-only invitations are never listed in an inbox.
        return True
    return (invite.email.strip().casefold() == (user.email or "").strip().casefold()
            and not User.objects.filter(email__iexact=invite.email).exclude(pk=user.pk).exists())


def pending_invites_for_user(user):
    """Personal inbox, deliberately across businesses. Never discover invites by name."""
    if not user.is_authenticated or not user.is_active or not (user.email or "").strip():
        return []
    address = user.email.strip()
    joined = Membership.objects.filter(user=user, status__in=["ACTIVE", "SUSPENDED"])
    invites = list(AgentInvite.all_objects.filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
        Q(role="AGENT") | Q(role="BAR_MANAGER", business__business_kind="liquor"),
        Q(recipient_user=user) | Q(recipient_user__isnull=True),
        email__iexact=address, status__in=["SENT", "PENDING"], joined_user__isnull=True,
        business__status="ACTIVE",
    ).exclude(business_id__in=joined.values("business_id")).select_related(
        "business", "location"
    ).order_by("-created_at"))
    if not invites or User.objects.filter(email__iexact=address).exclude(pk=user.pk).exists():
        return []
    # For invitations sent before signup, require either a verified address or
    # proof from the first targeted invitation. Legacy links remain usable.
    trusted = (getattr(getattr(user, "profile", None), "email_verified", False)
               or AgentInvite.all_objects.filter(joined_user=user, email__iexact=address, status="JOINED").exists())
    return [i for i in invites if (i.recipient_user_id or trusted)
            and (not i.location_id or i.location.business_id == i.business_id)]


@transaction.atomic
def accept_invite_by_token(*, token: str, user: User, role: str = "AGENT",
                           force_password_change: bool = False) -> Tuple[AgentInvite, Membership]:
    """Redeem once. Only the stored invitation determines store, location and role."""
    user = User.objects.select_for_update().get(pk=user.pk)
    try:
        inv = AgentInvite.all_objects.select_for_update().get(token=token)
    except AgentInvite.DoesNotExist:
        raise ValueError("Invalid invitation.") from None
    if not matches_recipient(inv, user) or inv.business.status != "ACTIVE":
        raise ValueError("This invitation is unavailable for this account.")
    memberships = Membership.objects.select_for_update().filter(user=user, business=inv.business)
    existing = memberships.filter(status="ACTIVE").first()
    if inv.status == "JOINED" and inv.joined_user_id == user.pk and existing:
        return inv, existing
    if not inv.can_use() or inv.joined_user_id:
        raise ValueError("This invitation was already used or has expired.")
    if memberships.filter(status="SUSPENDED").exists():
        raise ValueError("Please ask the store manager to restore your access.")
    if inv.role != "AGENT" and not (inv.role == "BAR_MANAGER" and inv.business.business_kind == "liquor"):
        raise ValueError("Invalid role for this business.")
    if inv.location_id and inv.location.business_id != inv.business_id:
        raise ValueError("This invitation has an invalid location.")

    if existing:
        mem = existing  # A duplicate invitation cannot move, promote or demote a member.
    else:
        location = None
        if inv.role == "AGENT":
            location = inv.location or get_default_location_for_business(inv.business)
        mem = memberships.filter(location=location).first() or Membership(
            business=inv.business, user=user, location=location)
        mem.status, mem.role = "ACTIVE", inv.role
        mem.save()
        from django.contrib.auth.models import Group
        group, _ = Group.objects.get_or_create(name=f"biz:{inv.business_id}:{mem.role}")
        user.groups.add(group)
        if force_password_change and not Membership.objects.filter(
            user=user, status="ACTIVE"
        ).exclude(business=inv.business).exists():
            profile = getattr(user, "profile", None)
            if profile:
                profile.force_password_change = True
                profile.save(update_fields=["force_password_change"])
        if mem.role == "AGENT":
            transaction.on_commit(lambda: _send_agent_welcome_emails(inv, mem, user), robust=True)
    inv.mark_joined(user=user, save=True)
    if inv.temp_password_hash:
        inv.temp_password_used = True
        inv.save(update_fields=["temp_password_used"])
    return inv, mem


def _send_agent_welcome_emails(invite, membership, user):
    """Send welcome emails to agent and optionally notify managers."""
    from notifications.services import emit_event
    
    # Send welcome email to agent
    if user.email:
        emit_event(
            event_type="WELCOME_AGENT",
            recipients=[user.email],
            dedupe_key=f"WELCOME_AGENT:{membership.business_id}:{user.id}",
            payload={
                "agent_name": user.get_full_name() or user.username,
                "business_name": membership.business.name if membership.business else "",
                "support_contact": "support@emajinet.africa",  # Can be made configurable
            },
            business=membership.business,
        )
    
    # Optionally notify managers (if enabled)
    from notifications.selectors import get_business_manager_emails
    manager_emails = get_business_manager_emails(
        membership.business,
        include_owner=True,
        event_type="IMPORTANT_ALERT",
    )
    if manager_emails:
        emit_event(
            event_type="IMPORTANT_ALERT",
            recipients=manager_emails,
            dedupe_key=f"AGENT_JOINED:{membership.business_id}:{user.id}",
            payload={
                "subject": f"New agent joined: {user.get_full_name() or user.username}",
                "message": f"A new agent ({user.get_full_name() or user.username}) has joined {membership.business.name if membership.business else 'your business'}.",
                "business_name": membership.business.name if membership.business else "",
            },
            business=membership.business,
        )


@transaction.atomic
def accept_invite_with_temp_password(
    *,
    token: str,
    temp_password: str,
    username: str,
    email: str = "",
) -> Tuple[AgentInvite, User, Membership]:
    """
    Accept an invite using the temp password to create a new user account.
    
    - Verifies the temp password matches.
    - Creates a new user with the temp password (they must change it).
    - Attaches the user as an agent to the business.
    
    Returns (invite, user, membership).
    Raises ValueError on invalid token/password.
    """
    try:
        inv = AgentInvite.all_objects.get(token=token)
    except AgentInvite.DoesNotExist:
        raise ValueError("Invalid invite token")
    
    if inv.is_expired():
        inv.status = "EXPIRED"
        inv.save(update_fields=["status"])
        raise ValueError("Invite has expired")
    
    if inv.status == "JOINED":
        raise ValueError("Invite has already been used")
    
    # Verify temp password
    if not inv.check_temp_password(temp_password):
        raise ValueError("Invalid temporary password")
    
    email = (inv.email or email or "").strip().lower()
    if inv.recipient_user_id or (email and User.objects.filter(email__iexact=email).exists()):
        raise ValueError("Sign in with your existing account to accept this invitation.")
    if User.objects.filter(username__iexact=username).exists():
        raise ValueError("Username is already taken")
    
    # Create user with temp password (they'll be forced to change it)
    user = User.objects.create_user(
        username=username,
        password=temp_password,
        email=email or inv.email or "",
        first_name=inv.invited_name.split()[0] if inv.invited_name else "",
    )
    
    # Accept the invite
    inv, mem = accept_invite_by_token(
        token=token,
        user=user,
        role="AGENT",
        force_password_change=True,
    )
    
    return inv, user, mem


# ---------------------------------------------------------------------------
# Small convenience for views
# ---------------------------------------------------------------------------

def share_bundle(invite: AgentInvite, request) -> Dict[str, str]:
    """
    One-liner for views/templates that want all share strings.
    Delegates to the model to avoid duplication.
    """
    return invite.share_payload(request)


def get_invite_email_content(invite: AgentInvite, request, temp_password: Optional[str] = None) -> Dict[str, str]:
    """
    Generate email content for an invite including the temp password.
    """
    payload = invite.share_payload(request)
    
    biz_name = invite.business.name if invite.business else "the team"
    agent_name = invite.invited_name or "there"
    
    text = f"""Hi {agent_name},

You have been invited to join {biz_name} as an Agent.

Click here to get started: {payload['url']}
"""
    
    if temp_password:
        text += f"""
Your temporary password is: {temp_password}

You will be asked to change this password when you first log in.
"""
    
    text += f"""
This invite expires on {invite.expires_at:%b %d, %Y at %H:%M}.

Best regards,
{biz_name}
"""
    
    return {
        "subject": f"Join {biz_name}",
        "text": text,
        "url": payload["url"],
        "temp_password": temp_password,
    }
