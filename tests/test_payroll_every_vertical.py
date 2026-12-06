"""Payslips are reachable from every vertical: one Payroll entry for managers, none for agents."""
import pytest

from inventory.business_kinds import BusinessKind
from inventory.utils_verticals import get_vertical_sidebar_items

KINDS = [k.value for k in BusinessKind if k.value != "generic"]


@pytest.mark.parametrize("kind", KINDS)
def test_payroll_appears_once_and_is_manager_only(kind):
    items = [i for i in get_vertical_sidebar_items(kind) if i.get("key") == "payroll"]
    assert len(items) == 1, kind
    assert items[0]["url"] == "wallet:admin_payslips"
    assert items[0].get("require_manager") is True


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["farm", "mixed_retail", "energy", "phones", "liquor"])
def test_payslip_page_opens_for_a_manager_of_each_vertical(client, kind):
    from django.contrib.auth import get_user_model
    from django.urls import reverse
    from tenants.models import Business, Membership

    user = get_user_model().objects.create_user(username=f"pay-{kind}", email=f"pay-{kind}@example.com",
                                                password="Pay-Check-2026!")
    business = Business.objects.create(name=f"Pay {kind}", business_kind=kind, created_by=user)
    Membership.objects.create(user=user, business=business, role="MANAGER", status="ACTIVE")
    client.force_login(user)
    assert client.get(reverse("wallet:admin_payslips")).status_code == 200
