"""Every parameter-free HQ page/API answers for a superuser (no 500s), HQ is
closed to ordinary merchants, and HQ never counts trials as paying subscribers."""
from decimal import Decimal

D = Decimal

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


def _su(client, name="hq-data"):
    su = get_user_model().objects.create_superuser(username=name, email=f"{name}@example.com", password="Hq-Check-2026!")
    client.force_login(su)
    return su


def test_empty_platform_shows_no_invented_figures(client):
    import json
    _su(client)
    r = client.get("/hq/", follow=True)
    html = r.content.decode()
    for fake in ("8,700,000", "12,400,000", "Takondwa Banda", "Demo Intelligence", "(demo)", "MWK 12.4M"):
        assert fake not in html, fake
    series = r.context["hq_series"]
    import re as _re
    island = json.loads(_re.search(r'<script id="hqSeries" type="application/json">(.*?)</script>', html, _re.S).group(1))
    assert isinstance(island, dict) and "year" in island  # not double-encoded
    assert sum(series["year"]["merchant_takings"]) == 0 and sum(series["year"]["platform_income"]) == 0
    assert series["payment_mix"] == [] and series["takings_by_vertical"] == []
    assert r.context["mrr_sum"] == 0 and r.context["merchant_takings_30d"] == 0
    a = client.get("/hq/analytics/", follow=True).content.decode()
    assert "MWK 12.4M" not in a and "Takondwa" not in a and ">DEMO<" not in a


def test_businesses_by_vertical_and_money_reconcile(client):
    from django.utils import timezone

    from billing.models import Invoice
    from hq import metrics as M
    from wallet.models import CashBankTransaction

    owner = get_user_model().objects.create_user(username="v-own", email="v-own@example.com", password="x-Check-2026!")
    liquor = Business.objects.create(name="Bar A", business_kind="liquor", created_by=owner)
    Business.objects.create(name="Bar B", business_kind="liquor", created_by=owner, status="SUSPENDED")
    Business.objects.create(name="Shop", business_kind="clothing", created_by=owner)
    rows = {r["kind"]: r for r in M.businesses_by_vertical()}
    assert rows["liquor"]["total"] == 2 and rows["liquor"]["active"] == 1
    assert rows["clothing"]["total"] == 1 and rows["pharmacy"]["total"] == 0  # every vertical listed

    today = timezone.localdate()
    CashBankTransaction.objects.create(business=liquor, date=today, direction="cash_in", category="Sales",
                                       amount=D("50000"), related_sale_reference="liquor:sale:1:cash")
    CashBankTransaction.objects.create(business=liquor, date=today, direction="cash_out", category="Sale voided",
                                       amount=D("10000"), related_sale_reference="liquor:sale:1:cash:reversal")
    CashBankTransaction.objects.create(business=liquor, date=today, direction="cash_in", category="Owner capital",
                                       amount=D("999999"))  # not a sale: excluded
    paid = Invoice.objects.create(business=liquor, status="paid", paid_at=timezone.now())
    unpaid = Invoice.objects.create(business=liquor, status="issued")  # unpaid: never income
    Invoice.objects.filter(pk__in=[paid.pk, unpaid.pk]).update(total=D("25000"))  # bypass line recalculation
    _su(client, "hq-rec")
    ctx = client.get("/hq/", follow=True).context
    assert ctx["merchant_takings_30d"] == D("40000.00")
    assert ctx["platform_income_30d"] == D("25000.00")
    y = ctx["hq_series"]["year"]
    assert sum(y["merchant_takings"]) == 40000 and sum(y["platform_income"]) == 25000


def test_business_directory_chart_data_is_real(client):
    owner = get_user_model().objects.create_user(username="d-own", email="d-own@example.com", password="x-Check-2026!")
    Business.objects.create(name="Pharm", business_kind="pharmacy", created_by=owner)
    _su(client, "hq-dir")
    r = client.get("/hq/businesses/")
    data = r.context["chart_data"]
    assert isinstance(data, dict)
    assert data["businesses_by_vertical"] == {"Cosmetics & Pharmacy": 1}
    assert 35 not in data["active_businesses_trend"]["data"]
    assert "35, 36, 37" not in r.content.decode()


def test_public_business_counter_is_the_real_count(client):
    from django.core.cache import cache
    cache.delete("public_site_counts")
    owner = get_user_model().objects.create_user(username="pc-own", email="pc-own@example.com", password="x-Check-2026!")
    for i in range(6):
        Business.objects.create(name=f"Real {i}", business_kind="liquor", created_by=owner)
    r = client.get("/accounts/login/")
    assert r.context["PUBLIC_METRICS"]["active_businesses"] == Business.objects.filter(status="ACTIVE").count() == 6
    cache.delete("public_site_counts")
