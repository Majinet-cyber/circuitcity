"""Endpoints for the dashboard game panel."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from inventory.services.dashboard_game import set_month_target
from tenants.models import Membership
from tenants.utils import get_active_business


@login_required
@require_POST
def set_target(request):
    business = get_active_business(request)
    if business is None:
        return redirect("tenants:activate_mine")
    is_manager = request.user.is_superuser or Membership.objects.filter(
        user=request.user, business=business, status="ACTIVE", role__in=("MANAGER", "BAR_MANAGER")).exists()
    if not is_manager:
        return HttpResponseForbidden("Only a manager can set the sales target.")
    vertical = (business.business_kind or "").lower()
    try:
        set_month_target(business=business, vertical=vertical, amount=request.POST.get("amount", ""),
                         user=request.user)
        messages.success(request, "Monthly target saved.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    nxt = request.POST.get("next") or "/dashboard/"
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = "/dashboard/"
    return redirect(nxt)
