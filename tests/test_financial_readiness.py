"""Financial readiness (formerly 'credit score'): missing data is never scored as good,
no score without revenue evidence, no arbitrary credit limits."""
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from dashboard.services_credit import calculate_business_credit_score
from inventory.business_kinds import BusinessKind

pytestmark = pytest.mark.django_db


def _biz(kind=BusinessKind.PHONES, age_days=0):
    from tests.critical.conftest import bootstrap_business_with_user

    user, business, location = bootstrap_business_with_user(kind, role="MANAGER")
    if age_days:
        type(business).objects.filter(pk=business.pk).update(created_at=timezone.now() - timedelta(days=age_days))
        business.refresh_from_db()
    return user, business


def test_old_business_with_no_sales_is_not_scored():
    _, business = _biz(age_days=800)  # two years old, nothing recorded
    r = calculate_business_credit_score(business)
    assert r["score"] is None
    assert r["data_status"] == "insufficient"
    assert r["label"] == "Insufficient financial history"
    assert "lender" not in r["financing_readiness_title"].lower()
    assert r["recommended_credit_limit_range"] is None
    debt = r["components"]["debt_exposure"]
    assert debt["score"] is None and "unknown" in debt["explanation"]
    assert any(m["factor"] == "Debt Exposure" for m in r["missing"])
    assert r["methodology_version"] and r["disclaimer"]


def test_hq_page_shows_distribution_and_no_limits(client):
    _biz(age_days=800)
    from django.contrib.auth import get_user_model

    admin = get_user_model().objects.create_superuser("hqadmin", "hq@example.com", "pw-Hq-123456")
    client.force_login(admin)
    html = client.get(reverse("hq:business_credit_scores")).content.decode()
    assert 'data-testid="readiness-distribution"' in html
    assert "Insufficient financial history" in html
    assert "Recommended Limit" not in html and "lender-ready" not in html.lower()


def test_business_with_revenue_history_is_scored(monkeypatch):
    from decimal import Decimal

    import dashboard.services_credit as sc

    _, business = _biz(age_days=400)
    monkeypatch.setattr(sc, "_monthly_revenue_series",
                        lambda b, months=6: [900000.0, 1000000.0, 950000.0, 1100000.0, 1000000.0, 1050000.0][:months])
    monkeypatch.setattr(sc, "_sales_totals", lambda b, s, e: {
        "source": "test", "count": 120, "revenue": Decimal("6000000"), "cost": Decimal("4200000"), "days": 110})
    r = sc.calculate_business_credit_score(business)
    assert r["data_status"] == "assessed" and isinstance(r["score"], int)
    assert r["recommended_credit_limit_range"] is None


def test_some_sales_but_one_month_is_building(monkeypatch):
    from decimal import Decimal

    import dashboard.services_credit as sc

    _, business = _biz()
    monkeypatch.setattr(sc, "_monthly_revenue_series", lambda b, months=6: [0.0] * (months - 1) + [50000.0])
    monkeypatch.setattr(sc, "_sales_totals", lambda b, s, e: {
        "source": "test", "count": 4, "revenue": Decimal("50000"), "cost": Decimal("30000"), "days": 3})
    r = sc.calculate_business_credit_score(business)
    assert r["score"] is None and r["data_status"] == "building"
    assert r["label"] == "Building financial profile"
