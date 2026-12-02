# inventory/views_gym.py
"""
Views for gym operations: member management, payments, 30-day memberships.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventory.services.gym_payments import member_outstanding

from core.decorators import manager_required
from inventory.authz import require_business_kind
from inventory.business_kinds import BusinessKind
from inventory.helpers import get_active_business
from inventory.models_verticals import (
    GymCheckIn,
    GymMember,
    GymMemberAction,
    GymMemberLog,
    GymMemberStatus,
    GymPayment,
    GymSettings,
    GymPlan,
    GymTrainer,
    GymWalletEntry,
    TrainerFee,
)
from tenants.utils import require_business

# ==============================================================================
# GYM MEMBER CRUD
# ==============================================================================


class GymMemberForm(forms.ModelForm):
    """Form for adding/editing gym members with editable fees"""

    mark_as_paid = forms.BooleanField(
        required=False, initial=False, label="Mark as paid now", help_text="Check to activate membership for 30 days"
    )
    membership_fee = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        label="Membership Fee (MWK)",
        help_text="Monthly membership fee (editable)",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.01", "placeholder": "e.g., 55000.00", "min": "0"}
        ),
    )
    trainer_fee = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        label="Trainer Fee (MWK)",
        help_text="Optional trainer fee if trainer is assigned",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.01", "placeholder": "e.g., 20000.00", "min": "0"}
        ),
    )

    class Meta:
        model = GymMember
        fields = ["name", "phone", "email", "trainer", "notes"]
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Member name",
                    "pattern": "[A-Za-z\\s\\-']+",
                    "title": "Please enter letters only",
                }
            ),
            "phone": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Phone number", "type": "tel", "inputmode": "tel"}
            ),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "Email (optional)"}),
            "trainer": forms.Select(attrs={"class": "form-control"}),
            "notes": forms.Textarea(
                attrs={"class": "form-control", "rows": 3, "placeholder": "Additional notes (optional)"}
            ),
        }
        labels = {
            "trainer": "Assign Trainer (optional)",
        }

    def __init__(self, business=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if business:
            self.fields["trainer"].queryset = GymTrainer.objects.filter(business=business, is_active=True).order_by(
                "name"
            )
        self.fields["trainer"].required = False

    def clean_name(self):
        """Validate member name (text only, no digits)"""
        from core.validators import validate_no_digits
        name = self.cleaned_data.get("name", "").strip()
        if name:
            validate_no_digits(name)
        return name

    def clean_phone(self):
        """Validate phone number format"""
        from core.validators import validate_phone_number_format, clean_phone_number
        phone = self.cleaned_data.get("phone", "").strip()
        if phone:
            validate_phone_number_format(phone)
            # Clean and normalize

            phone = clean_phone_number(phone)
        return phone


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def members_list(request):
    """List all gym members"""
    business = get_active_business(request)

    # Filter: active, archived, or all
    filter_type = request.GET.get("filter", "active")
    members = GymMember.objects.filter(business=business)

    if filter_type == "active":
        members = members.filter(is_active=True, is_archived=False)
    elif filter_type == "archived":
        members = members.filter(is_archived=True)
    # else: show all

    members = members.order_by("-joined_at")

    return render(
        request,
        "inventory/gym/members_list.html",
        {
            "active_tab": "members",  # For navigation highlighting
            "members": members,
            "business": business,
            "filter_type": filter_type,
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def member_add(request):
    """Add a new gym member"""
    business = get_active_business(request)

    # Get gym settings for default fees
    try:
        gym_settings = GymSettings.objects.get(business=business)
    except GymSettings.DoesNotExist:
        gym_settings = GymSettings.objects.create(business=business)

    # Set initial fee values from settings (guard against None)
    initial_data = {
        "membership_fee": gym_settings.default_membership_price or Decimal("0.00"),
        "trainer_fee": gym_settings.default_trainer_fee or Decimal("0.00"),
    }

    if request.method == "POST":
        form = GymMemberForm(business, request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    member = form.save(commit=False)
                    member.business = business

                    # Set fees from form (editable) or defaults from settings (guard against None)
                    member.membership_fee = form.cleaned_data.get("membership_fee") or gym_settings.default_membership_price or Decimal("0.00")

                    # Set has_trainer based on whether a trainer is assigned
                    if member.trainer:
                        member.has_trainer = True
                        member.trainer_fee = form.cleaned_data.get("trainer_fee") or gym_settings.default_trainer_fee or Decimal("0.00")
                    else:
                        member.has_trainer = False
                        member.trainer_fee = Decimal("0.00")
                    
                    # Skip automatic welcome email from signal - we'll send it manually with PDF
                    member._skip_welcome_email = True
                    member.save()

                    # If marked as paid, activate membership for 30 days
                    mark_as_paid = form.cleaned_data.get("mark_as_paid", False)
                    if mark_as_paid:
                        member.set_paid(
                            payment_date=None,  # Today
                            membership_fee=member.membership_fee,
                            trainer_fee=member.trainer_fee,
                            paid_by=request.user,
                        )
                        messages.success(
                            request,
                            f"Member '{member.name}' added and activated. Membership valid until {member.membership_end.strftime('%Y-%m-%d')}.",
                        )
                    else:
                        member.status = GymMemberStatus.PENDING_PAYMENT
                        member.save(update_fields=["status"])
                        messages.success(
                            request, f"Member '{member.name}' added. Remember to mark as paid when payment is received."
                        )

                    # Log the creation
                    GymMemberLog.objects.create(
                        member=member,
                        action=GymMemberAction.CREATED,
                        changes={
                            "name": member.name,
                            "phone": member.phone,
                            "email": member.email,
                            "trainer": member.trainer.name if member.trainer else None,
                            "marked_as_paid": mark_as_paid,
                        },
                        performed_by=request.user,
                    )

                    # Send QR code PDF email if member has email (after transaction commit)
                    # Fix: Capture member.id and request explicitly to avoid lambda closure issues
                    if member.email:
                        from inventory.services.gym_qr_email import send_member_qr_email
                        
                        # Capture member_id explicitly (not member object reference)
                        member_id = member.id
                        transaction.on_commit(lambda mid=member_id: send_member_qr_email(
                            GymMember.objects.get(id=mid), request
                        ))

                return redirect("gym:member_detail", member_id=member.id)
            
            except IntegrityError as e:
                # Handle duplicate member name
                from inventory.models_verticals import normalize_member_name
                from inventory.utils_schema import safe_filter_by_field
                
                canonical = normalize_member_name(form.cleaned_data.get("name", ""))
                
                # Find existing member with same name (safe - handles missing name_canonical field)
                base_qs = GymMember.objects.filter(business=business)
                existing = safe_filter_by_field(base_qs, "name_canonical", name_canonical=canonical).first()
                
                if existing:
                    messages.error(
                        request,
                        f"Member already exists: <a href='{reverse('gym:member_detail', args=[existing.id])}'>{existing.name}</a> "
                        f"(joined {existing.joined_at.strftime('%Y-%m-%d')}). "
                        f"If this is a duplicate, you can merge them.",
                        extra_tags="safe"
                    )
                else:
                    messages.error(request, f"Error creating member: {str(e)}")
                
                # Re-render form with data
                return render(
                    request,
                    "inventory/gym/member_form.html",
                    {
                        "form": form,
                        "business": business,
                        "gym_settings": gym_settings,
                        "title": "Add New Member",
                    },
                )
    else:
        form = GymMemberForm(business, initial=initial_data)

    return render(
        request,
        "inventory/gym/member_form.html",
        {
            "form": form,
            "business": business,
            "gym_settings": gym_settings,
            "title": "Add New Member",
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def member_edit(request, member_id):
    """Edit an existing gym member"""
    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)

    if request.method == "POST":
        form = GymMemberForm(business, request.POST, instance=member)
        if form.is_valid():
            # Track what changed
            changes = {}
            for field in ["name", "phone", "email", "notes"]:
                old_val = getattr(member, field)
                new_val = form.cleaned_data.get(field)
                if old_val != new_val:
                    changes[field] = {"old": old_val, "new": new_val}

            with transaction.atomic():
                member = form.save()

                # Log the update
                if changes:
                    GymMemberLog.objects.create(
                        member=member, action=GymMemberAction.UPDATED, changes=changes, performed_by=request.user
                    )

            messages.success(request, f"Member '{member.name}' updated successfully.")
            return redirect("gym:member_detail", member_id=member.id)
    else:
        # IMPORTANT: On edit, show member's existing fees (NOT defaults from settings)
        initial_data = {
            "membership_fee": member.membership_fee,
            "trainer_fee": member.trainer_fee,
        }
        form = GymMemberForm(business, instance=member, initial=initial_data)

    return render(
        request,
        "inventory/gym/member_form.html",
        {
            "form": form,
            "member": member,
            "business": business,
            "title": "Edit Member",
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def member_detail(request, member_id):
    """View member details with payment history and logs"""
    try:
        from inventory.utils_gym import GYM_MEMBERSHIP_DAYS, get_membership_status
    except ImportError:
        # Fallback if utils_gym not available
        def get_membership_status(member):
            return {"status_code": "unknown", "status_label": "Unknown"}

        GYM_MEMBERSHIP_DAYS = 30

    business = get_active_business(request)

    # Safely get member with proper error handling
    try:
        member = get_object_or_404(GymMember, pk=member_id, business=business)
    except Exception as e:
        messages.error(request, f"Member not found or inaccessible: {str(e)}")
        return redirect("gym:members_list")

    # Get accurate membership status with fallback
    try:
        membership_status = get_membership_status(member)
        if not membership_status or not isinstance(membership_status, dict):
            membership_status = {"status_code": "unknown", "status_label": "Unknown"}
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.error(f"Error getting membership status for member {member_id}: {e}", exc_info=True)
        membership_status = {"status_code": "error", "status_label": "Error loading status"}

    # Get payment history safely
    try:
        payments = member.payments.select_related("paid_by").order_by("-paid_at")
    except Exception:
        payments = []

    # Get logs safely
    try:
        logs = member.logs.select_related("performed_by").order_by("-created_at")
    except Exception:
        logs = []

    # Get gym settings for contact info
    try:
        gym_settings = GymSettings.objects.get(business=business)
    except GymSettings.DoesNotExist:
        gym_settings = None
    except Exception:
        gym_settings = None

    # Check for missing trainer fee
    trainer_fee_missing = False
    try:
        if getattr(member, "trainer", None) and membership_status.get("status_code") == "active":
            # Check if there's a trainer fee for current period
            start_date = membership_status.get("start_date")
            end_date = membership_status.get("end_date")
            if start_date and end_date:
                trainer_fee_missing = not TrainerFee.objects.filter(
                    member=member, period_start=start_date, period_end=end_date
                ).exists()
    except Exception:
        # TrainerFee table may not exist yet or other error
        trainer_fee_missing = False

    # Safely get member properties with fallbacks
    try:
        member_joined_at = member.joined_at if hasattr(member, "joined_at") and member.joined_at else None
    except Exception:
        member_joined_at = None

    try:
        member_membership_end = (
            member.membership_end if hasattr(member, "membership_end") and member.membership_end else None
        )
    except Exception:
        member_membership_end = None

    try:
        member_days_left = getattr(member, "days_left", None)
        if member_days_left is None:
            member_days_left = 0
    except Exception:
        member_days_left = 0

    try:
        member_duration_days = getattr(member, "duration_days", GYM_MEMBERSHIP_DAYS)
        if member_duration_days is None:
            member_duration_days = GYM_MEMBERSHIP_DAYS
    except Exception:
        member_duration_days = GYM_MEMBERSHIP_DAYS

    try:
        member_next_payment_date = getattr(member, "next_payment_date_property", None)
    except Exception:
        member_next_payment_date = None

    try:
        member_is_active = getattr(member, "is_active_membership", False)
    except Exception:
        member_is_active = False

    try:
        member_days_attended = getattr(member, "days_attended", 0)
        if member_days_attended is None:
            member_days_attended = 0
    except Exception:
        member_days_attended = 0

    try:
        member_code = getattr(member, "member_code", None)
        # Ensure qr_uuid exists (will be auto-generated on save if missing)
        if not member.qr_uuid:
            member.save(update_fields=["qr_uuid"])  # This will trigger auto-generation in save()
            member.refresh_from_db()
    except Exception:
        member_code = None

    try:
        member_qr_code = getattr(member, "get_qr_code_data_url", None)
        if callable(member_qr_code):
            member_qr_code = member_qr_code()
        if not member_qr_code:
            member_qr_code = None
    except Exception:
        member_qr_code = None

    try:
        member_trainer = getattr(member, "trainer", None)
    except Exception:
        member_trainer = None

    return render(
        request,
        "inventory/gym/member_detail.html",
        {
            "member": member,
            "outstanding": member_outstanding(member),
            "membership_status": membership_status,
            "payments": payments,
            "logs": logs,
            "gym_settings": gym_settings,
            "business": business,
            "trainer_fee_missing": trainer_fee_missing,
            "total_days": GYM_MEMBERSHIP_DAYS,
            # Safe member properties
            "member_joined_at": member_joined_at,
            "member_membership_end": member_membership_end,
            "member_days_left": member_days_left,
            "member_duration_days": member_duration_days,
            "member_next_payment_date": member_next_payment_date,
            "member_is_active": member_is_active,
            "member_days_attended": member_days_attended,
            "member_code": member_code,
            "member_qr_code": member_qr_code,
            "member_trainer": member_trainer,
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
@require_POST
def member_archive(request, member_id):
    """Archive a gym member"""
    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)

    with transaction.atomic():
        member.archive(request.user)

        # Log the archival
        GymMemberLog.objects.create(
            member=member,
            action=GymMemberAction.ARCHIVED,
            changes={"archived_at": str(timezone.now())},
            performed_by=request.user,
        )

    messages.success(request, f"Member '{member.name}' archived.")
    return redirect("gym:members_list")


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
@require_POST
def member_restore(request, member_id):
    """Restore an archived member"""
    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)

    with transaction.atomic():
        member.is_archived = False
        member.is_active = True
        member.archived_at = None
        member.archived_by = None
        member.save(update_fields=["is_archived", "is_active", "archived_at", "archived_by"])

        # Log the restoration
        GymMemberLog.objects.create(
            member=member,
            action=GymMemberAction.RESTORED,
            changes={"restored_at": str(timezone.now())},
            performed_by=request.user,
        )

    messages.success(request, f"Member '{member.name}' restored.")
    return redirect("gym:member_detail", member_id=member.id)


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
@require_POST
def member_set_paid(request, member_id):
    """Mark a member as paid / renew membership with prorated days based on default fee"""
    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)

    # Get gym settings for fees
    try:
        gym_settings = GymSettings.objects.get(business=business)
    except GymSettings.DoesNotExist:
        gym_settings = GymSettings.objects.create(business=business)

    with transaction.atomic():
        # Update fees based on current settings (guard against None)
        member.membership_fee = gym_settings.default_membership_price or Decimal("0.00")
        if member.has_trainer:
            member.trainer_fee = gym_settings.default_trainer_fee or Decimal("0.00")
        else:
            member.trainer_fee = Decimal("0.00")

        # Calculate total amount
        total_amount = member.membership_fee + member.trainer_fee

        # Set as paid (activates with prorated days based on amount)
        member.set_paid(
            payment_date=None,  # Today
            membership_fee=member.membership_fee,
            trainer_fee=member.trainer_fee,
            paid_by=request.user,
            amount=total_amount,
        )

        # Calculate days granted for message (based on membership fee only, not trainer fee)
        from inventory.utils_gym import calculate_prorated_days

        days_granted = calculate_prorated_days(member.membership_fee, monthly_fee=member.membership_fee)

        # Log the renewal
        GymMemberLog.objects.create(
            member=member,
            action=GymMemberAction.UPDATED,
            changes={
                "action": "renewed",
                "membership_start": str(member.membership_start),
                "membership_end": str(member.membership_end),
                "amount": str(total_amount),
                "days_granted": days_granted,
            },
            performed_by=request.user,
        )

    messages.success(
        request,
        f"Member '{member.name}' renewed. {days_granted} days granted. Membership valid until {member.membership_end.strftime('%Y-%m-%d')}.",
    )
    return redirect("gym:member_detail", member_id=member.id)


# ==============================================================================
# GYM CHECK-INS
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def checkin_page(request):
    """Dedicated check-in page showing all members with attendance tracking"""
    from inventory.utils_gym import GYM_MEMBERSHIP_DAYS, get_membership_status

    business = get_active_business(request)
    today = timezone.localdate()
    today_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)

    # Get all active members
    members = (
        GymMember.objects.filter(business=business, is_active=True, is_archived=False)
        .select_related("trainer")
        .order_by("name")
    )

    # Build member data with attendance
    member_data = []
    for member in members:
        # Use centralized properties for membership status
        is_active = member.is_active_membership
        days_left = member.days_left
        total_days = member.duration_days
        status_label = member.status_label
        next_payment = member.next_payment_date_property

        # Check if member checked in today
        checked_in_today = GymCheckIn.objects.filter(
            business=business, member=member, timestamp__gte=today_start
        ).exists()

        # Calculate days attended in current period
        days_attended = member.days_attended()

        # Determine "Today" column value
        if checked_in_today:
            today_status = "present"
            today_label = "Present"
        elif is_active:
            today_status = "absent"
            today_label = "Absent"
        else:
            today_status = "inactive"
            today_label = "Inactive"

        # Get gamification data
        badge_display = member.get_badge_display()

        member_data.append(
            {
                "member": member,
                "status_label": status_label,
                "is_active": is_active,
                "days_left": days_left,
                "total_days": total_days,
                "days_attended": days_attended,
                "next_payment": next_payment,
                "checked_in_today": checked_in_today,
                "today_status": today_status,
                "today_label": today_label,
                # Gamification
                "streak_days": member.streak_days,
                "monthly_checkins": member.monthly_checkins,
                "badge_display": badge_display,
            }
        )

    return render(
        request,
        "inventory/gym/checkin_page.html",
        {
            "active_tab": "checkins",  # For navigation highlighting
            "member_data": member_data,
            "business": business,
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@require_POST
def member_checkin(request, member_id):
    """Check in a gym member with gamification - renders dedicated success page"""
    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)

    # Check if already checked in today
    today_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    existing_checkin = GymCheckIn.objects.filter(business=business, member=member, timestamp__gte=today_start).first()

    if existing_checkin:
        # Already checked in - show success page with existing data
        already_checked_in = True
        checkin_time = existing_checkin.timestamp
        old_streak = member.streak_days
        old_badge = member.badge_level
        show_celebration = False
        badges_earned = []
    else:
        # Store old stats for comparison
        old_streak = member.streak_days
        old_badge = member.badge_level

        # Create check-in
        checkin = GymCheckIn.objects.create(
            business=business, member=member, checked_in_by=request.user, notes=request.POST.get("notes", "")
        )
        checkin_time = checkin.timestamp

        # Update gamification stats
        member.update_checkin_stats(checkin_date=timezone.localdate())

        # Refresh from DB
        member.refresh_from_db()

        already_checked_in = False

        # Check for celebration-worthy events
        badges_earned = []
        show_celebration = False
        
        badge_info = member.get_badge_display()
        
        if old_badge != member.badge_level and member.badge_level != "none":
            badges_earned.append(
                {
                    "icon": badge_info["icon"],
                    "name": badge_info["label"],
                    "description": f"Earned for {member.total_checkins}+ check-ins!",
                }
            )
            show_celebration = True

        # Streak milestones (3, 7, 14, 30)
        if member.streak_days in [3, 7, 14, 30] and member.streak_days > old_streak:
            show_celebration = True

        # First check-in milestone
        if member.total_checkins == 1:
            show_celebration = True

    # Get membership status
    membership_status = "Active" if member.is_active_membership else "Expired"
    
    # Get badge display
    badge_info = member.get_badge_display()

    # Render dedicated success page
    context = {
        "active_tab": "checkins",
        "business": business,
        "member": member,
        "member_name": member.name,
        "checked_in_at": checkin_time,
        "streak_days": member.streak_days,
        "monthly_checkins": member.monthly_checkins,
        "total_checkins": member.total_checkins,
        "membership_status": membership_status,
        "badge_display": badge_info,
        "show_celebration": show_celebration,
        "badges_earned": badges_earned,
        "already_checked_in": already_checked_in,
    }

    return render(request, "inventory/gym/checkin_success.html", context)


# ==============================================================================
# GYM PAYMENTS (30-day memberships)
# ==============================================================================


class GymPaymentForm(forms.Form):
    """Form for recording a gym membership payment with optional trainer fee"""

    member = forms.ModelChoiceField(
        queryset=GymMember.objects.none(),
        widget=forms.Select(attrs={"class": "form-control", "data-cy": "gym-payment-member"}),
    )
    membership_amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,  # a chosen plan supplies the price
        label="Membership Amount (MWK)",
        help_text="Base membership fee (days calculated from this only)",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "step": "0.01",
                "placeholder": "Enter amount (e.g., 55000.00)",
                "data-cy": "gym-payment-membership-amount",
            }
        ),
    )
    plan = forms.ModelChoiceField(
        queryset=GymPlan.objects.none(), required=False, label="Membership plan",
        empty_label="No plan (days in proportion to the amount)",
        widget=forms.Select(attrs={"class": "form-control", "data-cy": "gym-payment-plan"}),
    )
    periods = forms.IntegerField(min_value=1, initial=1, required=False, label="Periods",
                                 widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}))
    trainer = forms.ModelChoiceField(
        queryset=GymTrainer.objects.none(),
        required=False,
        label="Trainer (Optional)",
        widget=forms.Select(attrs={"class": "form-control", "data-cy": "gym-payment-trainer"}),
    )
    trainer_fee = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        label="Trainer Fee (MWK)",
        help_text="Additional trainer fee (does not add membership days)",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "step": "0.01",
                "placeholder": "Enter trainer fee (optional)",
                "data-cy": "gym-payment-trainer-fee",
            }
        ),
    )
    payment_method = forms.ChoiceField(
        required=True,
        label="Payment Method",
        widget=forms.Select(attrs={"class": "form-control", "data-cy": "gym-payment-method"}),
    )
    start_date = forms.DateField(
        initial=date.today, widget=forms.DateInput(attrs={"class": "form-control", "type": "date"})
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Optional notes"}),
    )

    def __init__(self, business=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if business:
            self.fields["member"].queryset = GymMember.objects.filter(
                business=business, is_active=True, is_archived=False
            ).order_by("name")
            self.fields["trainer"].queryset = GymTrainer.objects.filter(business=business, is_active=True).order_by(
                "name"
            )
            self.fields["plan"].queryset = GymPlan.objects.filter(business=business, is_active=True)

        # Set payment method choices from PaymentMethod
        from inventory.models_verticals import PaymentMethod

        self.fields["payment_method"].choices = PaymentMethod.choices
        self.fields["payment_method"].initial = PaymentMethod.CASH

    def clean(self):
        cleaned_data = super().clean()
        trainer = cleaned_data.get("trainer")
        trainer_fee = cleaned_data.get("trainer_fee") or Decimal("0.00")

        if not cleaned_data.get("plan") and not cleaned_data.get("membership_amount"):
            self.add_error("membership_amount", "Enter the membership amount or choose a plan.")

        # If trainer is selected, trainer_fee should be > 0
        if trainer and trainer_fee <= 0:
            self.add_error("trainer_fee", "Trainer fee is required when a trainer is selected.")

        # If trainer_fee > 0, trainer must be selected
        if trainer_fee > 0 and not trainer:
            self.add_error("trainer", "Please select a trainer when specifying a trainer fee.")

        return cleaned_data


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def add_payment(request):
    """Record a new gym membership payment with optional trainer fee"""
    business = get_active_business(request)

    # Get default price from settings (guard against None)
    try:
        gym_settings = GymSettings.objects.get(business=business)
        default_membership_price = gym_settings.default_membership_price or Decimal("55000.00")
    except GymSettings.DoesNotExist:
        default_membership_price = Decimal("55000.00")

    # Pre-select member if passed in query params
    preselected_member_id = request.GET.get("member")
    initial_data = {"membership_amount": default_membership_price}
    if preselected_member_id:
        initial_data["member"] = preselected_member_id

    if request.method == "POST":
        form = GymPaymentForm(business, request.POST)
        if form.is_valid():
            data = form.cleaned_data

            from django.core.exceptions import ValidationError as _VE
            from inventory.services.gym_payments import record_membership

            payments = None
            if request.POST.get("split") == "1":
                payments = {m: request.POST.get(k, "") for k, m in {
                    "pay_cash": "cash", "pay_bank": "bank", "pay_airtel": "airtel_money", "pay_mpamba": "mpamba",
                    "pay_credit": "credit"}.items()}
            member = data["member"]
            trainer = data.get("trainer")
            trainer_fee = data.get("trainer_fee") or Decimal("0.00")
            plan = data.get("plan")
            try:
                result = record_membership(
                    business=business, user=request.user, member_id=member.pk, plan_id=plan.pk if plan else None,
                    periods=data.get("periods") or 1,
                    membership_amount=None if (plan and not request.POST.get("override_amount"))
                    else data.get("membership_amount"),
                    trainer=trainer, trainer_fee=trainer_fee, payments=payments,
                    payment_method=data["payment_method"], start_date=data["start_date"],
                    receipt_ref=request.POST.get("receipt_ref", ""), notes=data.get("notes", ""),
                )
            except _VE as exc:
                messages.error(request, "; ".join(exc.messages))
                return redirect(request.get_full_path())
            payment = result["payment"]
            if not result["duplicate"]:
                try:
                    from inventory.tasks_gym_emails import notify_gym_payment_to_managers

                    notify_gym_payment_to_managers.delay(payment.id)
                except Exception:
                    import logging

                    logging.getLogger(__name__).exception("Failed to queue gym payment notification")
            success_msg = (f"Payment recorded. {result.get('days', '')} days granted. Membership valid until "
                           f"{payment.end_date:%Y-%m-%d}.")
            if result.get("credit"):
                success_msg += f" MWK {result['credit']:,.0f} owed by {member.name}."
            if trainer and trainer_fee > 0:
                success_msg += f" Trainer {trainer.name}: MWK {trainer_fee:,.0f}."
            messages.success(request, success_msg)
            return redirect("gym:member_detail", member_id=member.id)
    else:
        form = GymPaymentForm(business, initial=initial_data)

    recent_payments = (
        GymPayment.objects.filter(member__business=business)
        .select_related("member", "paid_by", "trainer")
        .order_by("-paid_at")[:10]
    )

    return render(
        request,
        "inventory/gym/payment_form.html",
        {
            "active_tab": "payment",  # For navigation highlighting
            "form": form,
            "recent_payments": recent_payments,
            "business": business,
        },
    )


# ==============================================================================
# GYM DASHBOARD
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def gym_dashboard(request):
    """Gym business dashboard with member stats, payment buckets, check-in metrics, and payment mix"""
    business = get_active_business(request)

    # Date range filtering
    from datetime import datetime

    range_param = request.GET.get("range", "today")
    today = timezone.localdate()

    if range_param == "today":
        start_date = end_date = today
        period_label = "Today"
    elif range_param == "7d":
        start_date = today - timedelta(days=6)
        end_date = today
        period_label = "Last 7 Days"
    elif range_param == "month":
        start_date = today.replace(day=1)
        end_date = today
        period_label = "This Month"
    elif range_param == "custom":
        start_str = request.GET.get("start", "")
        end_str = request.GET.get("end", "")
        try:
            start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
            end_date = datetime.strptime(end_str, "%Y-%m-%d").date()
            period_label = f"{start_date} to {end_date}"
        except (ValueError, TypeError):
            start_date = end_date = today
            period_label = "Today"
            range_param = "today"
    else:
        start_date = end_date = today
        period_label = "Today"
        range_param = "today"

    # Get all non-archived members
    all_members = GymMember.objects.filter(business=business, is_archived=False)

    # Categorize members by accurate membership status
    from inventory.utils_gym import get_membership_status

    pending_members = []
    behind_schedule_members = []
    active_members = []

    for member in all_members:
        status = get_membership_status(member, today)
        if status["status_code"] == "none":
            # No membership = pending payment
            pending_members.append(member)
        elif status["status_code"] == "expired":
            # Expired membership = in arrears / behind schedule
            behind_schedule_members.append(member)
        elif status["status_code"] == "active":
            # Active membership
            active_members.append(member)

    pending_count = len(pending_members)
    behind_schedule_count = len(behind_schedule_members)
    active_count = len(active_members)
    total_members = all_members.count()

    # Membership expiry metrics
    expiring_soon = all_members.filter(
        status=GymMemberStatus.ACTIVE, membership_end__gte=today, membership_end__lte=today + timedelta(days=7)
    ).count()

    expired = all_members.filter(status__in=[GymMemberStatus.BEHIND_SCHEDULE, GymMemberStatus.EXPIRED]).count()

    # Check-in metrics (today for active session, range for payment-filtered check-ins)
    today_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    today_checkins = GymCheckIn.objects.filter(business=business, timestamp__gte=today_start).select_related("member")

    total_checkins = today_checkins.count()

    # Active session members (checked in today and not explicitly checked out)
    active_session_members = today_checkins.values("member").distinct().count()

    # Calculate paid vs unpaid check-ins using accurate status
    paid_checkins = 0
    unpaid_checkins = 0
    for checkin in today_checkins:
        member_status = get_membership_status(checkin.member, today)
        if member_status["status_code"] == "active":
            paid_checkins += 1
        else:
            unpaid_checkins += 1

    # Conversion percentage
    if total_checkins > 0:
        conversion_percentage = (paid_checkins / total_checkins) * 100
    else:
        conversion_percentage = 0

    # Payment mix (filtered by date range)
    from django.db.models import Count, Sum

    from inventory.models_verticals import PaymentMethod
    from inventory.services.gym_metrics import get_gym_dashboard_metrics

    start_dt = timezone.make_aware(datetime.combine(start_date, datetime.min.time()))
    end_dt = timezone.make_aware(datetime.combine(end_date, datetime.max.time()))

    # CRITICAL FIX: Use unified metrics service for this month to ensure consistency
    # This ensures is_active=True filter is applied and all calculations use same queryset
    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_metrics = get_gym_dashboard_metrics(business, month_start, today)

    # For the date range (which might be different from "this month"), calculate separately
    # but still filter by is_active=True
    payments_in_range = GymPayment.objects.filter(
        member__business=business,
        is_active=True,  # CRITICAL: Only count active payments
        paid_at__gte=start_dt,
        paid_at__lte=end_dt,
    )

    payment_mix = (
        payments_in_range.values("payment_method").annotate(count=Count("id"), total=Sum("amount")).order_by("-total")
    )

    payment_mix_list = []
    for item in payment_mix:
        payment_mix_list.append(
            {
                "method": item["payment_method"],
                "method_display": dict(GymPayment._meta.get_field("payment_method").choices).get(
                    item["payment_method"], item["payment_method"]
                ),
                "count": item["count"],
                "total": item["total"] or Decimal("0.00"),
            }
        )

    total_revenue = sum(item["total"] for item in payment_mix_list)

    # Payment by method breakdown for: today, yesterday, this month
    yesterday = today - timedelta(days=1)
    month_start = today.replace(day=1)

    today_start = timezone.make_aware(datetime.combine(today, datetime.min.time()))
    today_end = timezone.make_aware(datetime.combine(today, datetime.max.time()))
    yesterday_start = timezone.make_aware(datetime.combine(yesterday, datetime.min.time()))
    yesterday_end = timezone.make_aware(datetime.combine(yesterday, datetime.max.time()))
    month_start_dt = timezone.make_aware(datetime.combine(month_start, datetime.min.time()))
    month_end_dt = timezone.make_aware(datetime.combine(today, datetime.max.time()))

    # Helper function to get payment method totals
    def get_payment_method_totals(start, end):
        payments = GymPayment.objects.filter(
            member__business=business,
            is_active=True,  # CRITICAL: Only count active payments
            paid_at__gte=start,
            paid_at__lte=end,
        )

        totals = {}
        for method_code, method_label in PaymentMethod.choices:
            method_total = payments.filter(payment_method=method_code).aggregate(total=Sum("amount"))[
                "total"
            ] or Decimal("0.00")
            totals[method_code] = {"label": method_label, "total": method_total}
        return totals

    payments_by_method_today = get_payment_method_totals(today_start, today_end)
    payments_by_method_yesterday = get_payment_method_totals(yesterday_start, yesterday_end)
    payments_by_method_month = get_payment_method_totals(month_start_dt, month_end_dt)

    # Recent payments
    recent_payments = (
        GymPayment.objects.filter(member__business=business)
        .select_related("member", "paid_by")
        .order_by("-paid_at")[:10]
    )

    # Recent check-ins
    recent_checkins = (
        GymCheckIn.objects.filter(business=business)
        .select_related("member", "checked_in_by")
        .order_by("-timestamp")[:10]
    )

    # Get gym settings
    try:
        gym_settings = GymSettings.objects.get(business=business)
    except GymSettings.DoesNotExist:
        gym_settings = None

    # Trainer earnings/ranking (filtered by date range)
    trainers = GymTrainer.objects.filter(business=business, is_active=True).order_by("name")
    trainer_stats = []
    for trainer in trainers:
        # Active members with this trainer
        active_trainer_members = trainer.members.filter(
            is_active=True, is_archived=False, status=GymMemberStatus.ACTIVE
        ).count()

        # Total trainer fees earned in date range
        trainer_fees = GymPayment.objects.filter(
            trainer=trainer, is_active=True, paid_at__gte=start_dt, paid_at__lte=end_dt
        ).aggregate(total=Sum("trainer_fee"))["total"] or Decimal("0.00")

        # Number of payments with this trainer in date range
        payment_count = GymPayment.objects.filter(
            trainer=trainer, is_active=True, paid_at__gte=start_dt, paid_at__lte=end_dt
        ).count()

        # Revenue from payments in date range where member has this trainer
        revenue = GymPayment.objects.filter(
            member__trainer=trainer,
            member__business=business,
            is_active=True,
            paid_at__gte=start_dt,
            paid_at__lte=end_dt,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        trainer_stats.append(
            {
                "trainer": trainer,
                "active_members": active_trainer_members,
                "trainer_fees": trainer_fees,
                "payment_count": payment_count,
                "revenue": revenue,
            }
        )

    # Sort by trainer fees (descending) for rankings
    trainer_ranking = sorted(trainer_stats, key=lambda x: x["trainer_fees"], reverse=True)

    # ============================================================================
    # FINANCIAL METRICS: Costs, Revenue, Profit (for today, yesterday, this month)
    # ============================================================================
    from inventory.utils_gym import get_business_costs_for_period

    # Calculate costs for different periods
    costs_today = get_business_costs_for_period(business, today, today)
    costs_yesterday = get_business_costs_for_period(business, yesterday, yesterday)
    costs_this_month = get_business_costs_for_period(business, month_start, today)

    # Calculate revenue for different periods (from GymPayment)
    # CRITICAL FIX: Calculate directly from membership_amount + trainer_fee
    # This ensures revenue is ALWAYS correct even if amount field has legacy 0/NULL values
    from django.db.models import ExpressionWrapper, F
    
    revenue_today = GymPayment.objects.filter(
        member__business=business, is_active=True, paid_at__gte=today_start, paid_at__lte=today_end
    ).aggregate(
        total=Coalesce(
            Sum(
                ExpressionWrapper(
                    Coalesce(F("membership_amount"), Value(Decimal("0.00"))) +
                    Coalesce(F("trainer_fee"), Value(Decimal("0.00"))),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                )
            ),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        )
    )["total"] or Decimal("0.00")

    revenue_yesterday = GymPayment.objects.filter(
        member__business=business, is_active=True, paid_at__gte=yesterday_start, paid_at__lte=yesterday_end
    ).aggregate(
        total=Coalesce(
            Sum(
                ExpressionWrapper(
                    Coalesce(F("membership_amount"), Value(Decimal("0.00"))) +
                    Coalesce(F("trainer_fee"), Value(Decimal("0.00"))),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                )
            ),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        )
    )["total"] or Decimal("0.00")

    # Use unified metrics service for this month to ensure consistency
    # This ensures revenue and payment_count match exactly
    revenue_this_month = month_metrics["revenue"]
    payment_count_month = month_metrics["payments_count"]

    # Calculate profit = revenue - costs
    profit_today = revenue_today - costs_today
    profit_yesterday = revenue_yesterday - costs_yesterday
    profit_this_month = revenue_this_month - costs_this_month

    # Calculate MRR (Monthly Recurring Revenue)
    # MRR = sum of active members' monthly fees (those with valid memberships)
    mrr = Decimal("0.00")
    try:
        from inventory.utils_gym import GYM_MONTHLY_FEE

        # Count active members (membership valid)
        active_members_count = all_members.filter(membership_end__gte=today).count()
        # Estimate MRR based on default monthly fee
        # (In a more sophisticated system, you'd track each member's fee)
        if gym_settings and gym_settings.default_membership_price:
            mrr = gym_settings.default_membership_price * active_members_count
        else:
            mrr = GYM_MONTHLY_FEE * active_members_count
    except Exception:
        mrr = Decimal("0.00")

    # New members this month
    new_members_this_month = GymMember.objects.filter(
        business=business, is_archived=False, joined_at__gte=month_start_dt, joined_at__lte=month_end_dt
    ).count()

    # Members per trainer (top 5)
    trainer_stats = []
    trainers = GymTrainer.objects.filter(business=business, is_active=True)
    for trainer in trainers:
        active_members_count = GymMember.objects.filter(
            business=business, trainer=trainer, is_archived=False, is_active=True
        ).count()

        # Get fees earned this month
        fees_this_month = GymPayment.objects.filter(
            member__business=business,
            member__trainer=trainer,
            trainer_fee__gt=0,
            paid_at__gte=month_start_dt,
            paid_at__lte=month_end_dt,
            is_active=True,
        ).aggregate(total=Sum("trainer_fee"))["total"] or Decimal("0.00")

        # Count payments this month
        payments_this_month = GymPayment.objects.filter(
            member__business=business,
            member__trainer=trainer,
            paid_at__gte=month_start_dt,
            paid_at__lte=month_end_dt,
            is_active=True,
        ).count()

        trainer_stats.append(
            {
                "trainer": trainer,
                "active_members": active_members_count,
                "fees_earned": fees_this_month,
                "payments_count": payments_this_month,
            }
        )

    # Sort by active members (descending) and take top 5
    trainer_stats.sort(key=lambda x: x["active_members"], reverse=True)
    top_trainers = trainer_stats[:5]

    return render(
        request,
        "inventory/gym/dashboard.html",
        {
            "business": business,
            # Date filtering
            "range_param": range_param,
            "period_label": period_label,
            "start_date": start_date,
            "end_date": end_date,
            # Payment status buckets
            "total_members": total_members,
            "pending_count": pending_count,
            "behind_schedule_count": behind_schedule_count,
            "active_count": active_count,
            "pending_members": pending_members[:10],  # Show first 10
            "behind_schedule_members": behind_schedule_members[:10],
            "active_members": active_members[:10],
            # Membership expiry metrics
            "expiring_soon": expiring_soon,
            "expired": expired,
            # Check-in metrics
            "total_checkins": total_checkins,
            "paid_checkins": paid_checkins,
            "unpaid_checkins": unpaid_checkins,
            "conversion_percentage": round(conversion_percentage, 1),
            "active_session_members": active_session_members,
            "recent_checkins": recent_checkins,
            # Payment mix - use unified metrics for "this month" to ensure consistency
            "payment_mix": month_metrics["payment_mix"],  # Use unified metrics for this month
            "total_revenue": revenue_this_month,  # Use unified revenue for this month
            # Payment by method (today, yesterday, this month)
            "payments_by_method_today": payments_by_method_today,
            "payments_by_method_yesterday": payments_by_method_yesterday,
            "payments_by_method_month": payments_by_method_month,
            # Trainer stats
            "trainer_stats": trainer_stats,
            "trainer_ranking": trainer_ranking,  # Sorted by fees earned
            "top_trainers": top_trainers,  # Top 5 trainers by active members
            # New members this month
            "new_members_this_month": new_members_this_month,
            # Financial metrics (costs, revenue, profit)
            "costs_today": costs_today,
            "costs_yesterday": costs_yesterday,
            "costs_this_month": costs_this_month,
            "revenue_today": revenue_today,
            "revenue_yesterday": revenue_yesterday,
            "revenue_this_month": revenue_this_month,
            "profit_today": profit_today,
            "profit_yesterday": profit_yesterday,
            "profit_this_month": profit_this_month,
            "payment_count_month": payment_count_month,
            "mrr": mrr,
            # For templates/verticals/gym/dashboard.html (simplified template)
            "costs": costs_this_month,  # Default to this month
            "revenue": revenue_this_month,
            "profit": profit_this_month,
            "payment_count": payment_count_month,
            # Legacy fields (for backward compatibility)
            "members_active_count": active_count,
            "members_in_arrears_count": behind_schedule_count,
            "members_in_arrears": behind_schedule_members[:10],
            "recent_payments": recent_payments,
            "gym_settings": gym_settings,
        },
    )


# ==============================================================================
# GYM SETTINGS
# ==============================================================================


class GymSettingsForm(forms.ModelForm):
    """Form for gym business settings"""

    class Meta:
        model = GymSettings
        fields = [
            "support_phone",
            "support_email",
            "default_membership_price",
            "default_trainer_fee",
            "arrears_message",
        ]
        widgets = {
            "support_phone": forms.TextInput(attrs={"class": "form-control"}),
            "support_email": forms.EmailInput(attrs={"class": "form-control"}),
            "default_membership_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "default_trainer_fee": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "arrears_message": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
        labels = {
            "default_membership_price": "Default Membership Fee (30 days)",
            "default_trainer_fee": "Default Trainer Fee (30 days)",
        }


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
def gym_settings_view(request):
    """Manage gym settings"""
    business = get_active_business(request)

    # Get or create settings
    gym_settings, created = GymSettings.objects.get_or_create(business=business)

    # (No default trainers: this used to create "Lester", "Steve", "Philip" and
    # "Ben" in every gym's business. Trainers are added by the gym itself.)

    if request.method == "POST":
        form = GymSettingsForm(request.POST, instance=gym_settings)
        if form.is_valid():
            form.save()
            messages.success(request, "Gym settings updated.")
            return redirect("gym:settings")
    else:
        form = GymSettingsForm(instance=gym_settings)

    return render(
        request,
        "inventory/gym/settings.html",
        {
            "form": form,
            "gym_settings": gym_settings,
            "business": business,
        },
    )


# ==============================================================================
# GYM TRAINERS
# ==============================================================================


class GymTrainerForm(forms.ModelForm):
    """Form for adding/editing gym trainers"""

    class Meta:
        model = GymTrainer
        fields = ["name", "phone", "email", "notes"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Trainer name"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "Phone number"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "Email (optional)"}),
            "notes": forms.Textarea(
                attrs={"class": "form-control", "rows": 3, "placeholder": "Additional notes (optional)"}
            ),
        }


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
def trainers_list(request):
    """List all gym trainers"""
    business = get_active_business(request)

    trainers = GymTrainer.objects.filter(business=business, is_active=True).order_by("name")

    # For each trainer, compute stats
    trainer_stats = []
    for trainer in trainers:
        # Active members assigned to this trainer
        active_members = trainer.members.filter(
            is_active=True, is_archived=False, status=GymMemberStatus.ACTIVE
        ).count()

        # Total members (including pending/behind)
        total_members = trainer.members.filter(is_active=True, is_archived=False).count()

        trainer_stats.append(
            {
                "trainer": trainer,
                "active_members": active_members,
                "total_members": total_members,
            }
        )

    return render(
        request,
        "inventory/gym/trainers_list.html",
        {
            "trainer_stats": trainer_stats,
            "business": business,
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
def trainer_add(request):
    """Add a new gym trainer"""
    business = get_active_business(request)

    if request.method == "POST":
        form = GymTrainerForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                trainer = form.save(commit=False)
                trainer.business = business
                trainer.save()

            messages.success(request, f"Trainer '{trainer.name}' added successfully.")
            return redirect("gym:trainers_list")
    else:
        form = GymTrainerForm()

    return render(
        request,
        "inventory/gym/trainer_form.html",
        {
            "form": form,
            "business": business,
            "title": "Add Trainer",
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
def trainer_edit(request, trainer_id):
    """Edit an existing gym trainer"""
    business = get_active_business(request)
    trainer = get_object_or_404(GymTrainer, pk=trainer_id, business=business)

    if request.method == "POST":
        form = GymTrainerForm(request.POST, instance=trainer)
        if form.is_valid():
            trainer = form.save()
            messages.success(request, f"Trainer '{trainer.name}' updated successfully.")
            return redirect("gym:trainers_list")
    else:
        form = GymTrainerForm(instance=trainer)

    return render(
        request,
        "inventory/gym/trainer_form.html",
        {
            "form": form,
            "trainer": trainer,
            "business": business,
            "title": "Edit Trainer",
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
@require_POST
def trainer_deactivate(request, trainer_id):
    """Deactivate a gym trainer"""
    business = get_active_business(request)
    trainer = get_object_or_404(GymTrainer, pk=trainer_id, business=business)

    trainer.is_active = False
    trainer.save(update_fields=["is_active"])

    messages.success(request, f"Trainer '{trainer.name}' deactivated.")
    return redirect("gym:trainers_list")


# ==============================================================================
# GYM MEMBER SCANNING (BARCODE/QR)
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def gym_scan_page(request):
    """
    Gym member barcode/QR scanner page.
    Uses rear camera to scan member codes.
    """
    business = get_active_business(request)

    return render(
        request,
        "inventory/gym/scan_member.html",
        {
            "active_tab": "scan",
            "business": business,
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def gym_leaderboard(request):
    """
    Display gym leaderboard showing top attendees by check-ins.
    Supports period filtering: week, month, all-time.
    """
    business = get_active_business(request)
    today = timezone.localdate()

    # Period filtering
    period = request.GET.get("period", "month")

    if period == "week":
        start_date = today - timedelta(days=7)
        period_label = "This Week"
    elif period == "month":
        start_date = today - timedelta(days=30)
        period_label = "This Month"
    else:  # all
        start_date = None
        period_label = "All Time"

    # Get all active members
    members = GymMember.objects.filter(business=business, is_active=True, is_archived=False)

    # Build leaderboard data
    leaderboard_data = []
    for member in members:
        # Count check-ins in period
        checkins_query = GymCheckIn.objects.filter(business=business, member=member)
        if start_date:
            start_dt = timezone.make_aware(datetime.combine(start_date, datetime.min.time()))
            checkins_query = checkins_query.filter(timestamp__gte=start_dt)

        checkin_count = checkins_query.count()

        if checkin_count > 0:  # Only include members with check-ins
            leaderboard_data.append(
                {
                    "member": member,
                    "checkins": checkin_count,
                }
            )

    # Sort by check-ins (descending)
    leaderboard_data.sort(key=lambda x: x["checkins"], reverse=True)

    # Add rank
    for idx, entry in enumerate(leaderboard_data, start=1):
        entry["rank"] = idx

    # Limit to top 50
    leaderboard_data = leaderboard_data[:50]

    return render(
        request,
        "inventory/gym/leaderboard.html",
        {
            "business": business,
            "leaderboard": leaderboard_data,
            "period": period,
            "period_label": period_label,
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def gym_scan_lookup(request):
    """
    API endpoint to lookup member by scanned code.
    Returns member details, status, days remaining, etc.
    """
    from django.http import JsonResponse

    business = get_active_business(request)

    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)

    # Get scanned code from request
    import json

    try:
        body = json.loads(request.body)
        member_code = body.get("code", "").strip()
    except (json.JSONDecodeError, ValueError):
        member_code = request.POST.get("code", "").strip()

    if not member_code:
        return JsonResponse({"ok": False, "error": "No code provided"}, status=400)

    # Lookup member by code (tenant-safe)
    # Try qr_token first (preferred), then fall back to member_code for legacy support
    try:
        member = GymMember.objects.get(business=business, qr_token=member_code, is_archived=False)
    except GymMember.DoesNotExist:
        try:
            member = GymMember.objects.get(business=business, member_code=member_code, is_archived=False)
        except GymMember.DoesNotExist:
            return JsonResponse(
                {"ok": False, "error": f"Member not found: {member_code}", "code": member_code}, status=404
            )

    # Calculate status and days remaining
    today = timezone.localdate()
    days_left = member.days_left
    is_overdue = False
    is_active = False

    if member.membership_end:
        if member.membership_end >= today:
            is_active = True
        else:
            is_overdue = True
    else:
        is_overdue = True  # No membership at all

    # Determine status color
    if is_active:
        status_color = "success"  # Green
        status_label = "Active"
    elif is_overdue:
        status_color = "danger"  # Red
        status_label = "Expired"
    else:
        status_color = "warning"  # Yellow
        status_label = "Pending Payment"

    # Build response
    return JsonResponse(
        {
            "ok": True,
            "member": {
                "id": member.id,
                "name": member.name,
                "phone": member.phone,
                "email": member.email,
                "member_code": member.member_code,
                "trainer": member.trainer.name if member.trainer else None,
                "days_left": days_left,
                "membership_start": member.membership_start.isoformat() if member.membership_start else None,
                "membership_end": member.membership_end.isoformat() if member.membership_end else None,
                "last_payment_date": member.last_payment_date.isoformat() if member.last_payment_date else None,
                "status": member.status,
                "status_label": status_label,
                "status_color": status_color,
                "is_active": is_active,
                "is_overdue": is_overdue,
                "membership_fee": float(member.membership_fee) if member.membership_fee else 0,
                "trainer_fee": float(member.trainer_fee) if member.trainer_fee else 0,
            },
        }
    )


# ==============================================================================
# GYM MEMBER DELETE / MERGE
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@require_POST
def member_delete(request, member_id):
    """
    Soft delete a gym member with safety checks.
    
    Rules:
    - Only allowed if member has no payments/check-ins (i.e., no history)
    - Otherwise, must merge into another member instead
    - Any logged-in gym user can delete members in their tenant
    """
    from django.http import JsonResponse
    
    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)
    
    # Safety check: does member have history?
    payment_count = GymPayment.objects.filter(member=member).count()
    checkin_count = GymCheckIn.objects.filter(member=member).count()
    
    if payment_count > 0 or checkin_count > 0:
        messages.error(
            request,
            f"Cannot delete member '{member.name}' because they have {payment_count} payment(s) and {checkin_count} check-in(s). "
            f"Please merge this member into another member instead to preserve history."
        )
        return redirect("gym:member_detail", member_id=member.id)
    
    # Get delete reason and notes from form
    reason = request.POST.get("delete_reason", "").strip()
    notes = request.POST.get("delete_notes", "").strip()
    
    if not reason:
        messages.error(request, "Delete reason is required")
        return redirect("gym:member_detail", member_id=member.id)
    
    # Perform soft delete
    member.is_deleted = True
    member.deleted_at = timezone.now()
    member.deleted_by = request.user
    member.delete_reason = reason
    member.delete_notes = notes
    member.save(
        update_fields=["is_deleted", "deleted_at", "deleted_by", "delete_reason", "delete_notes"]
    )
    
    # Log deletion
    GymMemberLog.objects.create(
        member=member,
        action=GymMemberAction.DELETED,
        changes={
            "reason": reason,
            "notes": notes,
        },
        performed_by=request.user,
    )
    
    messages.success(request, f"Member '{member.name}' has been deleted.")
    return redirect("gym:members_list")


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@require_POST
def member_purge(request, member_id):
    """
    Permanently delete a gym member and ALL related records.
    
    This is a destructive operation that:
    - Deletes all payments (including wallet entries)
    - Deletes all check-ins
    - Deletes all logs
    - Deletes the member record itself
    
    Requires:
    - User authentication (any logged-in gym user)
    - Tenant scoping (member must belong to current business)
    - Reason for deletion
    - Confirmation (handled by frontend modal)
    """
    from django.http import JsonResponse
    from inventory.services_gym_purge import purge_member, can_purge_member
    
    business = get_active_business(request)
    
    # Get member with tenant scoping
    try:
        member = get_object_or_404(GymMember.all_objects, pk=member_id, business=business)
    except Exception:
        return JsonResponse(
            {"ok": False, "error": "Member not found or access denied"},
            status=404
        )
    
    # Get reason and notes from POST data
    reason = request.POST.get("reason", "").strip()
    notes = request.POST.get("notes", "").strip()
    confirmation = request.POST.get("confirmation", "").strip()
    
    # Validate reason
    if not reason:
        return JsonResponse(
            {"ok": False, "error": "Deletion reason is required"},
            status=400
        )
    
    # Validate confirmation (user must type DELETE or member name)
    expected_confirmations = ["DELETE", member.name]
    if confirmation not in expected_confirmations:
        return JsonResponse(
            {
                "ok": False,
                "error": f"Please type 'DELETE' or the member's name ('{member.name}') to confirm"
            },
            status=400
        )
    
    # Check if user can purge this member
    can_purge, error_msg = can_purge_member(member, request.user)
    if not can_purge:
        return JsonResponse(
            {"ok": False, "error": error_msg or "Cannot purge this member"},
            status=403
        )
    
    # Perform the purge
    try:
        result = purge_member(
            member=member,
            user=request.user,
            reason=reason,
            notes=notes,
        )
        
        # Return success with details
        return JsonResponse({
            "ok": True,
            "message": result["message"],
            "deleted_counts": result["deleted_counts"],
        })
        
    except ValueError as e:
        return JsonResponse(
            {"ok": False, "error": str(e)},
            status=400
        )
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Error purging member {member_id}: {e}", exc_info=True)
        
        return JsonResponse(
            {"ok": False, "error": f"Failed to delete member: {str(e)}"},
            status=500
        )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@manager_required
def member_merge(request, source_id):
    """
    Merge a duplicate member into another member (canonical).
    
    GET: Show form to select target member
    POST: Perform merge
    """
    from inventory.services.gym_member_operations import merge_members, find_duplicate_members
    
    business = get_active_business(request)
    source_member = get_object_or_404(GymMember, pk=source_id, business=business)
    
    if request.method == "POST":
        target_id = request.POST.get("target_member_id")
        reason = request.POST.get("merge_reason", "").strip()
        notes = request.POST.get("merge_notes", "").strip()
        
        if not target_id:
            messages.error(request, "Please select a target member to merge into")
            return redirect("gym:member_merge", source_id=source_id)
        
        if not reason:
            messages.error(request, "Merge reason is required")
            return redirect("gym:member_merge", source_id=source_id)
        
        try:
            target_member = GymMember.objects.get(pk=target_id, business=business)
            
            # Perform merge
            with transaction.atomic():
                stats = merge_members(
                    source_member=source_member,
                    target_member=target_member,
                    user=request.user,
                    reason=reason,
                    notes=notes,
                )
            
            messages.success(
                request,
                f"Successfully merged '{source_member.name}' into '{target_member.name}'. "
                f"Moved {stats['payments_moved']} payment(s) and {stats['checkins_moved']} check-in(s)."
            )
            return redirect("gym:member_detail", member_id=target_member.id)
        
        except GymMember.DoesNotExist:
            messages.error(request, "Target member not found")
            return redirect("gym:member_merge", source_id=source_id)
        except ValueError as e:
            messages.error(request, str(e))
            return redirect("gym:member_merge", source_id=source_id)
        except Exception as e:
            messages.error(request, f"Error during merge: {str(e)}")
            return redirect("gym:member_merge", source_id=source_id)
    
    # GET: Show form with suggested targets (other members with similar names)
    from inventory.models_verticals import normalize_member_name
    from inventory.utils_schema import safe_filter_by_field
    
    canonical = normalize_member_name(source_member.name)
    
    # Find potential targets (members with similar canonical names)
    # Safe filter - handles missing name_canonical field gracefully
    base_qs = GymMember.objects.filter(business=business).exclude(id=source_id)
    suggested_targets = safe_filter_by_field(base_qs, "name_canonical", name_canonical=canonical).order_by("joined_at")
    
    # Also show all other members as options
    all_members = GymMember.objects.filter(
        business=business,
    ).exclude(id=source_id).order_by("name")
    
    # Get member stats
    payment_count = GymPayment.objects.filter(member=source_member).count()
    checkin_count = GymCheckIn.objects.filter(member=source_member).count()
    
    return render(
        request,
        "inventory/gym/member_merge.html",
        {
            "business": business,
            "source_member": source_member,
            "suggested_targets": suggested_targets,
            "all_members": all_members,
            "payment_count": payment_count,
            "checkin_count": checkin_count,
        },
    )


# ==============================================================================
# GYM MEMBER BULK ADD
# ==============================================================================


class BulkMemberForm(forms.Form):
    """Form for bulk adding members"""
    
    # Bulk paste input
    bulk_data = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 15,
                "placeholder": "Paste member data here (one per line):\nName, Phone, Email\nOr:\nName | Phone | Email\n\nExample:\nJohn Doe, 0999123456, john@example.com\nJane Smith, 0888765432\nBob Wilson",
            }
        ),
        required=False,
        label="Paste Member Data",
        help_text="Paste multiple members (one per line). Formats supported: CSV or pipe-separated",
    )
    
    # Default trainer for all members
    default_trainer = forms.ModelChoiceField(
        queryset=GymTrainer.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
        label="Default Trainer (optional)",
        help_text="Assign this trainer to all members in the batch",
    )
    
    def __init__(self, business=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if business:
            self.fields["default_trainer"].queryset = GymTrainer.objects.filter(
                business=business, is_active=True
            ).order_by("name")


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def members_bulk_add(request):
    """
    Bulk add multiple gym members at once.
    
    Supports:
    - Pasting CSV or pipe-separated data
    - Name, Phone, Email columns
    - Optional default trainer for all
    - Duplicate detection and skipping
    - Per-row validation with error reporting
    """
    from inventory.services.gym_member_operations import bulk_create_members
    import re
    
    business = get_active_business(request)
    
    if request.method == "POST":
        form = BulkMemberForm(business, request.POST)
        if form.is_valid():
            bulk_data = form.cleaned_data.get("bulk_data", "").strip()
            default_trainer = form.cleaned_data.get("default_trainer")
            
            if not bulk_data:
                messages.error(request, "Please paste member data")
                return redirect("gym:members_bulk_add")
            
            # Parse bulk data
            lines = bulk_data.split("\n")
            members_data = []
            
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                
                # Try to parse as CSV or pipe-separated
                if "|" in line:
                    parts = [p.strip() for p in line.split("|")]
                else:
                    parts = [p.strip() for p in line.split(",")]
                
                # Extract fields
                name = parts[0] if len(parts) > 0 else ""
                phone = parts[1] if len(parts) > 1 else ""
                email = parts[2] if len(parts) > 2 else ""
                
                if name:  # Only add if name is present
                    members_data.append({
                        "name": name,
                        "phone": phone,
                        "email": email,
                        "trainer_id": default_trainer.id if default_trainer else None,
                        "notes": "",
                    })
            
            if not members_data:
                messages.error(request, "No valid member data found")
                return redirect("gym:members_bulk_add")
            
            # Bulk create members
            results = bulk_create_members(
                business=business,
                members_data=members_data,
                user=request.user,
                skip_duplicates=True,
            )
            
            # Show results
            created_count = len(results["created"])
            skipped_count = len(results["skipped_duplicates"])
            error_count = len(results["errors"])
            
            if created_count > 0:
                messages.success(request, f"Successfully created {created_count} member(s)")
            
            if skipped_count > 0:
                skipped_names = [item["name"] for item in results["skipped_duplicates"][:5]]
                more = f" and {skipped_count - 5} more" if skipped_count > 5 else ""
                messages.warning(
                    request,
                    f"Skipped {skipped_count} duplicate(s): {', '.join(skipped_names)}{more}"
                )
            
            if error_count > 0:
                error_msgs = [f"{item['name']}: {item['error']}" for item in results["errors"][:5]]
                more = f" and {error_count - 5} more" if error_count > 5 else ""
                messages.error(
                    request,
                    f"{error_count} error(s): {'; '.join(error_msgs)}{more}"
                )
            
            # Store detailed results in session for results page
            request.session["bulk_add_results"] = {
                "created": [{"id": m.id, "name": m.name, "phone": m.phone} for m in results["created"]],
                "skipped_duplicates": results["skipped_duplicates"],
                "errors": results["errors"],
            }
            
            return redirect("gym:members_bulk_add_results")
    else:
        form = BulkMemberForm(business)
    
    return render(
        request,
        "inventory/gym/members_bulk_add.html",
        {
            "form": form,
            "business": business,
            "title": "Bulk Add Members",
        },
    )


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def members_bulk_add_results(request):
    """Show detailed results of bulk member creation"""
    business = get_active_business(request)
    
    results = request.session.get("bulk_add_results")
    if not results:
        messages.info(request, "No bulk add results to display")
        return redirect("gym:members_list")
    
    # Clear from session
    del request.session["bulk_add_results"]
    
    return render(
        request,
        "inventory/gym/members_bulk_add_results.html",
        {
            "business": business,
            "results": results,
            "title": "Bulk Add Results",
        },
    )


# ==============================================================================
# MEMBERSHIP PLANS (defined by the gym) AND BALANCE PAYMENTS
# ==============================================================================


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
def plans(request):
    """List, add, edit and retire membership plans (manager only for changes)."""
    from django.core.exceptions import ValidationError as _VE

    business = get_active_business(request)
    if request.method == "POST":
        if not _gym_is_manager(request, business):
            messages.error(request, "Only managers can change membership plans.")
            return redirect("gym:plans")
        action = request.POST.get("action", "save")
        plan = None
        if request.POST.get("plan_id"):
            plan = get_object_or_404(GymPlan, pk=request.POST["plan_id"], business=business)
        if action == "toggle" and plan:
            plan.is_active = not plan.is_active
            plan.save(update_fields=["is_active"])
            messages.success(request, f"{plan.name} {'offered again' if plan.is_active else 'retired'}.")
            return redirect("gym:plans")
        name = (request.POST.get("name") or "").strip()
        try:
            days = int(request.POST.get("duration_days") or 0)
            price = Decimal(str(request.POST.get("price") or "0").replace(",", ""))
        except Exception:
            days, price = 0, Decimal("0")
        if not name or days < 1 or price <= 0:
            messages.error(request, "Enter a name, a length of at least 1 day and a price above zero.")
            return redirect("gym:plans")
        if GymPlan.objects.filter(business=business, name__iexact=name).exclude(pk=getattr(plan, "pk", None)).exists():
            messages.error(request, f"A plan called {name} already exists.")
            return redirect("gym:plans")
        if plan is None:
            plan = GymPlan(business=business)
        plan.name, plan.duration_days, plan.price = name, days, price
        plan.save()
        messages.success(request, f"Plan saved: {plan}.")
        return redirect("gym:plans")
    return render(request, "inventory/gym/plans.html", {
        "business": business, "plans": GymPlan.objects.filter(business=business),
        "can_edit": _gym_is_manager(request, business), "active_tab": "plans",
    })


@login_required
@require_business
@require_business_kind(BusinessKind.GYM)
@require_POST
def member_pay_balance(request, member_id):
    from django.core.exceptions import ValidationError as _VE
    from inventory.services.gym_payments import pay_balance

    business = get_active_business(request)
    member = get_object_or_404(GymMember, pk=member_id, business=business)
    try:
        r = pay_balance(business=business, user=request.user, member_id=member.pk,
                        amount=request.POST.get("amount"), method=request.POST.get("method", "cash"),
                        receipt_ref=request.POST.get("receipt_ref", ""))
        if not r["duplicate"]:
            messages.success(request, f"Balance payment recorded. {member.name} now owes MWK {r['outstanding']:,.0f}.")
    except _VE as exc:
        messages.error(request, "; ".join(exc.messages))
    return redirect("gym:member_detail", member_id=member.pk)


def _gym_is_manager(request, business) -> bool:
    from tenants.models import Membership

    if request.user.is_staff or request.user.is_superuser:
        return True
    return Membership.objects.filter(business=business, user=request.user, role="MANAGER", status="ACTIVE").exists()
