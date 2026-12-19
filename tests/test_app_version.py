"""
Tests for app version functionality.
"""
import json
import pytest
from django.test import Client, RequestFactory, override_settings
from django.template import Context, Template
from cc.context_processors import app_version
from core.views_debug import app_version_view


@pytest.mark.django_db
class TestAppVersion:
    """Test app version functionality."""

    def test_version_context_processor(self):
        """Test that app_version context processor returns version."""
        factory = RequestFactory()
        request = factory.get("/")
        
        context = app_version(request)
        
        assert "APP_VERSION" in context
        assert context["APP_VERSION"]  # Should have a value

    @override_settings(APP_VERSION="9.9.9")
    def test_version_context_processor_custom_version(self):
        """Test context processor with custom version."""
        factory = RequestFactory()
        request = factory.get("/")
        
        context = app_version(request)
        
        assert context["APP_VERSION"] == "9.9.9"

    def test_version_api_endpoint(self):
        """Test that version API endpoint returns JSON with version."""
        client = Client()
        response = client.get("/api/version/")
        
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json"
        
        data = response.json()
        assert "version" in data
        assert data["version"]  # Should have a value

    @override_settings(APP_VERSION="9.9.9")
    def test_version_api_endpoint_custom_version(self):
        """Test version API with custom version."""
        client = Client()
        response = client.get("/api/version/")
        
        assert response.status_code == 200
        data = response.json()
        assert data["version"] == "9.9.9"

    @override_settings(APP_VERSION="1.2.3")
    def test_version_in_rendered_template(self):
        """Test that APP_VERSION appears in rendered templates."""
        # Create a simple test template
        template = Template("Version: {{ APP_VERSION }}")
        
        factory = RequestFactory()
        request = factory.get("/")
        
        # Create context with our context processor
        context = Context(app_version(request))
        
        rendered = template.render(context)
        assert "1.2.3" in rendered

    def test_version_api_no_cache(self):
        """Test that version API can be called multiple times (no aggressive caching)."""
        client = Client()
        
        # Call twice to ensure it works consistently
        response1 = client.get("/api/version/")
        response2 = client.get("/api/version/")
        
        assert response1.status_code == 200
        assert response2.status_code == 200
        
        data1 = response1.json()
        data2 = response2.json()
        
        assert data1["version"] == data2["version"]

    def test_version_view_function_directly(self):
        """Test app_version_view function directly."""
        factory = RequestFactory()
        request = factory.get("/api/version/")
        
        response = app_version_view(request)
        
        assert response.status_code == 200
        # Parse JSON from response content
        data = json.loads(response.content)
        assert "version" in data



# ── Release record, endpoint and update notice (docs/RELEASES.md) ───────────

import json as _json
import os as _os

from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from core import release as R


@pytest.mark.django_db
def test_endpoint_is_never_cached_and_keeps_old_fields(client, settings):
    r = client.get("/api/version/")
    assert "no-store" in r["Cache-Control"]
    data = r.json()
    for key in ("version", "build", "environment", "timestamp", "release_date", "notes"):
        assert key in data, key
    assert data["version"] == settings.APP_VERSION == R.version()
    assert data["build"] == settings.BUILD_ID
    assert len(data["notes"]) <= 3


@pytest.mark.django_db
def test_build_is_stable_and_not_a_time(client):
    a = client.get("/api/version/").json()["build"]
    b = client.get("/api/version/").json()["build"]
    assert a == b and a == R.build_id()
    assert not a.isdigit() or len(a) < 10  # never a unix timestamp


def test_build_prefers_the_deployed_commit(monkeypatch):
    R.build_id.cache_clear()
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123456789abcdef")
    try:
        assert R.build_id() == "0123456"
    finally:
        R.build_id.cache_clear()


def test_record_validation():
    ok = [R.Release("2.0.1"), R.Release("2.0.0"), R.Release("1.1.0")]
    assert R.validate(ok) == []
    assert R.validate([R.Release("2.0.0"), R.Release("2.0.0")])
    assert R.validate([R.Release("1.0.0"), R.Release("2.0.0")])
    assert R.validate([R.Release("v2")])
    assert R.validate([R.Release("2.0.0", date="12/12/2026")])


def test_the_tracked_record_is_valid():
    assert R.validate(R.releases(R.RECORD)) == []
    assert R.parse_version(R.releases(R.RECORD)[0].version) > (1, 1, 0)  # above the last deployed 1.1.0


def _tmp_record(tmp_path, monkeypatch):
    p = tmp_path / "releases.json"
    p.write_text(_json.dumps({"releases": [{"version": "2.0.0", "date": "2026-12-12", "notes": ["x"]},
                                           {"version": "1.1.0", "date": "", "notes": []}]}), encoding="utf-8")
    monkeypatch.setenv("EMAJINET_RELEASE_FILE", str(p))
    return p


@pytest.mark.parametrize("part,expected", [("patch", "2.0.1"), ("minor", "2.1.0"), ("major", "3.0.0")])
def test_release_command_bumps(tmp_path, monkeypatch, part, expected):
    p = _tmp_record(tmp_path, monkeypatch)
    call_command("release", part, note=["Faster search"], date="2026-12-13")
    data = _json.loads(p.read_text(encoding="utf-8"))
    assert data["releases"][0] == {"version": expected, "date": "2026-12-13", "notes": ["Faster search"]}
    assert R.validate(R.releases(p)) == []


def test_release_command_refuses_bad_input(tmp_path, monkeypatch):
    _tmp_record(tmp_path, monkeypatch)
    with pytest.raises(CommandError):
        call_command("release", "patch")  # no note
    with pytest.raises(CommandError):
        call_command("release", "patch", note=["a", "b", "c", "d"])
    with pytest.raises(CommandError):
        call_command("release", "patch", note=["x"], date="13/12/2026")


def test_release_check_reports_stale_env_override(tmp_path, monkeypatch, capsys):
    _tmp_record(tmp_path, monkeypatch)
    R.current.cache_clear()
    monkeypatch.setenv("APP_VERSION", "1.1.0")
    try:
        assert "APP_VERSION=1.1.0" in R.env_override_problem()
        call_command("release", "check")
        assert "APP_VERSION=1.1.0" in capsys.readouterr().out
    finally:
        R.current.cache_clear()


@pytest.fixture
def staff(django_user_model, client):
    u = django_user_model.objects.create_user(username="upd-user", password="x-Pass-12345")
    client.force_login(u)
    return u


@pytest.mark.django_db
def test_flag_off_keeps_the_original_checker(client, staff, settings):
    settings.EMAJINET_UPDATES = False
    html = client.get(reverse("accounts:settings_unified"), follow=True).content.decode()
    assert 'id="em-release"' not in html
    assert client.get(reverse("accounts:about_emajinet")).status_code == 404


@pytest.mark.django_db
def test_flag_on_page_and_endpoint_agree(client, staff, settings):
    settings.EMAJINET_UPDATES = True
    r = client.get(reverse("accounts:about_emajinet"))
    assert r.status_code == 200
    html = r.content.decode()
    cfg = _json.loads(html.split('<script type="application/json" id="em-release">')[1].split("</script>")[0])
    api = client.get("/api/version/").json()
    assert cfg["version"] == api["version"] and cfg["build"] == api["build"]
    assert f"emajinet-updates.js?v={api['build']}" in html
    assert "window.location.reload(true)" not in html  # the old unconditional reload is not on the page
    assert html.count('id="em-release"') == 1
    assert f"Emajinet v{api['version']}" in html and api["build"] in html  # About: number + copyable build
    assert "Release history" in html and "Check for updates" in html


@pytest.mark.django_db
def test_public_pages_have_no_staff_prompts(client, settings):
    settings.EMAJINET_UPDATES = True
    for url in (reverse("staticpages:home"), "/marketplace/"):
        html = client.get(url).content.decode()
        assert 'id="em-release"' not in html and "emajinet-updates.js" not in html, url


@pytest.mark.django_db
def test_login_footer_shows_the_version_only(client, settings):
    settings.EMAJINET_UPDATES = True
    html = client.get(reverse("login"), follow=True).content.decode()
    assert f"Emajinet v{settings.APP_VERSION}" in html and "emajinet-updates.js" not in html


def test_sale_pages_register_their_basket_with_the_guard():
    from pathlib import Path
    from django.conf import settings as s
    for name in ("inventory/place_order.html", "liquor_v3/pos.html", "verticals/clothing/till.html",
                 "verticals/groceries_v2/sell.html", "verticals/mixed_retail/sell.html",
                 "verticals/pharmacy/sell_simple.html", "verticals/phones/pos.html"):
        text = (Path(s.BASE_DIR) / "templates" / name).read_text(encoding="utf-8")
        assert "EmajinetWork.watch('sale-basket'" in text, name


def test_client_never_reloads_or_wipes_state():
    from pathlib import Path
    from django.conf import settings as s
    js = (Path(s.BASE_DIR) / "static" / "js" / "emajinet-updates.js").read_text(encoding="utf-8")
    for forbidden in ("location.reload", "localStorage.clear", "caches.delete", "serviceWorker.register", "sessionStorage.clear"):
        assert forbidden not in js, forbidden
    assert "location.assign" in js  # one GET navigation


@pytest.mark.django_db
def test_old_checker_still_understands_the_new_endpoint(client, staff, settings):
    """Tabs opened before the first rollout run the original checker: it fetches /api/version/
    and compares `version` with the number baked into the page. The new payload must keep that."""
    settings.EMAJINET_UPDATES = False
    html = client.get(reverse("accounts:settings_unified"), follow=True).content.decode()
    assert 'fetch("/api/version/?_="' in html and "data.version !== CURRENT_VERSION" in html
    data = client.get("/api/version/").json()
    assert isinstance(data["version"], str) and data["version"] != "1.1.0"  # old 1.1.0 tabs see their pill
