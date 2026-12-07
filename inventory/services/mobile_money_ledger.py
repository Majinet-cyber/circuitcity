"""Recorded mobile-money positions. Amounts in a wallet always belong to its provider."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, F, Q, Sum

from inventory.models_mobilemoney import (
    MobileMoneyNetwork,
    MobileMoneyOpening,
    MobileMoneyReconciliation,
    MobileMoneyTransaction,
    MobileMoneyTxType,
)

ZERO = Decimal("0.00")
PROVIDER_TYPES = (
    MobileMoneyTxType.CASH_IN,
    MobileMoneyTxType.CASH_OUT,
    MobileMoneyTxType.SEND_MONEY,
    MobileMoneyTxType.RECEIVE_MONEY,
    MobileMoneyTxType.FLOAT_PURCHASE,
    MobileMoneyTxType.AIRTIME,
    MobileMoneyTxType.BILL_PAYMENT,
)


@dataclass
class Position:
    cash: Decimal
    float: Decimal
    established: bool
    wallets: dict | None


def wallet_total(wallets):
    return sum((Decimal(value) for value in wallets.values()), ZERO)


def position(business, day: date) -> Position:
    """End of day, or up to now for today. An observed close starts the following day."""
    opening = MobileMoneyOpening.objects.filter(business=business, date__lte=day).first()
    closes = MobileMoneyReconciliation.objects.filter(business=business, date__lte=day)
    movements = MobileMoneyTransaction.objects.filter(business=business, created_at__date__lte=day)
    if opening:
        closes = closes.filter(date__gte=opening.date)
        movements = movements.filter(created_at__date__gte=opening.date)
    last = closes.order_by("-date").first()
    cash = opening.cash if opening else ZERO
    electronic = wallet_total(opening.wallets) if opening else ZERO
    after = movements
    if last:
        cash = last.actual_closing_cash
        electronic = (
            last.actual_closing_float
            if last.actual_closing_float is not None
            else last.expected_closing_float
        )
        after = movements.filter(created_at__date__gt=last.date)
        # Older forms allowed more postings or a second close on the same day. Recover the
        # unsnapshotted deltas, not every row after created_at (which survived a re-close).
        on_close_date = movements.filter(created_at__date=last.date)
        if (
            last.recorded_entry_count is None
            and on_close_date.filter(created_at__gt=last.created_at).exists()
        ):
            final = on_close_date.aggregate(cash=Sum("cash_movement"), electronic=Sum("float_movement"))
            cash += (final["cash"] or ZERO) - (last.total_cash_in - last.total_cash_out)
            electronic += (final["electronic"] or ZERO) - (last.total_float_in - last.total_float_out)
    totals = after.aggregate(cash=Sum("cash_movement"), electronic=Sum("float_movement"))

    # A difference counted only in aggregate cannot safely be assigned to one network.
    split = closes.filter(counted_wallets__isnull=False).order_by("-date").first()
    wallets = split.counted_wallets if split else (opening.wallets if opening else None)
    if wallets is not None:
        later_closes = closes.filter(date__gt=split.date) if split else closes
        unexplained = later_closes.filter(actual_closing_float__isnull=False).exclude(
            actual_closing_float=F("opening_float") + F("total_float_in") - F("total_float_out")
        )
        if unexplained.exists():
            wallets = None
        else:
            wallet_movements = movements.filter(created_at__date__gt=split.date) if split else movements
            by_network = {
                r["network"]: r["delta"]
                for r in wallet_movements.values("network").annotate(delta=Sum("float_movement"))
            }
            wallets = {
                key: Decimal(wallets[key]) + by_network.get(key, ZERO) for key in MobileMoneyNetwork.values
            }
    return Position(
        cash + (totals["cash"] or ZERO),
        electronic + (totals["electronic"] or ZERO),
        bool(opening or last),
        wallets,
    )


def day_open(business, day):
    opening = MobileMoneyOpening.objects.filter(business=business, date=day).first()
    if opening:
        wallets = {key: Decimal(v) for key, v in opening.wallets.items()}
        return Position(opening.cash, wallet_total(wallets), True, wallets)
    return position(business, day - timedelta(days=1))


def day_summary(business, day):
    rows = MobileMoneyTransaction.objects.filter(business=business, created_at__date=day)
    data = rows.aggregate(
        cash_in=Sum("cash_movement", filter=Q(cash_movement__gt=0)),
        cash_out=Sum("cash_movement", filter=Q(cash_movement__lt=0)),
        float_in=Sum("float_movement", filter=Q(float_movement__gt=0)),
        float_out=Sum("float_movement", filter=Q(float_movement__lt=0)),
        commissions=Sum("commission"),
        count=Count("pk"),
        provider_count=Count("pk", filter=Q(tx_type__in=PROVIDER_TYPES)),
    )
    return {
        field: abs(value or ZERO) if field not in ("count", "provider_count") else value
        for field, value in data.items()
    }


def balanced_streak(closes, today):
    """Count consecutive calendar days with both cash and float counted exactly."""
    streak = 0
    expected = today
    for day, cash_diff, actual, opening, money_in, money_out, recorded, statement in (
        closes.order_by("-date")
        .values_list(
            "date",
            "difference",
            "actual_closing_float",
            "opening_float",
            "total_float_in",
            "total_float_out",
            "recorded_entry_count",
            "statement_entry_count",
        )
        .iterator()
    ):
        if not streak and day == today - timedelta(days=1):
            expected = day
        if (
            day != expected
            or cash_diff
            or actual is None
            or actual != opening + money_in - money_out
            or (statement is not None and recorded != statement)
        ):
            break
        streak += 1
        expected -= timedelta(days=1)
    return streak
