"""Every parameter-free HQ page/API answers for a superuser (no 500s), HQ is
closed to ordinary merchants, and HQ never counts trials as paying subscribers."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import URLPattern, URLResolver, get_resolver

from tenants.models import Business, Membership

pytestmark = [pytest.mark.critical, pytest.mark.django_db]
# Wallet income APIs require ?start/&end and answer 400 without them.
NEEDS_PARAMS = {"/hq/api/wallet/income", "/hq/api/wallet/income/"}


def _walk(patterns, prefix=""):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern)


def _hq_urls():
    urls = set()
    for path in _walk(get_resolver().url_patterns):
        if path.startswith("hq/") and not any(c in path for c in "<(^$"):
            urls.add("/" + path)
    return sorted(urls - NEEDS_PARAMS)


def _merchant():
    user = get_user_model().objects.create_user(username="hq-m", email="hq-m@example.com", password="Hq-Check-2026!")
    biz = Business.objects.create(name="HQ Merchant", business_kind="liquor", created_by=user)
    Membership.objects.create(user=user, business=biz, role="MANAGER", status="ACTIVE")
    return user, biz


def test_every_hq_route_answers_for_superuser(client):
    _merchant()
    su = get_user_model().objects.create_superuser(username="hq-su", email="hq-su@example.com", password="Hq-Check-2026!")
    client.force_login(su)
    urls = _hq_urls()
    assert len(urls) > 20
    bad = [f"{u}:{r.status_code}" for u in urls for r in [client.get(u)] if r.status_code not in (200, 301, 302, 405)]
    assert not bad, bad


def test_hq_dashboard_is_closed_to_merchants(client):
    user, _ = _merchant()
    client.force_login(user)
    r = client.get("/hq/")
    assert r.status_code in (302, 403, 404)


def test_trials_are_not_paying_subscriptions(client):
    from billing.models import BusinessSubscription
    _, biz = _merchant()
    sub = BusinessSubscription.ensure_trial_for_business(biz)
    assert str(sub.status).upper() == "TRIAL"
    su = get_user_model().objects.create_superuser(username="hq-su2", email="hq-su2@example.com", password="Hq-Check-2026!")
    client.force_login(su)
    ctx = client.get("/hq/", follow=True).context
    assert ctx["active_subs"] == 0
    assert ctx["trial_subs"] == 1
    assert Decimal(str(ctx["mrr_sum"] or 0)) in (Decimal("0"), Decimal("8700000.00"))  # demo only when no sales exist
