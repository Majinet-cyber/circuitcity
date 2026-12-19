# simulator/views.py
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.db.models import Sum, Count

from .forms import ScenarioForm
from .logic import run_deterministic
from .models import Scenario, SimulationRun


# ------------------------------
# Helpers
# ------------------------------
def _scenario_payload(s: Scenario) -> Dict[str, Any]:
    """
    Convert a Scenario model to the numeric payload expected by run_deterministic().
    Cast to primitive types to avoid Decimal/JSON issues.
    """
    return {
        "baseline_monthly_units": int(getattr(s, "baseline_monthly_units", 0) or 0),
        "avg_unit_price": float(getattr(s, "avg_unit_price", 0.0) or 0.0),
        "variable_cost_pct": float(getattr(s, "variable_cost_pct", 0.0) or 0.0),
        "monthly_fixed_costs": float(getattr(s, "monthly_fixed_costs", 0.0) or 0.0),
        "monthly_growth_pct": float(getattr(s, "monthly_growth_pct", 0.0) or 0.0),
        "months": int(getattr(s, "months", 12) or 12),
        # Optional knobs used by the engine if present:
        "tax_rate_pct": float(getattr(s, "tax_rate_pct", 0.0) or 0.0),
        "opening_cash": float(getattr(s, "opening_cash", 0.0) or 0.0),
    }


def _wants_json(request: HttpRequest) -> bool:
    """
    Lightweight content negotiation: if the request prefers JSON
    (AJAX/fetch) or explicitly asks for it (?format=json).
    """
    if request.GET.get("format") == "json":
        return True
    accept = (request.headers.get("Accept") or "").lower()
    return "application/json" in accept or "json" in accept


def _get_results_json(run: SimulationRun) -> Dict[str, Any]:
    """
    Access results payload on either `results_json` (new) or legacy `result_json`.
    """
    return getattr(run, "results_json", None) or getattr(run, "result_json", {}) or {}


def _create_run(scenario: Scenario, result: Dict[str, Any]) -> SimulationRun:
    """
    Persist a SimulationRun regardless of whether the model field is `results_json`
    or the legacy `result_json`.
    """
    field_name = "results_json" if hasattr(SimulationRun, "results_json") else "result_json"
    return SimulationRun.objects.create(**{"scenario": scenario, field_name: result})


def _parse_ids(request: HttpRequest, cap: int = 8) -> List[int]:
    """
    Accepts both repeated ?id=1&id=2 and a single comma-delimited ?ids=1,2,3.
    Returns a de-duplicated, numeric list capped to `cap`.
    """
    ids: List[str] = request.GET.getlist("id")
    if request.GET.get("ids"):
        ids.extend(x.strip() for x in request.GET["ids"].split(","))
    clean: List[int] = []
    for s in ids:
        if s and s.isdigit():
            clean.append(int(s))
    seen = set()
    ordered: List[int] = []
    for i in clean:
        if i not in seen:
            seen.add(i)
            ordered.append(i)
        if len(ordered) >= cap:
            break
    return ordered


# ------------------------------
# Views
# ------------------------------
@login_required
def sim_home(request: HttpRequest) -> HttpResponse:
    """
    Scenarios list for the current user (latest first).
    """
    scenarios = Scenario.objects.filter(owner=request.user).order_by("-created_at", "-id").prefetch_related("runs")
    return render(request, "simulator/home.html", {"scenarios": scenarios})


@login_required
def sim_new(request: HttpRequest) -> HttpResponse:
    """
    Create a new scenario.
    """
    if request.method == "POST":
        form = ScenarioForm(request.POST)
        if form.is_valid():
            scenario = form.save(commit=False)
            scenario.owner = request.user
            scenario.save()
            messages.success(request, "Scenario created.")
            return redirect("simulator:detail", pk=scenario.pk)
        messages.error(request, "Please fix the errors and try again.")
    else:
        form = ScenarioForm()
    return render(request, "simulator/new.html", {"form": form})


@login_required
def sim_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """
    Scenario details with latest run (if any).
    """
    scenario = get_object_or_404(Scenario, pk=pk, owner=request.user)
    latest = scenario.runs.order_by("-created_at", "-id").first()

    # Provide a ready-to-embed dict for the template (avoid non-existent template filters)
    latest_payload = _get_results_json(latest) if latest else {}

    return render(
        request,
        "simulator/detail.html",
        {
            "scenario": scenario,
            "latest": latest,
            "latest_payload": latest_payload,
        },
    )


@login_required
@require_POST
def sim_run(request: HttpRequest, pk: int) -> HttpResponse:
    """
    Run a simulation for the scenario.
    - If the request prefers JSON (AJAX/fetch), return the run result as JSON.
    - Otherwise, persist the run and redirect back to detail with a flash message.
    """
    scenario = get_object_or_404(Scenario, pk=pk, owner=request.user)

    # Allow ad-hoc overrides in POST without saving them to the Scenario
    overrides: Dict[str, Any] = {}
    for key in (
        "baseline_monthly_units",
        "avg_unit_price",
        "variable_cost_pct",
        "monthly_fixed_costs",
        "monthly_growth_pct",
        "months",
        "tax_rate_pct",
        "opening_cash",
    ):
        if key in request.POST:
            val = request.POST.get(key)
            try:
                if key in ("baseline_monthly_units", "months"):
                    overrides[key] = int(val)
                else:
                    overrides[key] = float(val)
            except Exception:
                pass  # ignore bad overrides; fallback to scenario value

    payload = _scenario_payload(scenario)
    payload.update(overrides)

    results = run_deterministic(payload)
    run = _create_run(scenario, results)

    if _wants_json(request):
        return JsonResponse(
            {"ok": True, "scenario_id": scenario.pk, "run_id": run.pk, "data": results},
            status=200,
        )

    messages.success(request, "Simulation run completed.")
    return redirect("simulator:detail", pk=scenario.pk)


@login_required
@require_GET
def sim_results_api(request: HttpRequest, pk: int) -> JsonResponse:
    """
    Returns the *latest* results for a scenario as JSON.
    """
    scenario = get_object_or_404(Scenario, pk=pk, owner=request.user)
    latest = scenario.runs.order_by("-created_at", "-id").first()
    if not latest:
        return JsonResponse({"ok": False, "error": "No run yet"}, status=404)
    return JsonResponse(
        {
            "ok": True,
            "scenario_id": scenario.pk,
            "scenario_name": scenario.name,
            "created_at": latest.created_at.isoformat(),
            "data": _get_results_json(latest),
        }
    )


@login_required
@require_GET
def sim_compare(request: HttpRequest) -> HttpResponse:
    """
    Compare multiple scenarios side-by-side.
    - Accepts multiple ?id= query params (e.g. /simulator/compare/?id=1&id=2&id=3)
      and/or a single comma-separated ?ids=1,2,3
    - Returns HTML by default, JSON if requested/accepted.
    """
    ids: List[int] = _parse_ids(request, cap=8)

    if not ids:
        if _wants_json(request):
            return JsonResponse(
                {"ok": False, "error": "Provide at least one ?id= (or ?ids=1,2,3) in the query string"},
                status=400,
            )
        return HttpResponseBadRequest("Provide ?id=1&id=2 (or ?ids=1,2,3) to compare")

    # Only fetch scenarios owned by this user; keep requested order
    scenarios_qs = Scenario.objects.filter(owner=request.user, pk__in=ids)
    scenarios_map: Dict[int, Scenario] = {s.pk: s for s in scenarios_qs}
    ordered: List[Scenario] = [scenarios_map[i] for i in ids if i in scenarios_map]

    if not ordered:
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": "No matching scenarios found"}, status=404)
        return HttpResponseBadRequest("No matching scenarios found")

    payload: List[Dict[str, Any]] = []
    for s in ordered:
        data = _scenario_payload(s)
        res = run_deterministic(data)
        payload.append(
            {
                "scenario_id": s.id,
                "scenario_name": s.name,
                "results": res,  # contains 'series' and 'kpis'
            }
        )

    if _wants_json(request):
        return JsonResponse({"ok": True, "items": payload}, status=200)

    return render(request, "simulator/compare.html", {"payload": payload})


@login_required
def business_simulator(request: HttpRequest) -> HttpResponse:
    """
    Business simulator for managers - uses real business data as snapshot
    + allows scenario modeling with simple inputs.

    Only accessible to managers of an active business.
    """
    # Get active business
    business = getattr(request, "business", None) or getattr(request, "active_business", None)
    if not business:
        messages.error(request, "No active business selected")
        return redirect("dashboard:home")

    # Check if user is manager
    try:
        from core.decorators import _is_manager

        if not _is_manager(request.user, request):
            messages.error(request, "Manager access required")
            return redirect("dashboard:home")
    except Exception:
        # Fallback permission check
        if not (request.user.is_staff or request.user.is_superuser):
            try:
                from tenants.models import Membership

                is_manager = Membership.objects.filter(
                    user=request.user, business=business, role="MANAGER", status="ACTIVE"
                ).exists()
                if not is_manager:
                    messages.error(request, "Manager access required")
                    return redirect("dashboard:home")
            except Exception:
                messages.error(request, "Manager access required")
                return redirect("dashboard:home")

    context = _business_baseline(business)
    return render(request, "simulator/business_simulator.html", context)


def _business_baseline(business) -> dict:
    """
    Last 30 days of real figures for any vertical, split the way the simulator
    needs them: sales, cost of the goods sold, and running costs (rent, wages...).
    """
    import json

    today = timezone.localdate()
    start = today - timedelta(days=29)
    from tenants.services.engine import analytics_kind
    kind = analytics_kind(business)
    kind = str(getattr(kind, "value", kind)).lower()

    revenue = cogs = running = Decimal("0")
    sales_count = 0
    source = "sales"
    try:
        from inventory.analytics.registry import get_adapter

        k = get_adapter(kind, business).kpis(business, start, today)
        revenue = Decimal(str(k.get("revenue") or 0))
        running = Decimal(str(k.get("costs") or 0))
        profit = Decimal(str(k.get("profit") or 0))
        cogs = max(Decimal("0"), revenue - profit - running)
        sales_count = int(k.get("total_sales") or 0)
    except Exception:
        source = "none"

    if running == 0:
        try:
            from wallet.services_costs import period_cost_total

            running = Decimal(str(period_cost_total(business, start, today) or 0))
        except Exception:
            pass

    monthly_costs = []
    try:
        from wallet.services_costs import monthly_costs_qs, recurring_stop

        for c in monthly_costs_qs(business):
            stop = recurring_stop(c)
            if stop and stop < today:
                continue
            amt = abs(c.amount or 0)
            if amt <= Decimal("0.01"):
                continue
            monthly_costs.append({"name": (c.meta or {}).get("cost_name") or c.note or "Monthly cost",
                                  "amount": float(amt)})
    except Exception:
        pass

    has_data = revenue > 0
    try:
        from circuitcity.accounts.services.settings_hub import THEMES, DEFAULT_THEME

        accent, gradient, icon, _ = THEMES.get(kind, DEFAULT_THEME)
    except Exception:
        accent, gradient, icon = "#2563eb", "linear-gradient(135deg,#3b82f6,#1d4ed8)", "bi-cpu"

    baseline = {
        "revenue": float(revenue), "cogs": float(cogs), "running": float(running),
        "sales": sales_count, "has_data": has_data,
    }
    gross = revenue - cogs
    return {
        "business": business,
        "baseline": baseline,
        "baseline_json": json.dumps(baseline),
        "snapshot": {  # kept for older includes
            "revenue": float(revenue), "costs": float(cogs + running), "profit": float(gross - running),
            "sales_count": sales_count, "avg_sale": float(revenue / sales_count) if sales_count else 0.0,
        },
        "gross_margin_pct": float(gross / revenue * 100) if revenue else 0.0,
        "net_profit": float(gross - running),
        "monthly_costs": monthly_costs,
        "monthly_costs_total": sum(c["amount"] for c in monthly_costs),
        "period_label": f"{start:%d %b} – {today:%d %b %Y}",
        "accent": accent, "gradient": gradient, "icon": icon, "source": source,
    }

