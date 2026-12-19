"""The Admin Wallet shows one business's money only, even to a superuser working in it."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from tenants.models import Business, Membership
from wallet.models import Ledger, TxnType, WalletTransaction

pytestmark = [pytest.mark.critical, pytest.mark.django_db]


def _cost(biz, amount, note):
    return WalletTransaction.objects.create(business=biz, ledger=Ledger.COMPANY, type=TxnType.COST_ONCE_OFF,
                                            amount=Decimal(amount), note=note,
                                            effective_date=timezone.localdate(), is_recurring=False)


def test_superuser_in_a_workspace_sees_only_that_business(client):
    User = get_user_model()
    owner = User.objects.create_superuser(username="root-own", email="root-own@example.com",
                                          password="Root-pass-2026!")
    mine = Business.objects.create(name="Mine Phones", business_kind="phones", created_by=owner)
    other = Business.objects.create(name="Other Shop", business_kind="phones")
    Membership.objects.create(user=owner, business=mine, role="MANAGER", status="ACTIVE")
    _cost(mine, "-150000", "My rent")
    _cost(other, "-777000", "Their rent")

    client.force_login(owner)
    s = client.session
    s["active_business_id"] = mine.id
    s.save()
    r = client.get(reverse("wallet:admin_home"))
    assert r.status_code == 200
    assert r.context["company_spend"] == Decimal("-150000")
    notes = {t.note for t in r.context["recent"]}
    assert "My rent" in notes and "Their rent" not in notes
