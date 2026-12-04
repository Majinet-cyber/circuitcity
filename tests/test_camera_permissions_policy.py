"""The scanners need the camera: our own pages may use it, other origins may not."""
import pytest

pytestmark = pytest.mark.django_db


def test_permissions_policy_allows_camera_for_own_pages(client):
    r = client.get("/landing/", follow=True)
    policy = r.headers.get("Permissions-Policy", "")
    assert "camera=(self)" in policy
    assert "camera=()" not in policy
    assert "microphone=()" in policy  # still off: nothing records audio
