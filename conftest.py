# conftest.py — pytest config to make tests stable & fast

import os
import warnings
import pytest
from uuid import uuid4
from django.utils.text import slugify

# Suppress ResourceWarning for unclosed file descriptors opened by WhiteNoise.
# WhiteNoise opens static files during middleware initialisation and does not
# always close the low-level FileIO objects before Python's GC finalises them.
# This is a known upstream behaviour and is not caused by application code.
# See: https://github.com/evansd/whitenoise/issues (file-handle leak on init)
warnings.filterwarnings("ignore", category=ResourceWarning, message="unclosed file")

# Ensure Django settings are discoverable for pytest
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cc.settings")
os.environ.setdefault("DJANGO_TEST_FORCE_PLAIN_STATIC", "1")


# --- Use syncdb-style DB setup (no migrations) -------------------------------
# This prevents duplicate-index errors like "sale_created_at_idx already exists".
@pytest.fixture(scope="session")
def django_db_use_migrations():
    return False  # tell pytest-django to skip migrations and create tables directly


# You can also skip keepdb so a fresh transient DB is used each run.
@pytest.fixture(scope="session")
def django_db_keepdb():
    return False


# --- Uploaded / generated files go to a temp folder, never the real media/ -----
@pytest.fixture(autouse=True)
def _isolated_media_root(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path / "media")


# --- Start every test with an empty cache -------------------------------------
# Analytics answers are cached per business id for 30s. SQLite reuses ids after a
# test rolls back, so without this a test could read the previous test's numbers.
@pytest.fixture(autouse=True)
def _clear_cache():
    from django.core.cache import cache
    cache.clear()
    yield


# --- Give every test DB access by default ------------------------------------
@pytest.fixture(autouse=True)
def _enable_db_for_all_tests(db):
    # Depending on the db fixture is enough to trigger DB setup
    # (tables created once per session in syncdb mode).
    pass


# --- Reset the tenant thread-local around every test ----------------------
# Logging a user in (force_login) stores the active business id in a
# thread-local. Without a reset it leaks into the next test, where models that
# auto-fill business_id pick up a business that no longer exists.
@pytest.fixture(autouse=True)
def _reset_current_business():
    try:
        from tenants.models import set_current_business_id
    except Exception:
        yield
        return
    set_current_business_id(None)
    yield
    set_current_business_id(None)


# --- Relax settings so Client() requests are resilient in tests --------------
@pytest.fixture(autouse=True)
def _relaxed_test_settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.ALLOWED_HOSTS = ["*", "testserver", "localhost", "127.0.0.1"]
    # Avoid needing hashed-manifest during template/static lookups
    settings.STATICFILES_STORAGE = "django.contrib.staticfiles.storage.StaticFilesStorage"
    try:
        settings.STORAGES["staticfiles"]["BACKEND"] = settings.STATICFILES_STORAGE
    except Exception:
        pass
    # Speed up password hashing in tests
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    # Ensure TESTING is True for notification/on_commit handling
    settings.TESTING = True


# --- Test helpers for creating unique test data ----------------------------
def unique_slug(name="test-biz"):
    """
    Generate a unique slug for test Business objects.

    Usage:
        Business.objects.create(name="Test Biz", slug=unique_slug("Test Biz"), ...)
    """
    base = slugify(name) or "test-biz"
    return f"{base}-{uuid4().hex[:8]}"
