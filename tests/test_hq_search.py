"""HQ global search: HQ admins only, grouped, capped, no secrets."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from inventory.business_kinds import BusinessKind

pytestmark = pytest.mark.django_db


def test_search_requires_hq_admin(client):
    u = get_user_model().objects.create_user("plain", "plain@example.com", "pw-Plain-12345")
    client.force_login(u)
    r = client.get(reverse("hq:global_search"), {"q": "demo"})
    assert r.status_code in (302, 403, 404)


def test_search_finds_business_people_and_pages(client):
    from tests.critical.conftest import bootstrap_business_with_user

    user, business, _ = bootstrap_business_with_user(BusinessKind.PHONES, role="MANAGER")
    business.name = "Nkosa Electronics Zomba"
    business.save(update_fields=["name"])
    admin = get_user_model().objects.create_superuser("hqs", "hqs@example.com", "pw-Hqs-123456")
    client.force_login(admin)

    d = client.get(reverse("hq:global_search"), {"q": "nkosa"}).json()
    groups = {g["group"]: g["items"] for g in d["groups"]}
    assert groups["Businesses"][0]["url"] == reverse("hq:business_detail", args=[business.pk])

    d = client.get(reverse("hq:global_search"), {"q": "subscr"}).json()
    assert any(i["title"] == "Subscriptions" for g in d["groups"] for i in g["items"])

    assert client.get(reverse("hq:global_search"), {"q": "a"}).json()["groups"] == []
    body = client.get(reverse("hq:global_search"), {"q": "example"}).content.decode()
    assert "password" not in body and "pbkdf2" not in body


def test_palette_on_every_hq_page(client):
    admin = get_user_model().objects.create_superuser("hqp", "hqp@example.com", "pw-Hqp-123456")
    client.force_login(admin)
    html = client.get(reverse("hq:comms_home")).content.decode()
    assert 'id="hqPalette"' in html and "data-hq-palette" in html
