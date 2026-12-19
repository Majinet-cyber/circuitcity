# circuitcity/inventory/models_attendance.py
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.contrib.auth import get_user_model

# Use string references to avoid circular imports
# Location is defined in inventory.models, which imports TimeLog from here
# This allows syncdb/migrations to create tables in the correct order
User = get_user_model()

# ---------------------------------------------------------------------
# Core enums / helpers
# ---------------------------------------------------------------------
CHECKIN_TYPES = (
    ("ARRIVAL", "Arrival"),
    ("DEPARTURE", "Departure"),
    ("BREAK", "Break started"),
    ("BREAK_END", "Break ended"),
    ("AWAY", "Left premises"),
    ("RETURN", "Returned to premises"),
    ("OFFSITE", "Off-site work started"),
    ("ONSITE", "Off-site work ended"),
)


def _mwk(n: int) -> Decimal:
    return Decimal(n)


# ---------------------------------------------------------------------
# TimeLog — canonical attendance event
# ---------------------------------------------------------------------
class TimeLog(models.Model):
    """
    Raw events when an agent taps 'Check-in now' (Arrival/Departure).
    Keep 'business' nullable initially to avoid one-off default prompts;
    you can backfill from location.business then tighten later.
    """

    business = models.ForeignKey(
        "tenants.Business",  # String reference to avoid circular import
        on_delete=models.CASCADE,
        related_name="time_logs",
        db_index=True,
        null=True,
        blank=True,  # <-- keep nullable for smooth migration
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,  # String reference for user model
        on_delete=models.CASCADE,
        related_name="time_logs",
        db_index=True,
    )
    location = models.ForeignKey(
        "inventory.Location",  # String reference to avoid circular import
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="time_logs",
    )
    kind = models.CharField(
        max_length=10,
        choices=CHECKIN_TYPES,
        default="ARRIVAL",
        db_index=True,
    )
    ts = models.DateTimeField(default=timezone.now, db_index=True)

    # optional geo snapshot at check-in (renamed fields)
    lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    lon = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    geofence_status = models.CharField(max_length=32, blank=True, default="")
    note = models.TextField(blank=True, default="")
    # 2026-12-18: how the event was made. "auto" = confirmed by GPS on the server, "manual" = a tap,
    # "manager" = recorded or corrected by a manager. Blank on older rows.
    source = models.CharField(max_length=10, blank=True, default="", db_index=True)
    verified = models.BooleanField(null=True, blank=True)  # inside/outside the fence was proven
    sample_id = models.CharField(max_length=64, null=True, blank=True, unique=True)  # replay guard
    # AWAY events only: how long GPS readings actually showed the person outside, and the last such reading.
    # A phone that went silent leaves a gap here, so an unseen period is never treated as proven absence.
    confirmed_secs = models.PositiveIntegerField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-ts",)
        indexes = [
            models.Index(fields=["business", "ts"], name="timelog_biz_ts_idx"),
            models.Index(fields=["user", "ts"], name="timelog_user_ts_idx"),
            models.Index(fields=["location", "ts"], name="timelog_loc_ts_idx"),
        ]

    def __str__(self):
        return f"{self.ts:%Y-%m-%d %H:%M} {self.user} {self.kind}"


# ---------------------------------------------------------------------
# Attendance policy (defaults)
# ---------------------------------------------------------------------
DEFAULT_OPENING_HOUR = time(8, 0, 0)  # 08:00
LATE_DEDUCT_PER_30 = _mwk(3000)
EARLY_BONUS_PER_30 = _mwk(5000)
WEEKEND_BONUS = _mwk(10000)


@dataclass
class AttendanceOutcome:
    minutes_late: int = 0
    minutes_early: int = 0
    weekend_bonus: Decimal = Decimal(0)
    late_deduction: Decimal = Decimal(0)
    early_bonus: Decimal = Decimal(0)

    @property
    def net_adjustment(self) -> Decimal:
        return self.early_bonus + self.weekend_bonus - self.late_deduction


def compute_attendance_outcome(at_ts: datetime, kind: str) -> AttendanceOutcome:
    """
    Compute rewards/penalties for a given ARRIVAL log timestamp.
    Only ARRIVAL generates adjustments.
    """
    if kind != "ARRIVAL":
        return AttendanceOutcome()

    local = timezone.localtime(at_ts)
    opening = local.replace(
        hour=DEFAULT_OPENING_HOUR.hour,
        minute=DEFAULT_OPENING_HOUR.minute,
        second=0,
        microsecond=0,
    )

    # Weekend?
    is_weekend = local.weekday() >= 5  # 5=Sat, 6=Sun
    outcome = AttendanceOutcome()

    if is_weekend:
        outcome.weekend_bonus = WEEKEND_BONUS
        return outcome

    delta = local - opening
    if delta.total_seconds() > 0:
        # Late: charge per started 30-min block
        mins = int((delta.total_seconds() + 59) // 60)  # ceil to minute
        blocks = (mins + 29) // 30  # ceil to 30-min blocks
        outcome.minutes_late = mins
        outcome.late_deduction = LATE_DEDUCT_PER_30 * blocks
    else:
        # Early: reward per started 30-min block
        mins = int((-delta.total_seconds() + 59) // 60)
        blocks = (mins + 29) // 30
        outcome.minutes_early = mins
        outcome.early_bonus = EARLY_BONUS_PER_30 * blocks

    return outcome



# ---------------------------------------------------------------------
# Automatic attendance per store (2026-12-18)
# ---------------------------------------------------------------------
class StoreAttendance(models.Model):
    """Automatic check-in / away / return for one store. The fence itself stays on Location
    (latitude, longitude, geofence_radius_m); this row says it was set up on purpose, by whom,
    and whether automatic attendance is on. No row = never confirmed (old 150 m defaults)."""

    location = models.OneToOneField("inventory.Location", on_delete=models.CASCADE, related_name="attendance_setup")
    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="store_attendance")
    auto_enabled = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)  # bumps when the fence moves
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    updated_at = models.DateTimeField(auto_now=True)
    last_accuracy_m = models.PositiveIntegerField(null=True, blank=True)  # accuracy when the pin was set

    class Meta:
        indexes = [models.Index(fields=["business", "auto_enabled"], name="storeatt_biz_auto_idx")]

    def __str__(self):
        return f"{self.location} auto={'on' if self.auto_enabled else 'off'} v{self.version}"


class AttendanceEvidence(models.Model):
    """The GPS run in progress for one person: the first reading that pointed to a change
    (arrive / leave / return) and how many agreeing readings followed. Kept in the database so
    every web worker sees the same run. Cleared once the change is confirmed or contradicted."""

    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    zone = models.CharField(max_length=8, blank=True, default="")  # inside | outside | ""
    first_at = models.DateTimeField(null=True, blank=True)  # capture time of the first qualifying reading
    first_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    first_lon = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    first_accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    first_distance_m = models.PositiveIntegerField(null=True, blank=True)
    count = models.PositiveSmallIntegerField(default=0)
    last_fix_at = models.DateTimeField(null=True, blank=True)  # last reading of any kind (signal freshness)
    seen_outside_at = models.DateTimeField(null=True, blank=True)  # re-arms auto check-in after a checkout
    fence_version = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "user"], name="attevidence_biz_user_uniq")]


# ---------------------------------------------------------------------
# Time-away policy and month end (2026-12-19). Off until an owner sets one.
# ---------------------------------------------------------------------
class AttendancePolicy(models.Model):
    """One version of a store's time-away rule. Rows are never edited: a change adds a version that
    applies to incidents from effective_at on, so nothing is ever judged by a later rule."""

    FLAG, PER_MINUTE = "flag", "per_minute"
    METHODS = ((FLAG, "Flag for review only"), (PER_MINUTE, "Amount per minute, if approved"))

    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="attendance_policies")
    location = models.ForeignKey("inventory.Location", on_delete=models.CASCADE, related_name="attendance_policies")
    version = models.PositiveIntegerField(default=1)
    enabled = models.BooleanField(default=False)
    grace_minutes = models.PositiveSmallIntegerField(default=5)
    method = models.CharField(max_length=12, choices=METHODS, default=FLAG)
    rate_per_minute = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    max_per_day = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    exempt_user_ids = models.JSONField(default=list, blank=True)
    authority = models.TextField(blank=True, default="")  # the written basis for a deduction (contract clause...)
    effective_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-version",)
        constraints = [models.UniqueConstraint(fields=["location", "version"], name="attpolicy_loc_version_uniq")]


class AttendanceAdjustment(models.Model):
    """A proposed consequence of one confirmed time-away incident. Proposing changes no money."""

    PROPOSED, DISPUTED, WAIVED, APPROVED, REVERSED, VOID = (
        "proposed", "disputed", "waived", "approved", "reversed", "void")
    STATUSES = ((PROPOSED, "To review"), (DISPUTED, "Explained, to review"), (WAIVED, "Waived"),
                (APPROVED, "Approved"), (REVERSED, "Reversed"), (VOID, "Cancelled: record corrected"))

    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="attendance_adjustments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attendance_adjustments")
    location = models.ForeignKey("inventory.Location", null=True, on_delete=models.SET_NULL, related_name="+")
    policy = models.ForeignKey(AttendancePolicy, on_delete=models.PROTECT, related_name="adjustments")
    away_log = models.OneToOneField(TimeLog, on_delete=models.PROTECT, related_name="adjustment")  # one per incident
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField()
    confirmed_minutes = models.PositiveIntegerField()
    grace_minutes = models.PositiveSmallIntegerField()
    eligible_minutes = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)  # null = flag only
    status = models.CharField(max_length=10, choices=STATUSES, default=PROPOSED, db_index=True)
    explanation = models.TextField(blank=True, default="")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    wallet_txn = models.OneToOneField("wallet.WalletTransaction", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+")
    reversal_txn = models.OneToOneField("wallet.WalletTransaction", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-started_at",)
        indexes = [models.Index(fields=["business", "status"], name="attadj_biz_status_idx")]


class AttendanceAdjustmentEvent(models.Model):
    """Everything that happened to a proposal: who, what, when, why."""

    adjustment = models.ForeignKey(AttendanceAdjustment, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+")
    action = models.CharField(max_length=12)
    note = models.TextField(blank=True, default="")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("at", "id")


class AttendanceMonth(models.Model):
    """A closed month's figures. Later corrections add a version; an old version is never changed."""

    business = models.ForeignKey("tenants.Business", on_delete=models.CASCADE, related_name="attendance_months")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    version = models.PositiveIntegerField(default=1)
    data = models.JSONField(default=dict)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-year", "-month", "-version")
        constraints = [models.UniqueConstraint(fields=["business", "year", "month", "version"],
                                               name="attmonth_biz_ym_version_uniq")]
