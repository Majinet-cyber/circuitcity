# inventory/verticals/mixed_retail.py
"""
Mixed Retail vertical — views.

Supports businesses selling multiple product types:
  clothing + electronics + furniture + appliances + cosmetics + groceries, etc.

Hierarchy: Department → Category → Product → Sale
"""
from __future__ import annotations

import logging

import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from assetlib.registry import matched_product_url
from inventory.helpers import get_active_business
from inventory.mixed_retail_seed import (
    get_categories_for_department,
    get_departments_for_business,
    get_product_templates_for_department,
)
from inventory.models_mixed_retail import (
    RetailBusinessDepartment,
    RetailCategory,
    RetailDepartment,
    RetailExpense,
    RetailPaymentMethod,
    RetailProduct,
    RetailSale,
)
from tenants.utils import require_business

_DEC = DecimalField(max_digits=16, decimal_places=2)
_ZERO = Decimal("0.00")


def _ensure_departments(business) -> None:
    """First visit only: create this business's department rows (all off, except
    what its own identity implies, e.g. Hardware). Never changes existing rows."""
    try:
        from inventory.models_mixed_retail import RetailBusinessDepartment
        from inventory.mixed_retail_seed import ensure_mixed_retail_defaults

        if business is not None and not RetailBusinessDepartment.objects.filter(business=business).exists():
            ensure_mixed_retail_defaults(business)
    except Exception:
        logging.getLogger(__name__).exception("mixed retail: department setup failed for business %s", getattr(business, "pk", None))


def _coalesce(qs, field: str) -> Decimal:
    val = qs.aggregate(total=Coalesce(Sum(field), Value(0), output_field=_DEC))["total"]
    return Decimal(str(val or 0))


def _dept_and_cat(business, dept_id, cat_id):
    scope = Q(business__isnull=True) | Q(business=business)
    department = RetailDepartment.objects.filter(scope, pk=dept_id).first() if dept_id else None
    category = RetailCategory.objects.filter(scope, pk=cat_id).first() if cat_id else None
    if (dept_id and department is None) or (cat_id and (category is None or category.department != department)):
        raise ValueError("Choose a department and category from your own list.")
    return department, category


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@login_required
@require_business
def dashboard(request):
    business = get_active_business(request)
    _ensure_departments(business)
    today = timezone.localdate()
    month_start = today.replace(day=1)
    week_start = today - timedelta(days=today.weekday())

    live_qs = RetailSale.objects.filter(business=business, is_rolled_back=False)

    # Today's metrics
    today_qs = live_qs.filter(sold_at__date=today)
    today_sales = _coalesce(today_qs, "total_amount")
    today_profit = _coalesce(today_qs.filter(cost_price_snapshot__gt=0), "profit")  # unknown cost is not zero cost
    # One mixed basket is one sale. Historic lines without a receipt stand alone.
    counts = today_qs.aggregate(
        receipts=Count("receipt_ref", distinct=True, filter=~Q(receipt_ref="")),
        legacy=Count("pk", filter=Q(receipt_ref="")),
    )
    today_count = counts["receipts"] + counts["legacy"]

    # Month metrics
    month_qs = live_qs.filter(sold_at__date__gte=month_start)
    month_sales = _coalesce(month_qs, "total_amount")
    month_profit = _coalesce(month_qs.filter(cost_price_snapshot__gt=0), "profit")

    # Stock health
    products_qs = RetailProduct.objects.filter(business=business, is_active=True)
    total_products = products_qs.count()
    physical = products_qs.exclude(unit="service")
    low_stock_items = physical.filter(
        stock_quantity__gt=0,
        stock_quantity__lte=F("reorder_level"),
    )
    low_stock_count = low_stock_items.count()
    out_of_stock_count = physical.filter(stock_quantity__lte=0).count()

    # Stock value
    stock_value = Decimal(str(
        products_qs.aggregate(
            val=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F("cost_price") * F("stock_quantity"),
                        output_field=_DEC,
                    )
                ),
                Value(0),
                output_field=_DEC,
            )
        )["val"] or 0
    ))

    # Top 5 products today
    top_products = (
        today_qs.values("product__name", "product__department__name")
        .annotate(
            total_revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
            total_qty=Coalesce(Sum("quantity"), Value(0), output_field=_DEC),
        )
        .order_by("-total_revenue")[:5]
    )

    # Sales by payment method today
    payment_mix = (
        today_qs.values("payment_method")
        .annotate(total=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC))
        .order_by("-total")
    )

    # Department performance (month)
    dept_perf = (
        month_qs.values("product__department__name")
        .annotate(
            revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
            profit=Coalesce(Sum("profit", filter=Q(cost_price_snapshot__gt=0)), Value(0), output_field=_DEC),
        )
        .order_by("-revenue")[:6]
    )

    # Gamification badges
    badges = _compute_badges(business, today, week_start, products_qs, live_qs)

    # Departments for quick navigation
    departments = get_departments_for_business(business)

    # Insights
    insights = _generate_insights(
        business=business,
        today_profit=today_profit,
        today_sales=today_sales,
        low_stock_count=low_stock_count,
        out_of_stock_count=out_of_stock_count,
        month_profit=month_profit,
        month_sales=month_sales,
    )

    ctx = {
        "business": business,
        "active_tab": "dashboard",
        "today": today,
        # Today
        "today_sales": today_sales,
        "today_profit": today_profit,
        "today_count": today_count,
        # Month
        "month_sales": month_sales,
        "month_profit": month_profit,
        # Stock
        "total_products": total_products,
        "stocked_products": physical.count(),
        "low_stock_count": low_stock_count,
        "out_of_stock_count": out_of_stock_count,
        "stock_value": stock_value,
        # Lists
        "top_products": list(top_products),
        "payment_mix": list(payment_mix),
        "dept_perf": list(dept_perf),
        "departments": departments,
        "badges": badges,
        "insights": insights,
    }
    ctx.update(_store_extras(request, business, today, products_qs, live_qs, month_qs, departments,
                             month_sales, month_profit))
    from inventory.services import store_dashboard

    ctx["p"] = store_dashboard.summary(business, request.GET.get("period", "today"), today=today)
    return render(request, "verticals/mixed_retail/dashboard.html", ctx)


def _store_extras(request, business, today, products_qs, live_qs, month_qs, departments,
                  month_sales, month_profit) -> dict:
    """Shop-shaped blocks for the dashboard, built only from this store's own records.

    The store is "customised by what it sells": the department mix comes from the
    departments that actually hold products or made sales, so a phone shop sees
    Electronics first and a grocer sees Groceries first.
    """
    import logging

    from inventory.services.dashboard_game import game_summary
    from tenants.utils_roles import is_manager

    from inventory.services.store_display import payment_mix

    since_30 = today - timedelta(days=29)

    # Department mix: stock held and this month's takings per department.
    stock_by_dept = {
        row["department_id"]: row for row in products_qs.values("department_id").annotate(
            n=Count("id"),
            serials=Sum("stock_quantity", filter=Q(track_serials=True)),
            variants=Count("id", filter=~Q(size="") | ~Q(color="")),
            services=Count("id", filter=Q(unit="service")),
            value=Coalesce(Sum(ExpressionWrapper(F("cost_price") * F("stock_quantity"), output_field=_DEC)),
                           Value(0), output_field=_DEC),
        )
    }
    sales_by_dept = {
        row["product__department_id"]: row for row in month_qs.values("product__department_id").annotate(
            revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
            profit=Coalesce(Sum("profit"), Value(0), output_field=_DEC),
        )
    }
    dept_meta = {d.pk: d for d in departments}
    missing = [k for k in set(stock_by_dept) | set(sales_by_dept) if k and k not in dept_meta]
    if missing:
        dept_meta.update({d.pk: d for d in RetailDepartment.objects.filter(pk__in=missing)})
    shop_mix = []
    for key in set(stock_by_dept) | set(sales_by_dept):
        dept = dept_meta.get(key)
        stock = stock_by_dept.get(key, {})
        sold = sales_by_dept.get(key, {})
        shop_mix.append({
            "id": key,
            "name": dept.name if dept else "Unclassified",
            "icon": (dept.icon if dept and dept.icon else "bi-bag"),
            "products": stock.get("n", 0),
            "serials": stock.get("serials"),
            "variants": stock.get("variants", 0),
            "services": stock.get("services", 0),
            "stock_value": stock.get("value", Decimal("0")),
            "revenue": sold.get("revenue", Decimal("0")),
            "profit": sold.get("profit", Decimal("0")),
        })
    shop_mix.sort(key=lambda r: (-r["revenue"], -r["stock_value"], r["name"]))
    # Show the shop's own departments even before the first sale, with no fabricated totals.
    ordered = {row["id"]: dept_meta[row["id"]] for row in shop_mix if row["id"] in dept_meta}
    ordered.update({d.pk: d for d in departments})
    week_start = today - timedelta(days=6)
    totals = dict(live_qs.filter(sold_at__date__range=(week_start, today)).annotate(
        day=TruncDate("sold_at")).values("day").annotate(total=Sum("total_amount")).order_by().values_list("day", "total"))
    peak = max(totals.values(), default=0)
    week = []
    for i in range(7):
        day = week_start + timedelta(days=i)
        value = totals.get(day, Decimal("0"))
        week.append({"day": day, "total": value, "height": round(100 * value / peak) if peak else 0})

    for row in shop_mix:
        row["share"] = int(round(float(row["revenue"] / month_sales * 100))) if month_sales else 0
        row["margin"] = int(round(float(row["profit"] / row["revenue"] * 100))) if row["revenue"] else None

    # Restock list: the actual items, lowest first.
    restock = list(products_qs.exclude(unit="service").filter(stock_quantity__lte=F("reorder_level"))
                   .select_related("department").order_by("stock_quantity", "name")[:8])

    # Slow movers: stock on the shelf with no sale in 30 days (money tied up).
    sold_recently = live_qs.filter(sold_at__date__gte=since_30).values("product_id")
    slow_qs = (products_qs.filter(stock_quantity__gt=0).exclude(pk__in=sold_recently)
               .annotate(value=ExpressionWrapper(F("cost_price") * F("stock_quantity"), output_field=_DEC)))
    slow_value = slow_qs.aggregate(v=Coalesce(Sum("value"), Value(0), output_field=_DEC))["v"] or Decimal("0")
    slow_movers = list(slow_qs.order_by("-value")[:5]) if live_qs.exists() else []

    # Best sellers this month.
    top_month = list(month_qs.values("product__name", "product__department__name").annotate(
        revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
        qty=Coalesce(Sum("quantity"), Value(0), output_field=_DEC),
        profit=Coalesce(Sum("profit"), Value(0), output_field=_DEC),
    ).order_by("-revenue")[:5])

    has_stock_in = (products_qs.filter(stock_quantity__gt=0).exists()
                    or (products_qs.exists() and not products_qs.exclude(unit="service").exists()))
    setup_steps = [
        {"label": "Choose the departments you sell in", "done": bool(departments),
         "url": "mixed_retail:departments"},
        {"label": "Add your first product", "done": products_qs.exists(), "url": "mixed_retail:product_add"},
        {"label": "Stock in what is on your shelves", "done": has_stock_in, "url": "mixed_retail:stock_in"},
        {"label": "Record your first sale", "done": live_qs.exists(), "url": "mixed_retail:sell"},
    ]

    manager = is_manager(request.user, business)
    try:
        game = game_summary(business=business, vertical="mixed_retail",
                            agent=None if manager else request.user, with_leaderboard=manager)
    except Exception:  # the game panel must never break the dashboard
        logging.getLogger(__name__).exception("general store game summary failed")
        game = None

    return {
        "shop_mix": shop_mix[:8],
        "featured_departments": list(ordered.values())[:3],
        "other_department_count": max(len(ordered) - 3, 0),
        "store_week": week,
        "week_total": sum(totals.values(), Decimal("0")),
        "restock": restock,
        "slow_movers": slow_movers,
        "slow_value": slow_value,
        "top_month": top_month,
        "month_margin": int(round(float(month_profit / month_sales * 100))) if month_sales else None,
        "payment_mix_labeled": payment_mix(business, month_qs, month_sales),
        "setup_steps": setup_steps,
        "setup_done": sum(1 for s in setup_steps if s["done"]),
        "game": game,
        "game_accent": "#c2410c",
        "IS_MANAGER": manager,
    }


def _compute_badges(business, today, week_start, products_qs, live_qs) -> list[dict]:
    """Compute gamification badges for the mixed retail dashboard."""
    badges = []
    week_qs = live_qs.filter(sold_at__date__gte=week_start)

    # Stock Master: no out-of-stock this week (i.e. all active products have qty > 0)
    if products_qs.filter(stock_quantity__lte=0).count() == 0 and products_qs.exists():
        badges.append({
            "name": "Stock Master",
            "icon": "bi-archive-fill",
            "color": "success",
            "description": "Every product is in stock",
        })

    # Profit Hunter: gross margin > 20% today
    today_qs = live_qs.filter(sold_at__date=today)
    today_revenue = _coalesce(today_qs, "total_amount")
    today_profit_val = _coalesce(today_qs, "profit")
    if today_revenue > 0:
        margin = float(today_profit_val / today_revenue * 100)
        if margin >= 20:
            badges.append({
                "name": "Profit Hunter",
                "icon": "bi-graph-up-arrow",
                "color": "warning",
                "description": f"{margin:.0f}% gross margin today",
            })

    # Cash Discipline: less than 20% credit sales today
    credit_sales = _coalesce(today_qs.filter(payment_method="credit"), "total_amount")
    if today_revenue > 0:
        credit_pct = float(credit_sales / today_revenue * 100)
        if credit_pct < 20:
            badges.append({
                "name": "Cash Discipline",
                "icon": "bi-cash-stack",
                "color": "info",
                "description": f"Only {credit_pct:.0f}% credit sales today",
            })

    # Restock Genius: someone restocked this week (stock_quantity increased)
    # We approximate this by checking if any sales happened at all this week
    if week_qs.count() >= 5:
        badges.append({
            "name": "Active Seller",
            "icon": "bi-lightning-charge-fill",
            "color": "primary",
            "description": f"{week_qs.count()} sales this week",
        })

    return badges


def _generate_insights(
    business, today_profit, today_sales, low_stock_count, out_of_stock_count,
    month_profit, month_sales,
) -> list[str]:
    insights = []
    if low_stock_count:
        insights.append("1 product is running low." if low_stock_count == 1 else f"{low_stock_count} products are running low.")
    if out_of_stock_count:
        insights.append("1 product is out of stock." if out_of_stock_count == 1 else f"{out_of_stock_count} products are out of stock.")
    if today_sales > 0 and today_profit > 0:
        margin = float(today_profit / today_sales * 100)
        if margin < 10:
            insights.append(f"Today's margin is low ({margin:.0f}%). Review pricing or reduce costs")
    if month_sales == 0:
        insights.append("No sales recorded this month yet. Start selling to see your performance.")
    return insights


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------

@login_required
@require_business
def products_list(request):
    business = get_active_business(request)

    dept_id = request.GET.get("dept")
    cat_id = request.GET.get("cat")
    search = request.GET.get("q", "").strip()

    qs = RetailProduct.objects.filter(business=business, is_active=True).select_related(
        "department", "category"
    )

    if dept_id:
        qs = qs.filter(department_id=dept_id)
    if cat_id:
        qs = qs.filter(category_id=cat_id)
    if search:
        qs = qs.filter(
            Q(name__icontains=search)
            | Q(sku__icontains=search)
            | Q(brand__icontains=search)
        )

    low_stock_ids = set(
        RetailProduct.objects.filter(
            business=business, is_active=True, stock_quantity__gt=0,
            stock_quantity__lte=F("reorder_level"),
        ).values_list("id", flat=True)
    )

    departments = get_departments_for_business(business)
    selected_dept = None
    categories = []
    if dept_id:
        selected_dept = next((d for d in departments if str(d.pk) == dept_id), None)
        if selected_dept:
            categories = get_categories_for_department(selected_dept, business)

    ctx = {
        "business": business,
        "active_tab": "products",
        "products": qs.order_by("department__sort_order", "category__sort_order", "name"),
        "departments": departments,
        "selected_dept": selected_dept,
        "categories": categories,
        "search": search,
        "low_stock_ids": low_stock_ids,
        "dept_id": dept_id,
        "cat_id": cat_id,
        "total_count": qs.count(),
    }
    return render(request, "verticals/mixed_retail/products_list.html", ctx)


@login_required
@require_business
def product_add(request):
    business = get_active_business(request)
    _ensure_departments(business)

    departments = get_departments_for_business(business)

    if request.method == "POST":
        try:
            name = request.POST.get("name", "").strip()
            if not name:
                messages.error(request, "Product name is required.")
                return redirect("mixed_retail:product_add")

            dept_id = request.POST.get("department_id") or None
            cat_id = request.POST.get("category_id") or None
            department, category = _dept_and_cat(business, dept_id, cat_id)
            track_serials = request.POST.get("track_serials") in ("1", "on", "true")
            if track_serials:  # check serials before anything is saved
                from inventory.models_mixed_retail import RetailSerialUnit
                from inventory.services.mixed_retail import parse_serials

                wanted = parse_serials(request.POST.get("serials", "") or "\n".join(
                    x for x in (request.POST.get("imei", "").strip(), request.POST.get("serial_number", "").strip()) if x))
                clash = list(RetailSerialUnit.objects.filter(business=business, serial__in=wanted)
                             .values_list("serial", flat=True))
                if clash:
                    raise ValueError(f"Already recorded: {', '.join(clash[:5])}")

            product = RetailProduct.objects.create(
                business=business,
                name=name,
                department=department,
                category=category,
                sku=request.POST.get("sku", "").strip(),
                brand=request.POST.get("brand", "").strip(),
                model_number=request.POST.get("model_number", "").strip(),
                cost_price=Decimal(request.POST.get("cost_price", "0").replace(",", "") or "0"),
                selling_price=Decimal(request.POST.get("selling_price", "0").replace(",", "") or "0"),
                stock_quantity=Decimal("0") if track_serials else Decimal(request.POST.get("stock_quantity", "0").replace(",", "") or "0"),
                track_serials=track_serials,
                reorder_level=Decimal(request.POST.get("reorder_level", "5").replace(",", "") or "5"),
                unit=request.POST.get("unit", "pcs"),
                # Optional attributes
                size=request.POST.get("size", "").strip(),
                color=request.POST.get("color", "").strip(),
                material=request.POST.get("material", "").strip(),
                condition=request.POST.get("condition", "new"),
                serial_number=request.POST.get("serial_number", "").strip(),
                imei=request.POST.get("imei", "").strip(),
                warranty_months=int(request.POST.get("warranty_months") or 0) or None,
                supplier_name=request.POST.get("supplier_name", "").strip(),
                notes=request.POST.get("notes", "").strip(),
                created_by=request.user,
            )
            if track_serials:
                from inventory.services import mixed_retail as svc

                initial = request.POST.get("serials", "") or "\n".join(
                    x for x in (product.imei, product.serial_number) if x)
                if initial.strip():
                    svc.receive_stock(business=business, product_id=product.pk, serials=initial,
                                      unit_cost=product.cost_price, user=request.user)
            messages.success(request, f"Product '{product.name}' added successfully.")
            return redirect("mixed_retail:products")
        except Exception as exc:
            messages.error(request, f"Error adding product: {exc}")

    # Shared catalog on (flag or pilot): Pick item -> Set prices -> Done.
    from inventory.verticals import mixed_retail_pick

    if mixed_retail_pick.enabled(business) and request.GET.get("classic") != "1":
        return mixed_retail_pick.render_page(request, business)

    # Pre-fill department if provided in URL
    preselect_dept_id = request.GET.get("dept")
    preselect_dept = None
    preselect_cats = []
    preselect_templates = []
    if preselect_dept_id:
        try:
            preselect_dept = next(d for d in departments if str(d.pk) == preselect_dept_id)
            preselect_cats = get_categories_for_department(preselect_dept, business)
            preselect_templates = get_product_templates_for_department(preselect_dept)
        except StopIteration:
            pass

    # Departments with no enabled depts → offer them inline (no trip to settings)
    no_departments = not departments
    enabled_ids = {d.pk for d in departments}
    available_departments = [d for d in RetailDepartment.objects.filter(business__isnull=True, is_seeded=True)
                             .order_by("sort_order", "name") if d.pk not in enabled_ids]

    ctx = {
        "business": business,
        "active_tab": "products",
        "departments": departments,
        "preselect_dept": preselect_dept,
        "preselect_cats": preselect_cats,
        "preselect_templates": preselect_templates,
        "template_choices": _template_choices(preselect_dept, preselect_templates),
        "unit_choices": RetailProduct.UNIT_CHOICES,
        "condition_choices": RetailProduct.CONDITION_CHOICES,
        "no_departments": no_departments,
        "available_departments": available_departments,
        "catalog_dept_map": __import__("json").dumps(CATALOG_TO_RETAIL_DEPT),
    }
    return render(request, "verticals/mixed_retail/product_add.html", ctx)


@login_required
@require_business
def product_edit(request, product_id):
    business = get_active_business(request)
    product = get_object_or_404(RetailProduct, pk=product_id, business=business)

    departments = get_departments_for_business(business)
    categories = (
        get_categories_for_department(product.department, business)
        if product.department else []
    )

    if request.method == "POST":
        try:
            dept_id = request.POST.get("department_id") or None
            cat_id = request.POST.get("category_id") or None
            product.name = request.POST.get("name", product.name).strip()
            product.department, product.category = _dept_and_cat(business, dept_id, cat_id)
            product.sku = request.POST.get("sku", product.sku).strip()
            product.brand = request.POST.get("brand", product.brand).strip()
            product.cost_price = Decimal(request.POST.get("cost_price", str(product.cost_price)).replace(",", ""))
            product.selling_price = Decimal(request.POST.get("selling_price", str(product.selling_price)).replace(",", ""))
            if not product.track_serials:  # serial stock = serials in stock, never typed
                product.stock_quantity = Decimal(request.POST.get("stock_quantity", str(product.stock_quantity)).replace(",", ""))
            product.reorder_level = Decimal(request.POST.get("reorder_level", str(product.reorder_level)).replace(",", ""))
            product.unit = request.POST.get("unit", product.unit)
            product.size = request.POST.get("size", product.size).strip()
            product.color = request.POST.get("color", product.color).strip()
            product.material = request.POST.get("material", product.material).strip()
            product.condition = request.POST.get("condition", product.condition)
            product.serial_number = request.POST.get("serial_number", product.serial_number).strip()
            product.imei = request.POST.get("imei", product.imei).strip()
            wm = request.POST.get("warranty_months", "")
            product.warranty_months = int(wm) if wm.strip() else None
            product.supplier_name = request.POST.get("supplier_name", product.supplier_name).strip()
            product.notes = request.POST.get("notes", product.notes).strip()
            product.save()
            messages.success(request, f"'{product.name}' updated.")
            return redirect("mixed_retail:products")
        except Exception as exc:
            messages.error(request, f"Error: {exc}")

    ctx = {
        "business": business,
        "product": product,
        "active_tab": "products",
        "departments": departments,
        "categories": categories,
        "unit_choices": RetailProduct.UNIT_CHOICES,
        "condition_choices": RetailProduct.CONDITION_CHOICES,
    }
    return render(request, "verticals/mixed_retail/product_edit.html", ctx)


# ---------------------------------------------------------------------------
# Stock In
# ---------------------------------------------------------------------------

@login_required
@require_business
def stock_in(request):
    """Record a stock-in (restock) for a product."""
    business = get_active_business(request)

    if request.method == "POST":
        from django.core.exceptions import ValidationError
        from inventory.services import mixed_retail as svc

        try:
            res = svc.receive_stock(
                business=business, product_id=request.POST.get("product_id"),
                quantity=request.POST.get("quantity"), unit_cost=request.POST.get("new_cost_price", "").strip(),
                serials=request.POST.get("serials", ""), user=request.user,
            )
            p = res["product"]
            messages.success(request, f"Restocked {res['added'].normalize():f} x {p.name}. "
                                      f"Stock now {p.stock_quantity.normalize():f}; average cost MWK {p.cost_price:,.0f}.")
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
        return redirect("mixed_retail:stock_in")

    products = RetailProduct.objects.filter(
        business=business, is_active=True
    ).select_related("department", "category").order_by("department__sort_order", "name")

    ctx = {
        "business": business,
        "active_tab": "stock_in",
        "products": products,
        # ?product=<id> preselects a product (e.g. straight after Add product); own products only.
        "preselect_id": int(request.GET["product"]) if (request.GET.get("product") or "").isdigit() else None,
    }
    return render(request, "verticals/mixed_retail/stock_in.html", ctx)


# ---------------------------------------------------------------------------
# Sell
# ---------------------------------------------------------------------------

@login_required
@require_business
def sell(request):
    """Till: mixed cart (quantity + serial items), one receipt, one payment split."""
    from django.core.exceptions import ValidationError
    from inventory.services import mixed_retail as svc

    business = get_active_business(request)

    if request.method == "POST":
        import json

        try:
            raw_lines = json.loads(request.POST.get("lines") or "[]")
        except ValueError:
            raw_lines = []
        if not raw_lines:  # classic form fields (older clients / tests)
            ids = request.POST.getlist("product_id")
            qtys = request.POST.getlist("quantity")
            prices = request.POST.getlist("unit_price")
            raw_lines = [{"product_id": pid, "quantity": q, "unit_price": (prices[i] if i < len(prices) else "")}
                         for i, (pid, q) in enumerate(zip(ids, qtys))]
        payments = None
        if request.POST.get("split") == "1":
            payments = {m: request.POST.get(k, "") for k, m in {
                "pay_cash": "cash", "pay_bank": "bank", "pay_airtel": "airtel_money", "pay_mpamba": "mpamba",
                "pay_credit": "credit"}.items()}
        pm = request.POST.get("payment_method", "cash")
        amount_paid = request.POST.get("amount_paid", "").replace(",", "").strip()
        if pm == "credit" and amount_paid and not payments:
            payments = {"cash": amount_paid, "credit": "rest"}  # deposit now, rest on credit
        due = None
        if request.POST.get("credit_due_date"):
            from datetime import date as dt_date
            try:
                due = dt_date.fromisoformat(request.POST["credit_due_date"])
            except ValueError:
                due = None
        try:
            result = svc.sell(
                business=business, user=request.user, lines=raw_lines, payments=payments, payment_method=pm,
                customer_name=request.POST.get("customer_name", "").strip(),
                customer_phone=request.POST.get("customer_phone", "").strip(),
                receipt_ref=request.POST.get("receipt_ref", ""), notes=request.POST.get("notes", "").strip(),
                credit_due_date=due,
            )
            if result["duplicate"]:
                messages.info(request, f"Sale {result['receipt_ref']} was already recorded.")
            else:
                extra = f" MWK {result['credit']:,.0f} on credit." if result["credit"] else ""
                messages.success(request, f"Sale recorded: MWK {result['total']:,.0f}. Receipt {result['receipt_ref']}.{extra}")
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
        return redirect("mixed_retail:sell")

    products = list(RetailProduct.objects.filter(
        business=business, is_active=True, stock_quantity__gt=0
    ).select_related("department", "category").order_by("name"))
    serials = svc.available_serials(business, [p.pk for p in products if p.track_serials])
    product_data = [{
        "id": p.pk, "name": p.name, "brand": p.brand, "sku": p.sku, "unit": p.unit,
        "unit_label": p.get_unit_display(), "price": str(p.selling_price), "stock": f"{p.stock_quantity.normalize():f}",
        "picture": matched_product_url(p.name, p.brand),
        "dept": p.department.name if p.department else "", "cat": p.category.name if p.category else "",
        "whole": p.unit in svc.WHOLE_UNITS, "serials": serials.get(p.pk, []) if p.track_serials else None,
    } for p in products]
    total_products = RetailProduct.objects.filter(business=business, is_active=True).count()

    ctx = {
        "business": business,
        "active_tab": "sell",
        "product_data": product_data,
        "payment_methods": [c for c in RetailPaymentMethod.choices if c[0] != "other"],
        "today": timezone.localdate(),
        "receipt_ref": uuid.uuid4().hex[:10].upper(),
        "has_any_products": total_products > 0,
        "has_stocked_products": bool(products),
    }
    return render(request, "verticals/mixed_retail/sell.html", ctx)


@login_required
@require_business
@require_POST
def reverse_sale(request, receipt_ref):
    """Manager reverses a whole receipt: stock, serials and payments restored."""
    from django.core.exceptions import ValidationError
    from inventory.services import mixed_retail as svc

    business = get_active_business(request)
    if not _is_manager(request, business):
        messages.error(request, "Only managers can reverse sales.")
        return redirect("mixed_retail:sales")
    try:
        svc.reverse_sale(business=business, receipt_ref=receipt_ref, user=request.user,
                         reason=request.POST.get("reason", "Reversed"))
        messages.success(request, f"Sale {receipt_ref} reversed; stock returned.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    return redirect("mixed_retail:sales")


def _is_manager(request, business) -> bool:
    from core.context import _extract_roles_for

    try:
        return bool(request.user.is_superuser or _extract_roles_for(request.user, business).is_manager)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Sales History
# ---------------------------------------------------------------------------

@login_required
@require_business
def sales_history(request):
    business = get_active_business(request)
    today = timezone.localdate()
    date_from_str = request.GET.get("from", str(today - timedelta(days=30)))
    date_to_str = request.GET.get("to", str(today))

    try:
        from datetime import date as dt_date
        date_from = dt_date.fromisoformat(date_from_str)
        date_to = dt_date.fromisoformat(date_to_str)
    except ValueError:
        date_from = today - timedelta(days=30)
        date_to = today

    qs = RetailSale.objects.filter(
        business=business,
        is_rolled_back=False,
        sold_at__date__gte=date_from,
        sold_at__date__lte=date_to,
    ).select_related("product", "product__department", "product__category", "created_by")

    total_revenue = _coalesce(qs, "total_amount")
    total_profit = _coalesce(qs, "profit")

    from inventory.services.store_display import show_receipt_methods

    sales = list(qs.order_by("-sold_at")[:200])
    show_receipt_methods(business, sales)
    ctx = {
        "business": business,
        "active_tab": "sales",
        "sales": sales,
        "total_revenue": total_revenue,
        "total_profit": total_profit,
        "count": qs.count(),
        "date_from": date_from,
        "date_to": date_to,
        "can_reverse": _is_manager(request, business),
    }
    return render(request, "verticals/mixed_retail/sales_history.html", ctx)


# ---------------------------------------------------------------------------
# Expenses
# ---------------------------------------------------------------------------

@login_required
@require_business
def expenses(request):
    business = get_active_business(request)

    if request.method == "POST":
        try:
            expense_date_str = request.POST.get("expense_date", "").strip()
            RetailExpense.objects.create(
                business=business,
                description=request.POST.get("description", "").strip(),
                amount=Decimal(request.POST.get("amount", "0").replace(",", "")),
                category=request.POST.get("category", "other"),
                expense_date=expense_date_str or timezone.localdate(),
                notes=request.POST.get("notes", "").strip(),
                created_by=request.user,
            )
            messages.success(request, "Expense recorded.")
            return redirect("mixed_retail:expenses")
        except Exception as exc:
            messages.error(request, f"Error: {exc}")

    expense_qs = RetailExpense.objects.filter(business=business)
    total_expenses = _coalesce(expense_qs, "amount")
    expense_list = expense_qs.order_by("-expense_date")[:100]

    ctx = {
        "business": business,
        "active_tab": "expenses",
        "expenses": expense_list,
        "total_expenses": total_expenses,
        "category_choices": RetailExpense.CATEGORY_CHOICES,
        "today": timezone.localdate(),
    }
    return render(request, "verticals/mixed_retail/expenses.html", ctx)


# ---------------------------------------------------------------------------
# API: Product lookup for sell page
# ---------------------------------------------------------------------------

@login_required
@require_business
def api_product_lookup(request):
    business = get_active_business(request)
    q = request.GET.get("q", "").strip()

    if not q or len(q) < 2:
        return JsonResponse({"results": []})

    qs = RetailProduct.objects.filter(
        business=business,
        is_active=True,
    ).filter(
        Q(name__icontains=q)
        | Q(sku__icontains=q)
        | Q(brand__icontains=q)
    ).select_related("department", "category")[:20]

    results = [
        {
            "id": p.id,
            "name": p.name,
            "sku": p.sku,
            "brand": p.brand,
            "department": p.department.name if p.department else "",
            "category": p.category.name if p.category else "",
            "selling_price": str(p.selling_price),
            "cost_price": str(p.cost_price),
            "stock_quantity": str(p.stock_quantity),
            "unit": p.unit,
            "is_low_stock": p.is_low_stock,
            "is_out_of_stock": p.is_out_of_stock,
        }
        for p in qs
    ]
    return JsonResponse({"results": results})


# ---------------------------------------------------------------------------
# API: Categories for a department
# ---------------------------------------------------------------------------

@login_required
@require_business
def api_categories(request):
    business = get_active_business(request)
    dept_id = request.GET.get("dept_id")

    if not dept_id:
        return JsonResponse({"categories": []})

    from django.db.models import Q as DQ
    cats = RetailCategory.objects.filter(
        DQ(department__business=None) | DQ(department__business=business),
        department_id=dept_id,
        is_enabled=True,
    ).filter(DQ(business=None) | DQ(business=business)).order_by("sort_order", "name")

    return JsonResponse({
        "categories": [
            {"id": c.id, "name": c.name}
            for c in cats
        ]
    })


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

@login_required
@require_business
def reports(request):
    """Mixed Retail reports and analytics overview."""
    business = get_active_business(request)
    today = timezone.localdate()
    month_start = today.replace(day=1)

    live_qs = RetailSale.objects.filter(business=business, is_rolled_back=False)

    # Date range filter
    date_from_str = request.GET.get("from", str(today - timedelta(days=30)))
    date_to_str = request.GET.get("to", str(today))
    try:
        from datetime import date as dt_date
        date_from = dt_date.fromisoformat(date_from_str)
        date_to = dt_date.fromisoformat(date_to_str)
    except ValueError:
        date_from = today - timedelta(days=30)
        date_to = today

    range_qs = live_qs.filter(sold_at__date__gte=date_from, sold_at__date__lte=date_to)
    month_qs = live_qs.filter(sold_at__date__gte=month_start)

    total_revenue = _coalesce(range_qs, "total_amount")
    total_profit = _coalesce(range_qs, "profit")
    total_count = range_qs.count()
    margin_pct = float(total_profit / total_revenue * 100) if total_revenue > 0 else 0.0

    month_revenue = _coalesce(month_qs, "total_amount")
    month_profit_val = _coalesce(month_qs, "profit")

    # Top products in range
    top_products = (
        range_qs.values("product__name", "product__department__name")
        .annotate(
            revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
            qty=Coalesce(Sum("quantity"), Value(0), output_field=_DEC),
            profit=Coalesce(Sum("profit"), Value(0), output_field=_DEC),
        )
        .order_by("-revenue")[:10]
    )

    # Department breakdown
    dept_breakdown = (
        range_qs.values("product__department__name")
        .annotate(
            revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
            profit=Coalesce(Sum("profit"), Value(0), output_field=_DEC),
            count=Count("id"),
        )
        .order_by("-revenue")
    )

    # Daily sales trend for range
    daily_trend = (
        range_qs
        .annotate(day=TruncDate("sold_at"))
        .values("day")
        .annotate(
            revenue=Coalesce(Sum("total_amount"), Value(0), output_field=_DEC),
            profit=Coalesce(Sum("profit"), Value(0), output_field=_DEC),
        )
        .order_by("day")
    )

    # Expenses in range
    expense_qs = RetailExpense.objects.filter(
        business=business,
        expense_date__gte=date_from,
        expense_date__lte=date_to,
    )
    # Stock purchases are not operating expenses: their cost already reaches profit as cost of goods
    # when the stock sells. Subtracting them again counted the same money twice.
    stock_bought = _coalesce(expense_qs.filter(category="purchase"), "amount")
    total_expenses = _coalesce(expense_qs.exclude(category="purchase"), "amount")
    net_profit = total_profit - total_expenses

    ctx = {
        "business": business,
        "active_tab": "reports",
        "today": today,
        "date_from": date_from,
        "date_to": date_to,
        "total_revenue": total_revenue,
        "total_profit": total_profit,
        "total_count": total_count,
        "margin_pct": margin_pct,
        "month_revenue": month_revenue,
        "month_profit": month_profit_val,
        "top_products": list(top_products),
        "dept_breakdown": list(dept_breakdown),
        "daily_trend": list(daily_trend),
        "total_expenses": total_expenses,
        "stock_bought": stock_bought,
        "net_profit": net_profit,
    }
    return render(request, "verticals/mixed_retail/reports.html", ctx)


# ---------------------------------------------------------------------------
# Departments management
# ---------------------------------------------------------------------------

@login_required
@require_business
def departments(request):
    """View/manage departments for this business."""
    from django.utils.text import slugify
    from inventory.mixed_retail_seed import (
        ensure_mixed_retail_defaults, get_all_departments_with_status,
        DEFAULT_ENABLED_DEPT_SLUGS,
    )

    business = get_active_business(request)

    # Ensure enrollment records exist (no-op if already set up)
    try:
        ensure_mixed_retail_defaults(business)
    except Exception:
        pass

    if request.method == "POST":
        action = request.POST.get("action", "add")

        if action == "add":
            try:
                name = request.POST.get("name", "").strip()
                if not name:
                    messages.error(request, "Department name is required.")
                else:
                    RetailDepartment.objects.create(
                        business=business,
                        name=name,
                        slug=slugify(name),
                        icon=request.POST.get("icon", "bi-bag"),
                        description=request.POST.get("description", "").strip(),
                        is_seeded=False,
                        is_enabled=True,
                    )
                    messages.success(request, f"Department '{name}' added.")
            except Exception as exc:
                messages.error(request, f"Error: {exc}")

        elif action == "toggle":
            dept_id = request.POST.get("dept_id")
            try:
                dept = RetailDepartment.objects.filter(Q(business=None) | Q(business=business)).get(pk=dept_id)
                if dept.business is None and dept.is_seeded:
                    # Per-business toggle via enrollment record
                    enrollment, _ = RetailBusinessDepartment.objects.get_or_create(
                        business=business, department=dept,
                        defaults={"is_enabled": False},
                    )
                    enrollment.is_enabled = not enrollment.is_enabled
                    enrollment.save(update_fields=["is_enabled", "updated_at"])
                    state = "enabled" if enrollment.is_enabled else "disabled"
                else:
                    # Custom dept — toggle directly
                    if dept.business != business:
                        raise RetailDepartment.DoesNotExist
                    dept.is_enabled = not dept.is_enabled
                    dept.save(update_fields=["is_enabled"])
                    state = "enabled" if dept.is_enabled else "disabled"
                messages.success(request, f"'{dept.name}' {state}.")
            except RetailDepartment.DoesNotExist:
                messages.error(request, "Department not found.")

        elif action == "enable_defaults":
            # Bulk-enable the default common departments
            from inventory.models_mixed_retail import RetailDepartment as RD
            enabled = 0
            for slug in DEFAULT_ENABLED_DEPT_SLUGS:
                dept = RD.objects.filter(business=None, slug=slug).first()
                if dept:
                    enrollment, _ = RetailBusinessDepartment.objects.get_or_create(
                        business=business, department=dept,
                        defaults={"is_enabled": True},
                    )
                    if not enrollment.is_enabled:
                        enrollment.is_enabled = True
                        enrollment.save(update_fields=["is_enabled", "updated_at"])
                    enabled += 1
            messages.success(request, f"{enabled} common departments enabled. Add more as needed.")

        return redirect("mixed_retail:departments")

    # Build context
    dept_list = get_all_departments_with_status(business)
    enabled_count = sum(1 for d in dept_list if d["is_enabled"])
    seeded_count = sum(1 for d in dept_list if not d["is_custom"])
    custom_count = sum(1 for d in dept_list if d["is_custom"])
    total_templates = sum(d["template_count"] for d in dept_list if not d["is_custom"])

    icons_list = [
        "bi-bag", "bi-shop", "bi-cart", "bi-box-seam", "bi-tools",
        "bi-phone", "bi-truck", "bi-house-gear", "bi-scissors", "bi-cup-hot",
        "bi-book", "bi-bicycle", "bi-palette", "bi-camera", "bi-music-note",
        "bi-wrench", "bi-globe", "bi-heart-pulse", "bi-tree", "bi-stars",
        "bi-car-front", "bi-bricks", "bi-boot", "bi-handbag", "bi-capsule",
        "bi-balloon-heart", "bi-flower2", "bi-trophy", "bi-cash-coin", "bi-three-dots",
    ]

    ctx = {
        "business": business,
        "active_tab": "departments",
        "dept_list": dept_list,
        "enabled_count": enabled_count,
        "seeded_count": seeded_count,
        "custom_count": custom_count,
        "total_templates": total_templates,
        "icons_list": icons_list,
    }
    return render(request, "verticals/mixed_retail/departments.html", ctx)


# ---------------------------------------------------------------------------
# API: Product templates for a department
# ---------------------------------------------------------------------------

def _template_choices(dept, templates):
    from inventory.retail_suggestions import devices

    models = devices() if dept and dept.slug == "electronics" else {}
    rows = []
    for t in templates:
        row = {"id": t.id, "name": t.name, "unit": t.suggested_unit}
        device = models.get(t.name)
        if device:
            row.update(brand=device.brand, model=device.model, kind=device.kind)
        rows.append(row)
    return rows


@login_required
@require_business
def api_product_templates(request):
    """Return product templates for a department (for Add Product page)."""
    business = get_active_business(request)
    dept_id = request.GET.get("dept_id")

    if not dept_id:
        return JsonResponse({"templates": []})

    dept = next((d for d in get_departments_for_business(business) if str(d.pk) == dept_id), None)
    if not dept:
        return JsonResponse({"templates": []})
    return JsonResponse({"templates": _template_choices(dept, get_product_templates_for_department(dept))})


# ---------------------------------------------------------------------------
# Inline department setup (2.0): add a department from the product form
# without leaving the page. Only ever enables or creates; never disables.
# ---------------------------------------------------------------------------

# Universal catalog department -> General Store seeded department slug.
CATALOG_TO_RETAIL_DEPT = {
    "stationery": "office-stationery", "lubricants": "motor-oils-lubricants",
    "auto-parts": "vehicle-motorcycle-parts", "electronics": "electronics", "clothing": "clothing-fashion",
    "energy": "electrical-solar", "drinks": "general-goods", "groceries": "general-goods",
    "butchery": "general-goods", "beauty": "beauty-cosmetics", "food-service": "general-goods",
    "cleaning": "general-goods", "furniture": "furniture", "fitness": "sports-fitness",
    "hardware": "hardware-tools", "welding": "hardware-tools", "farming": "agriculture-inputs",
    "services": "services-non-stock",
}


def _dept_payload(dept, business):
    from inventory.mixed_retail_seed import get_categories_for_department

    return {"id": dept.pk, "name": dept.name, "icon": dept.icon or "bi-bag",
            "categories": [{"id": c.pk, "name": c.name} for c in get_categories_for_department(dept, business)]}


@login_required
@require_business
@require_POST
def api_department_enable(request):
    """Enable a seeded department (by id or slug) or create a custom one (by name) for the
    active business. Returns the department so the form can select it in place."""
    from django.utils.text import slugify

    from inventory.mixed_retail_seed import seed_mixed_retail_catalog
    from inventory.models_mixed_retail import RetailBusinessDepartment

    business = get_active_business(request)
    dept_id = (request.POST.get("dept_id") or "").strip()
    slug = (request.POST.get("slug") or "").strip()[:120]
    name = (request.POST.get("name") or "").strip()[:100]
    dept = None
    if dept_id.isdigit():
        dept = RetailDepartment.objects.filter(
            Q(business__isnull=True, is_seeded=True) | Q(business=business), pk=int(dept_id)).first()
    elif slug:
        dept = RetailDepartment.objects.filter(business__isnull=True, is_seeded=True, slug=slug).first()
        if dept is None:
            seed_mixed_retail_catalog()  # idempotent; adds newly listed global departments
            dept = RetailDepartment.objects.filter(business__isnull=True, is_seeded=True, slug=slug).first()
    elif name:
        dept = (RetailDepartment.objects.filter(business=business, slug=slugify(name)).first()
                or RetailDepartment.objects.create(business=business, name=name, slug=slugify(name) or "custom",
                                                   icon="bi-bag", is_seeded=False, is_enabled=True))
    if dept is None:
        return JsonResponse({"ok": False, "error": "Department not found."}, status=404)
    if dept.business_id is None:
        enrollment, _ = RetailBusinessDepartment.objects.get_or_create(
            business=business, department=dept, defaults={"is_enabled": True})
        if not enrollment.is_enabled:
            enrollment.is_enabled = True
            enrollment.save(update_fields=["is_enabled", "updated_at"])
    elif not dept.is_enabled:
        dept.is_enabled = True
        dept.save(update_fields=["is_enabled"])
    return JsonResponse({"ok": True, "department": _dept_payload(dept, business)})
