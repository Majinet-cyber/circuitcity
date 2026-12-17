"""A shared link is a review page. Joining a store always requires a POST."""
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from tenants.forms import AgentInviteAcceptForm
from tenants.models import AgentInvite
from tenants.services.invites import accept_invite_by_token, matches_recipient
from tenants.utils import set_active_business

User = get_user_model()


def _sign_in(request):
    return redirect_to_login(request.path, reverse("accounts:login"))


def _problem(request, message, status):
    return render(request, "tenants/invite_review.html", {"problem": message}, status=status)


@transaction.atomic
def _register(invite, form, name):
    email = form.cleaned_data["email"]
    # Serialize simultaneous signups from two invitations sent to the same email.
    from django.db import connection
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ["invite:" + email])
    if User.objects.filter(email__iexact=email).exists():
        return None
    base = email.partition("@")[0]
    username = base if not User.objects.filter(username__iexact=base).exists() else f"{base}_{uuid4().hex[:12]}"
    first, _, last = name.partition(" ")
    user = User.objects.create_user(
        email=email, username=username, password=form.cleaned_data["password1"],
        first_name=first[:150], last_name=last[:150],
    )
    accept_invite_by_token(token=invite.token, user=user)
    return user


@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def accept_invite(request, token):
    invite = AgentInvite.all_objects.select_related("business", "location").filter(token=token).first()
    if not invite:
        return _problem(request, "This invitation could not be found.", 404)
    signed_in = request.user.is_authenticated
    if signed_in and not matches_recipient(invite, request.user):
        return _problem(request, "Sign in with the account that received this invitation.", 403)
    if (not invite.can_use() or invite.joined_user_id or invite.business.status != "ACTIVE"
            or (invite.location_id and invite.location.business_id != invite.business_id)):
        return _problem(request, "This invitation has expired or was already used.", 410)

    try:
        if signed_in:
            if request.method == "GET":
                return render(request, "tenants/invite_review.html", {"invite": invite})
            accept_invite_by_token(token=token, user=request.user)
        else:
            email = (invite.email or request.POST.get("email", "")).strip()
            if invite.recipient_user_id or (email and User.objects.filter(email__iexact=email).exists()):
                return _sign_in(request)
            form = AgentInviteAcceptForm(
                data=request.POST if request.method == "POST" else None, initial_email=invite.email,
            )
            if not form.is_valid():
                return render(request, "tenants/invite_accept.html", {"form": form, "invite": invite},
                              status=400 if form.is_bound else 200)
            user = _register(invite, form, (request.POST.get("name") or invite.invited_name).strip())
            if user is None:
                return _sign_in(request)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    except (ValueError, ValidationError):
        return _problem(request, "This invitation cannot be accepted. Ask the store manager to check your access.", 400)
    except IntegrityError:
        return _problem(request, "Your account or invitation changed. Sign in and check your workspaces.", 409)

    set_active_business(request, invite.business)
    messages.success(request, f"You joined {invite.business.name}. Switch stores from your workspace menu.")
    return redirect("dashboard:home")
