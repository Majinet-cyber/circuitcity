"""Signup describe box (EMAJINET_ONBOARDING_V2) is kept on the new business."""
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from capabilities.models import BusinessProfile
from capabilities.services import profile_from_signup
from tenants.models import Business

PW = "x9Kf!m2Pz#7Qw@vL"


def _signup(client, *, kind, describe):
    url = reverse("accounts:signup_manager")
    email = f"desc-{uuid.uuid4().hex[:8]}@test.local"
    client.post(url, {"step": 1, "action": "next", "email": email, "full_name": "Desc Owner",
                      "password1": PW, "password2": PW})
    client.post(url, {"step": 2, "action": "next", "business_name": f"Shop {uuid.uuid4().hex[:6]}",
                      "business_kind": kind, "subdomain": "", "business_description": describe})
    client.post(url, {"step": 3, "action": "create", "agree": "on"}, follow=True)
    user = get_user_model().objects.get(email__iexact=email)
    return Business.objects.get(created_by=user)


@pytest.fixture
def managers(db):
    from django.contrib.auth.models import Group

    Group.objects.get_or_create(name="Manager")


def test_description_and_activities_saved_when_enabled(client, settings, managers):
    settings.EMAJINET_ONBOARDING_V2 = True
    biz = _signup(client, kind="liquor", describe="bar and we also sell phones and chargers")
    prof = BusinessProfile.objects.get(business=biz)
    assert prof.description.startswith("bar and")
    assert prof.activities[0] == "liquor"  # chosen type stays the home
    assert "phones_electronics" in prof.activities
    assert prof.capability_overrides == {}


def test_nothing_saved_when_disabled(client, settings, managers):
    settings.EMAJINET_ONBOARDING_V2 = False
    biz = _signup(client, kind="liquor", describe="bar and phones")
    assert biz.business_kind == "liquor"
    assert not BusinessProfile.objects.filter(business=biz).exists()


@pytest.mark.django_db
def test_never_overwrites_an_existing_profile():
    biz = Business.objects.create(name="Has Profile", business_kind="liquor", status="ACTIVE")
    BusinessProfile.objects.create(business=biz, activities=["liquor"], description="mine")
    assert profile_from_signup(biz, "phones") is None
    assert BusinessProfile.objects.get(business=biz).description == "mine"
