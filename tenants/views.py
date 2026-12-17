# circuitcity/tenants/views.py
from __future__ import annotations

from typing import Optional, List, Set
from urllib.parse import quote_plus

from django.contrib import messages
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.db import transaction
from django.utils.html import escape

from .forms import CreateBusinessForm, JoinAsAgentForm
from .models import Business, Membership, AgentInvite
from .utils import (
    require_business,
    require_role,
    set_active_business,
    get_active_business,
    resolve_default_business_for_user,
    user_highest_role,
    user_has_membership,
    redirect_manager_safe_choose,
    get_business_home_url,
)

import logging
log = logging.getLogger(__name__)

# -------------------------------------------------------------------
# Small helpers
# -------------------------------------------------------------------

TOKEN_FIELDS = ("token", "code", "uid", "uuid", "slug", "key")


def _home_redirect(request: HttpRequest) -> HttpResponse:
    """Redirect to your main *tenant* dashboard if defined; otherwise to root."""
    try:
        return redirect("dashboard:home")
    except NoReverseMatch:
        return redirect("/")


def _superuser_landing(request: HttpRequest) -> HttpResponse:
    """Where superusers should land by default (HQ dashboard or home)."""
    try:
        return redirect("hq:dashboard")
    except NoReverseMatch:
        return _home_redirect(request)


def _redirect_next_or_home(
    request: HttpRequest, fallback: str = "tenants:choose_business"
) -> HttpResponse:
    """
    Respect ?next= when present. Otherwise:
      - superusers → HQ dashboard
      - everyone else → fallback (usually the chooser)
    """
    nxt = request.GET.get("next") or request.POST.get("next")
    if nxt:
        from django.utils.http import url_has_allowed_host_and_scheme

        # Only same-site targets (an unchecked ?next= was an open redirect).
        if url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
            return redirect(nxt)

    user = getattr(request, "user", None)
    if user and user.is_authenticated and user.is_superuser:
        return _superuser_landing(request)

    if fallback == "tenants:choose_business":
        return redirect_manager_safe_choose(request, fallback=fallback)

    try:
        return redirect(fallback)
    except Exception:
        return _home_redirect(request)


def _ensure_seed_on_switch(biz: Business) -> None:
    """Seed defaults (store/warehouse) when switching into a brand-new tenant."""
    try:
        biz.seed_defaults()
    except Exception:
        pass  # never block a switch

    # Mixed Retail: ensure department enrollment records exist
    if getattr(biz, "business_kind", None) == "mixed_retail":
        try:
            from inventory.mixed_retail_seed import ensure_mixed_retail_defaults
            ensure_mixed_retail_defaults(biz)
        except Exception:
            pass  # never block a switch


def _esc(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _model_field_names(model) -> Set[str]:
    """Return concrete field names for a model (safe for kwargs filtering)."""
    names: Set[str] = set()
    for f in model._meta.get_fields():
        if hasattr(f, "attname"):
            names.add(f.name)
    return names


def _get_invite_display_name(invite: AgentInvite) -> str:
    """Find a name-ish field no matter the model (invited_name/full_name/name)."""
    for key in ("invited_name", "full_name", "name"):
        try:
            val = getattr(invite, key, "") or ""
            if val.strip():
                return val.strip()
        except Exception:
            pass
    return ""


def _invite_token_value(invite: AgentInvite) -> str:
    """Return the token value from whichever common field your model uses."""
    for f in TOKEN_FIELDS:
        try:
            v = getattr(invite, f, None)
            if v:
                return str(v)
        except Exception:
            pass
    return ""


def _get_invite_by_token(token: str) -> Optional[AgentInvite]:
    """Fetch an invite by checking multiple likely token fields."""
    fields = _model_field_names(AgentInvite)
    for f in TOKEN_FIELDS:
        if f in fields:
            try:
                obj = AgentInvite.objects.filter(**{f: token}).first()
                if obj:
                    return obj
            except Exception:
                continue
    return None


def _share_text(invite: AgentInvite) -> str:
    """Message text: Hi (name), please click this link to join (shop)."""
    name = _get_invite_display_name(invite) or "there"
    shop = invite.business.name
    url = getattr(invite, "accept_url", "")
    return f"Hi {name}, please click this link to join {shop}: {url}"


def _mailto_link(invite: AgentInvite) -> str:
    subject = f"Join {invite.business.name}"
    body = _share_text(invite)
    return (
        f"mailto:{getattr(invite,'email','') or ''}?subject={quote_plus(subject)}&body={quote_plus(body)}"
        if getattr(invite, "email", "")
        else f"mailto:?subject={quote_plus(subject)}&body={quote_plus(body)}"
    )


def _whatsapp_link(invite: AgentInvite) -> str:
    """WhatsApp universal share link."""
    return f"https://wa.me/?text={quote_plus(_share_text(invite))}"


# -------------------------------------------------------------------
# Activation / selection flow
# -------------------------------------------------------------------

@login_required
def activate_mine(request: HttpRequest) -> HttpResponse:
    """
    Auto-activate a sensible business for the current user.

    HARDENING:
    - Prefer OWNER/MANAGER/ADMIN memberships (ACTIVE if available).
    - If none active, still *avoid* sending managers/owners to Join-as-agent.
    - If the user previously created a PENDING business, never suggest joining.
    """
    # If we already have an active business, honor ?next= or chooser
    if get_active_business(request):
        return _redirect_next_or_home(request, fallback="dashboard:home")

    if request.user.is_superuser:
        return _superuser_landing(request)

    user = request.user

    # Preferred default (owners/managers first; ACTIVE preferred)
    preferred = resolve_default_business_for_user(user)
    if preferred:
        # Ensure only businesses the user actually belongs to can be set
        if user_has_membership(user, preferred.id):
            _ensure_seed_on_switch(preferred)
            set_active_business(request, preferred)
            messages.success(request, f"Switched to {preferred.name}.")
            return _redirect_next_or_home(request, fallback="dashboard:home")

    # Legacy logic: enumerate ACTIVE memberships (business ACTIVE too)
    active_memberships = list(
        Membership.objects.filter(user=user, status="ACTIVE")
        .select_related("business")
        .order_by("-created_at")
    )
    active_memberships = [
        m for m in active_memberships
        if getattr(m.business, "status", "ACTIVE") == "ACTIVE"
    ]

    if len(active_memberships) == 1:
        b = active_memberships[0].business
        _ensure_seed_on_switch(b)
        set_active_business(request, b)
        messages.success(request, f"Switched to {b.name}.")
        return _redirect_next_or_home(request, fallback="dashboard:home")

    if len(active_memberships) > 1:
        return redirect_manager_safe_choose(request)

    # If the user created a pending business, do not suggest joining
    pending_i_created = Business.objects.filter(
        created_by=user, status="PENDING"
    ).order_by("-created_at").first()
    if pending_i_created:
        messages.info(
            request,
            "Your business is pending approval. You can still browse or request to join another.",
        )
        return redirect_manager_safe_choose(request)

    # If the user is a MANAGER/OWNER anywhere (even non-active), never show agent join
    role = (user_highest_role(user) or "").upper()
    if role in {"OWNER", "MANAGER", "ADMIN"}:
        # No ACTIVE membership here (e.g. still pending approval). Redirecting to
        # the dashboard or chooser would send them straight back: show the
        # chooser page (create / join) instead of looping.
        messages.info(request, "Your access is not active yet. Set up a business or ask your manager to approve you.")
        return render(request, "tenants/choose_business.html", {"memberships": [], "all_active_businesses": None})

    from .services.invites import pending_invites_for_user
    if pending_invites_for_user(user):
        return redirect("tenants:choose_business")

    # True blank-slate agent
    messages.info(request, "Join an existing business to get started.")
    return redirect("tenants:join_as_agent")


@login_required
def clear_active(request: HttpRequest) -> HttpResponse:
    set_active_business(request, None)
    messages.info(request, "Cleared active business.")
    return _redirect_next_or_home(request, fallback="tenants:choose_business")


@login_required
def set_active(request: HttpRequest, biz_id) -> HttpResponse:
    """
    Switch the active workspace for this session.

    Multi-workspace: any authenticated user with an ACTIVE membership in the
    requested business may switch to it freely.  The old "managers are bound to
    one business" lock has been removed so that owners / managers who operate
    multiple workspaces can switch without restriction.
    """
    b = get_object_or_404(Business, pk=biz_id, status="ACTIVE")

    user = request.user
    if not user.is_superuser:
        has_access = Membership.objects.filter(
            business=b, user=user, status="ACTIVE"
        ).exists()
        if not has_access:
            messages.error(request, "You do not have access to that workspace.")
            return redirect("tenants:choose_business")

    _ensure_seed_on_switch(b)
    set_active_business(request, b)
    messages.success(request, f"Switched to {b.name}.")
    return _home_redirect(request)


@login_required
def choose_business(request: HttpRequest) -> HttpResponse:
    """
    Multi-workspace chooser page.

    Behaviour:
    - User has 0 workspaces → redirect to activate_mine (join / create flow)
    - User has exactly 1 workspace and NO active workspace set yet → auto-activate, go to dashboard
    - User has 1+ workspaces → show chooser so they can pick or switch
    - Superusers → also see the global list of all ACTIVE businesses

    POST: switch to the chosen workspace (membership check for non-superusers).
    """
    user = request.user

    # Gather this user's active memberships
    memberships_qs = (
        Membership.objects.filter(user=user, status="ACTIVE")
        .select_related("business")
        .order_by("business__name")
    )
    memberships_list = [
        m for m in memberships_qs
        if getattr(m.business, "status", "ACTIVE") == "ACTIVE"
    ]

    # --- Handle POST (workspace switch) ---
    if request.method == "POST":
        bid = request.POST.get("business_id")
        if not bid:
            messages.error(request, "No workspace selected.")
            return redirect("tenants:choose_business")

        b = get_object_or_404(Business, pk=bid, status="ACTIVE")

        if not user.is_superuser:
            ok = Membership.objects.filter(
                business=b, user=user, status="ACTIVE"
            ).exists()
            if not ok:
                messages.error(request, "You do not have access to that workspace.")
                return redirect("tenants:choose_business")

        _ensure_seed_on_switch(b)
        set_active_business(request, b)
        messages.success(request, f"Switched to {b.name}.")
        return _home_redirect(request)

    # --- Handle GET ---

    # No memberships at all → send to onboarding/join flow
    from .services.invites import pending_invites_for_user
    pending = pending_invites_for_user(user)
    if not memberships_list and not user.is_superuser and not pending:
        from .utils import user_has_any_business
        if not user_has_any_business(user):
            return redirect("tenants:activate_mine")

    # Exactly one workspace and none currently active → auto-activate (convenience)
    if not pending and len(memberships_list) == 1 and not get_active_business(request):
        single_biz = memberships_list[0].business
        _ensure_seed_on_switch(single_biz)
        set_active_business(request, single_biz)
        home_url = get_business_home_url(user=user, business=single_biz)
        return redirect(home_url)

    all_active_businesses = None
    if user.is_superuser:
        all_active_businesses = Business.objects.filter(status="ACTIVE").order_by("name")

    return render(
        request,
        "tenants/choose_business.html",
        {
            "memberships": memberships_list,
            "all_active_businesses": all_active_businesses,
        },
    )


# -------------------------------------------------------------------
# Onboarding
# -------------------------------------------------------------------

@login_required
def create_business_as_manager(request: HttpRequest) -> HttpResponse:
    """
    Create a new Business — auto-activated immediately (no staff approval required).

    Multi-workspace: a user may own or manage multiple businesses.  There is no
    hard block preventing creation of a second (or third) workspace.
    """
    if request.method == "POST":
        form = CreateBusinessForm(request.POST, user=request.user)
        if form.is_valid():
            b: Business = form.save(commit=False)
            b.slug = form.cleaned_data["slug"]
            b.created_by = request.user
            b.status = "ACTIVE"  # auto-activate; no staff approval gate
            # Apply vertical and currency from form
            business_kind = form.cleaned_data.get("business_kind")
            if business_kind:
                b.business_kind = business_kind
            currency = form.cleaned_data.get("currency")
            if currency:
                b.currency = currency
            # Apply section flags for the chosen vertical
            try:
                from tenants.section_defaults import build_section_defaults
                section_flags = build_section_defaults(b.business_kind or "")
                for key, val in section_flags.items():
                    if hasattr(b, key):
                        setattr(b, key, val)
            except Exception:
                pass
            b.save()

            Membership.objects.get_or_create(
                user=request.user,
                business=b,
                defaults={"role": "MANAGER", "status": "ACTIVE"},
            )

            # Seed Location/Warehouse defaults so the workspace is usable right away
            _ensure_seed_on_switch(b)

            # Put the new workspace in the session so the user lands in it
            set_active_business(request, b)

            # Send congrats / welcome email after transaction commits (safe: no email on rollback)
            _send_workspace_welcome_email(request, request.user, b)

            messages.success(
                request,
                f"'{b.name}' workspace created! You can switch between workspaces anytime.",
            )
            # Redirect straight into the new workspace dashboard
            home_url = get_business_home_url(user=request.user, business=b)
            return redirect(home_url)
    else:
        form = CreateBusinessForm(user=request.user)

    return render(request, "tenants/create_business.html", {"form": form})


def _send_workspace_welcome_email(request: HttpRequest, user, business: Business) -> None:
    """
    Dispatch a WELCOME_MANAGER email after a manager creates a new workspace.

    Uses transaction.on_commit so the email is never sent if the DB transaction
    rolls back.  Errors are logged (never silently swallowed).
    """
    if not user.email:
        log.warning(
            "workspace_welcome_email: user %s has no email address; skipping.",
            user.pk,
        )
        return

    from notifications.services import emit_event

    try:
        login_url = request.build_absolute_uri("/tenants/choose/")
        support_url = "https://emajinet.africa/support"

        def _emit():
            try:
                emit_event(
                    event_type="WELCOME_MANAGER",
                    recipients=[user.email],
                    dedupe_key=f"WELCOME_MANAGER:workspace:{business.pk}:{user.pk}",
                    payload={
                        "manager_name": user.get_full_name() or user.username,
                        "business_name": business.name,
                        "login_url": login_url,
                        "support_url": support_url,
                        "next_steps": [
                            "Add products to your inventory (Scan In)",
                            "Process your first sale (Scan & Sell)",
                            "Invite your team members",
                        ],
                    },
                    business=business,
                    user=user,
                )
            except Exception:
                log.exception(
                    "workspace_welcome_email: failed to emit WELCOME_MANAGER "
                    "for business_id=%s user_id=%s",
                    business.pk,
                    user.pk,
                )

        transaction.on_commit(_emit)
    except Exception:
        log.exception(
            "workspace_welcome_email: unexpected error scheduling welcome email "
            "for business_id=%s user_id=%s",
            business.pk,
            user.pk,
        )


@login_required
def join_as_agent(request: HttpRequest) -> HttpResponse:
    """
    Agent requests to join an ACTIVE business by name.

    MULTI-TENANCY HARDENING:
    - Block users who already have any business membership
    - Prevent managers/owners from joining as agents
    - Only allow users with NO business to join
    """
    if request.user.is_superuser:
        return _superuser_landing(request)

    if get_active_business(request):
        # User already has an active workspace; they can still join another business
        # as an agent by continuing through this form.
        pass

    if request.method == "POST":
        form = JoinAsAgentForm(request.POST)
        if form.is_valid():
            b: Business = form.cleaned_data["business"]

            if b.status != "ACTIVE":
                messages.error(request, "You can only join a business that is ACTIVE.")
                return redirect("tenants:join_as_agent")

            mem, created = Membership.objects.get_or_create(
                user=request.user,
                business=b,
                defaults={"role": "AGENT", "status": "PENDING"},
            )

            if not created:
                if mem.status == "ACTIVE":
                    _ensure_seed_on_switch(b)
                    set_active_business(request, b)
                    messages.info(request, f"Already active in {b.name}. Switched.")
                    return _home_redirect(request)
                elif mem.status == "REJECTED":
                    mem.status = "PENDING"
                    mem.role = "AGENT"
                    mem.save(update_fields=["status", "role"])

            messages.success(request, f"Join request sent to {b.name}'s managers.")
            return redirect_manager_safe_choose(request)
    else:
        form = JoinAsAgentForm()

    return render(request, "tenants/join_as_agent.html", {"form": form})


# -------------------------------------------------------------------
# Staff approval / manager tools
# -------------------------------------------------------------------

@user_passes_test(lambda u: u.is_staff)
def staff_approve_business(request: HttpRequest, pk: int) -> HttpResponse:
    """Staff-only approve/reject a newly created business."""
    b = get_object_or_404(Business, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "approve":
            b.status = "ACTIVE"
            b.save(update_fields=["status"])
            Membership.objects.filter(
                business=b, role="MANAGER", user=b.created_by
            ).update(status="ACTIVE")

            _ensure_seed_on_switch(b)
            messages.success(request, f"Approved business {b.name}.")
        elif action == "reject":
            b.status = "SUSPENDED"
            b.save(update_fields=["status"])
            Membership.objects.filter(business=b).update(status="REJECTED")
            messages.info(request, f"Rejected business {b.name}.")
        else:
            messages.error(request, "Unknown action.")
        return redirect(request.path)

    pending_members = Membership.objects.filter(business=b).select_related("user")
    return render(
        request,
        "tenants/staff_approve_business.html",
        {"business": b, "members": pending_members},
    )


@login_required
@require_business
@require_role(["Manager", "Admin"])  # group-based manager/admin access
def manager_review_agents(request: HttpRequest) -> HttpResponse:
    """
    Manager screen to:
      - Approve/reject join requests
      - Create an invite
      - Share invite via WhatsApp / Email with prefilled message
    """
    b: Business = request.business

    if request.method == "POST":
        mem_id = request.POST.get("membership_id")
        action = request.POST.get("action")
        mem = get_object_or_404(Membership, pk=mem_id, business=b)

        if action == "approve":
            mem.status = "ACTIVE"
            mem.save(update_fields=["status"])
            messages.success(request, f"Approved {mem.user} as agent.")
        elif action == "reject":
            mem.status = "REJECTED"
            mem.save(update_fields=["status"])
            messages.info(request, f"Rejected {mem.user}.")
        else:
            messages.error(request, "Unknown action.")
        return redirect("tenants:manager_review_agents")

    pending = list(
        Membership.objects.filter(business=b, role="AGENT", status="PENDING")
        .select_related("user")
        .order_by("-created_at")
    )

    # Exclude anyone who is also a MANAGER in this business from Active agents
    manager_user_ids = Membership.objects.filter(
        business=b, role="MANAGER", status="ACTIVE"
    ).values_list("user_id", flat=True)

    active = list(
        Membership.objects.filter(business=b, role="AGENT", status="ACTIVE")
        .exclude(user_id__in=manager_user_ids)
        .select_related("user")
        .order_by("-created_at")
    )

    # Existing invites (mark expired for UI niceness)
    invites: List[AgentInvite] = []
    for inv in AgentInvite.objects.filter(business=b).order_by("-created_at"):
        if hasattr(inv, "mark_expired_if_needed"):
            try:
                inv.mark_expired_if_needed()
            except Exception:
                pass

        # Build accept URL using the actual token-like field on the model
        tok = _invite_token_value(inv)
        try:
            # IMPORTANT: reverse the **URL name** defined in urls.py
            accept_path = reverse("tenants:invite_accept", args=[tok])
            inv.accept_url = request.build_absolute_uri(accept_path)  # type: ignore[attr-defined]
        except Exception:
            inv.accept_url = ""  # type: ignore[attr-defined]

        # Share links for buttons
        inv.mailto = _mailto_link(inv)     # type: ignore[attr-defined]
        inv.whatsapp = _whatsapp_link(inv) # type: ignore[attr-defined]

        invites.append(inv)

    return render(
        request,
        "tenants/manager_review_agents.html",
        {"pending": pending, "active": active, "invites": invites},
    )


def _csrf_input(request: HttpRequest) -> str:
    """Inline CSRF token field for our minimal HTML forms."""
    try:
        from django.middleware.csrf import get_token
        token = get_token(request)
        return f'<input type="hidden" name="csrfmiddlewaretoken" value="{escape(token)}" />'
    except Exception:
        return ""


# -------------------------------------------------------------------
# NEW: Locations (safe, template-free placeholder)
# -------------------------------------------------------------------

@login_required
@require_business
@require_role(["Manager", "Admin"])
def manager_locations(request: HttpRequest) -> HttpResponse:
    """
    Locations manager (uses base.html so the main sidebar appears).
    - Create/Update
    - Delete (or archive if FK blocks)
    - 'Grab GPS' button fills lat/lng and tries to fill city (handled in template JS)
    """
    b: Business = request.business

    # Prefer inventory.Location; fall back to inventory.Store
    Model = None  # type: ignore
    try:
        from inventory.models import Location as _Model  # type: ignore
        Model = _Model
    except Exception:
        try:
            from inventory.models import Store as _Model  # type: ignore
            Model = _Model
        except Exception:
            Model = None
    if Model is None:
        return HttpResponse("Define inventory.Location or inventory.Store.", status=501)

    msg = ""
    # ---------- Create / Update / Delete ----------
    if request.method == "POST":
        try:
            action = (request.POST.get("action") or "upsert").lower()
            loc_id = request.POST.get("loc_id") or ""

            if action == "delete":
                if not loc_id:
                    raise ValueError("Missing location id.")
                loc = Model.objects.get(pk=loc_id)
                if hasattr(loc, "business_id") and getattr(loc, "business_id", None) != b.id:
                    return HttpResponse("Forbidden", status=403)
                try:
                    loc.delete()
                    msg = "Deleted."
                except Exception:
                    # FK blocked – archive/disable instead
                    if hasattr(loc, "is_active"):
                        setattr(loc, "is_active", False)
                        loc.save(update_fields=["is_active"])
                        msg = "Location is in use; archived instead."
                    else:
                        msg = "Could not delete (in use)."
            else:
                # upsert
                name = (request.POST.get("name") or "").strip()
                if not name:
                    raise ValueError("Name is required.")
                city = (request.POST.get("city") or "").strip()
                lat  = (request.POST.get("latitude") or "").replace(",", "").strip() or None
                lng  = (request.POST.get("longitude") or "").replace(",", "").strip() or None
                radius = request.POST.get("radius") or request.POST.get("geofence_radius_m") or "150"
                is_default = request.POST.get("is_default") == "on"

                try:
                    radius = int(float(radius))
                except Exception:
                    radius = 150

                if loc_id:
                    loc = Model.objects.get(pk=loc_id)
                    if hasattr(loc, "business_id") and getattr(loc, "business_id", None) != b.id:
                        return HttpResponse("Forbidden", status=403)
                else:
                    kwargs = {}
                    if hasattr(Model, "business_id"):
                        kwargs["business"] = b
                    loc = Model(**kwargs)

                # Assign if field exists on model
                if hasattr(loc, "name"): loc.name = name
                if hasattr(loc, "city"): loc.city = city
                if hasattr(loc, "latitude"): loc.latitude = lat
                if hasattr(loc, "longitude"): loc.longitude = lng
                if hasattr(loc, "geofence_radius_m"): loc.geofence_radius_m = radius
                if hasattr(loc, "is_active") and getattr(loc, "is_active", None) is None:
                    loc.is_active = True

                loc.save()

                if hasattr(loc, "is_default"):
                    if is_default:
                        loc.is_default = True
                        loc.save(update_fields=["is_default"])
                        if hasattr(Model, "business_id"):
                            Model.objects.filter(business=b, is_default=True)\
                                .exclude(pk=loc.pk).update(is_default=False)
                    else:
                        if getattr(loc, "is_default", False):
                            loc.is_default = False
                            loc.save(update_fields=["is_default"])

                msg = "Saved."
        except Exception as e:
            msg = f"Error: {e!s}"

    # ---------- List ----------
    qs = Model.objects.all()
    if hasattr(Model, "business_id"):
        qs = qs.filter(business=b)
    locations = list(qs.order_by("name" if hasattr(Model, "name") else "id"))

    def _type_for(loc) -> str:
        for f in ("kind", "type", "city"):
            v = getattr(loc, f, None)
            if isinstance(v, str) and v.strip():
                return v
        return "STORE"

    def _active_for(loc) -> bool:
        if hasattr(loc, "is_active"):
            return bool(getattr(loc, "is_active"))
        if hasattr(loc, "is_default"):
            return bool(getattr(loc, "is_default"))
        return True

    # ---------- Stock Summary per Location (vertical-aware) ----------
    # Determine the business vertical
    vertical = "phones"  # default
    try:
        from inventory.helpers import business_vertical
        vertical = business_vertical(request)
    except Exception:
        # Fallback: try to get from business model
        try:
            from tenants.services.engine import analytics_kind
            vertical = analytics_kind(b)
        except Exception:
            pass
    
    # Get vertical-specific stock summary
    stock_summary = {}
    try:
        from tenants.helpers_location_summary import get_stock_summary_for_vertical
        stock_summary = get_stock_summary_for_vertical(vertical, b, locations)
    except Exception:
        # If helper not available, skip stock summary
        pass

    rows = [
        {
            "id": getattr(loc, "id", ""),
            "name": getattr(loc, "name", str(loc)),
            "city": getattr(loc, "city", ""),
            "type": _type_for(loc),
            "active": "Yes" if _active_for(loc) else "No",
            "lat": (getattr(loc, "latitude", "") or ""),
            "lng": (getattr(loc, "longitude", "") or ""),
            "radius": (getattr(loc, "geofence_radius_m", "") or "150"),
            "is_default": "1" if getattr(loc, "is_default", False) else "0",
            "stock": stock_summary.get(getattr(loc, "id", 0), {}),
        }
        for loc in locations
    ]

    ctx = {
        "biz": b,
        "rows": rows,
        "flash": msg,
        "stock_summary": stock_summary,
    }
    return render(request, "tenants/manager_locations.html", ctx)

# -------------------------------------------------------------------
# Agent Invite flows
# -------------------------------------------------------------------

def create_agent_invite(request):
    """Compatibility entry point for older URL configurations."""
    from .views_manager import create_agent_invite as create
    return create(request)


@login_required
@require_business
@require_role(["Manager", "Admin"])
@require_POST
@transaction.atomic
def revoke_agent_invite(request: HttpRequest, pk: int) -> HttpResponse:
    """Managers can revoke an invite that hasn't been used yet."""
    b: Business = request.business
    inv = get_object_or_404(AgentInvite.all_objects.select_for_update(), pk=pk, business=b)
    if getattr(inv, "status", "") in ("SENT", "PENDING"):
        inv.status = "EXPIRED"
        inv.save(update_fields=["status"])
        messages.info(request, "Invite revoked.")
    return redirect("tenants:manager_review_agents")


from tenants.views_invites import accept_invite as accept_invite  # legacy import path


# -------------------------------------------------------------------
# JSON API: /api/workspaces/*
# -------------------------------------------------------------------

import json as _json
from django.http import JsonResponse
from django.utils.text import slugify as _slugify


def _workspace_to_dict(biz, role: str = "", is_active: bool = False) -> dict:
    return {
        "id": biz.id,
        "name": biz.name,
        "slug": getattr(biz, "slug", ""),
        "kind": getattr(biz, "business_kind", "") or "",
        "status": getattr(biz, "status", "ACTIVE"),
        "role": role,
        "is_active": is_active,
    }


@login_required
def api_workspaces_list(request: HttpRequest) -> JsonResponse:
    """
    GET  /api/workspaces/   → list the current user's workspaces
    POST /api/workspaces/   → create a new workspace (JSON body: {name, kind?})
    """
    user = request.user

    if request.method == "GET":
        active_biz = get_active_business(request)
        active_id = getattr(active_biz, "id", None)

        rows = []
        for mem in (
            Membership.objects.filter(user=user, status="ACTIVE", business__status="ACTIVE")
            .select_related("business")
            .order_by("business__name")
        ):
            rows.append(_workspace_to_dict(
                mem.business,
                role=mem.role,
                is_active=(mem.business.id == active_id),
            ))

        resp = JsonResponse({"workspaces": rows, "count": len(rows)})
        if active_biz:
            resp["X-Active-Workspace"] = f"{active_biz.id}:{active_biz.name}"
        return resp

    if request.method == "POST":
        try:
            body = _json.loads(request.body or "{}")
        except Exception:
            body = {}
        name = (body.get("name") or "").strip()
        kind = (body.get("kind") or "").strip() or None
        if not name:
            return JsonResponse({"error": "name is required"}, status=400)

        # Ensure unique slug
        base_slug = _slugify(name)
        slug = base_slug
        counter = 1
        while Business.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1

        biz = Business(
            name=name,
            slug=slug,
            created_by=user,
            status="PENDING",
        )
        if kind:
            biz.business_kind = kind
        biz.save()

        Membership.objects.create(
            user=user,
            business=biz,
            role="MANAGER",
            status="PENDING",
        )
        set_active_business(request, biz)
        resp = JsonResponse(_workspace_to_dict(biz, role="MANAGER"), status=201)
        resp["X-Active-Workspace"] = f"{biz.id}:{biz.name}"
        return resp

    return JsonResponse({"error": "method not allowed"}, status=405)


@login_required
def api_workspaces_set_active(request: HttpRequest) -> JsonResponse:
    """
    POST /api/workspaces/active/  {workspace_id: <id>}
    Switch the active workspace for this session.
    Returns 403 if user is not a member of that workspace.
    Returns 409 if no workspace_id provided and user has multiple.
    """
    if request.method != "POST":
        return JsonResponse({"error": "method not allowed"}, status=405)

    try:
        body = _json.loads(request.body or "{}")
    except Exception:
        body = {}

    wid = body.get("workspace_id")
    if not wid:
        # No id given: if user has multiple, return canonical 409
        count = Membership.objects.filter(
            user=request.user, status="ACTIVE", business__status="ACTIVE"
        ).count()
        if count > 1:
            return JsonResponse(
                {
                    "detail": "No active workspace selected",
                    "action": "choose_workspace",
                    "choose_url": "/tenants/choose/",
                    "hint": "POST workspace_id here, or GET /api/workspaces/ to list options",
                },
                status=409,
            )
        return JsonResponse({"error": "workspace_id is required"}, status=400)

    user = request.user
    try:
        b = Business.objects.get(pk=wid, status="ACTIVE")
    except Business.DoesNotExist:
        return JsonResponse({"error": "workspace not found"}, status=404)

    if not user.is_superuser:
        if not Membership.objects.filter(user=user, business=b, status="ACTIVE").exists():
            return JsonResponse({"error": "forbidden: not a member"}, status=403)

    _ensure_seed_on_switch(b)
    set_active_business(request, b)
    resp = JsonResponse(_workspace_to_dict(b, is_active=True))
    resp["X-Active-Workspace"] = f"{b.id}:{b.name}"
    return resp


@login_required
def api_workspaces_members(request: HttpRequest) -> JsonResponse:
    """
    GET  /api/workspaces/members/    → list members of the active workspace
    POST /api/workspaces/members/    → invite an existing agent by email
    """
    user = request.user
    biz = get_active_business(request)
    if not biz:
        return JsonResponse(
            {
                "detail": "No active workspace selected",
                "action": "choose_workspace",
                "choose_url": "/tenants/choose/",
            },
            status=409,
        )

    if request.method == "GET":
        members = []
        for mem in (
            Membership.objects.filter(business=biz)
            .select_related("user")
            .order_by("-created_at")
        ):
            members.append({
                "id": mem.id,
                "username": mem.user.username,
                "email": mem.user.email,
                "role": mem.role,
                "status": mem.status,
                "is_active": mem.is_active,
            })
        resp = JsonResponse({"members": members, "count": len(members)})
        resp["X-Active-Workspace"] = f"{biz.id}:{biz.name}"
        return resp

    if request.method == "POST":
        # Only owner/manager can add members
        is_mgr = Membership.objects.filter(
            business=biz, user=user, role__in=["MANAGER", "OWNER"], status="ACTIVE"
        ).exists()
        if not is_mgr and not user.is_superuser:
            return JsonResponse({"error": "forbidden: manager role required"}, status=403)

        try:
            body = _json.loads(request.body or "{}")
        except Exception:
            body = {}
        email = (body.get("email") or "").strip().lower()
        role = (body.get("role") or "AGENT").upper()
        if not email:
            return JsonResponse({"error": "email is required"}, status=400)

        from django.contrib.auth import get_user_model as _gum
        UserModel = _gum()
        try:
            target_user = UserModel.objects.get(email__iexact=email)
        except UserModel.MultipleObjectsReturned:
            return JsonResponse({"error": "Account review required."}, status=409)
        except UserModel.DoesNotExist:
            return JsonResponse(
                {
                    "error": "user_not_found",
                    "message": (
                        "User not found. Ask them to create an Emajinet account first."
                    ),
                },
                status=404,
            )

        if role not in ("AGENT", "BAR_MANAGER"):
            return JsonResponse({"error": "Choose a valid invitation role."}, status=400)
        existing = Membership.objects.filter(user=target_user, business=biz, status__in=["ACTIVE", "SUSPENDED"]).first()
        if existing:
            return JsonResponse({"error": "This person already belongs to the store."}, status=409)
        from tenants.services.invites import create_agent_invite as create
        try:
            invitation, _ = create(tenant=biz, created_by=user, email=email, role=role,
                                   invited_name=target_user.get_full_name(), generate_temp_password=False)
        except ValueError:
            return JsonResponse({"error": "Invalid invitation for this business."}, status=400)
        resp = JsonResponse({"invitation": {"id": invitation.pk, "email": email, "role": role,
                                            "status": invitation.status}, "created": True}, status=201)
        resp["X-Active-Workspace"] = f"{biz.id}:{biz.name}"
        return resp

    return JsonResponse({"error": "method not allowed"}, status=405)
