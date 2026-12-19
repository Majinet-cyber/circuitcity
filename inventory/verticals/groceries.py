# inventory/verticals/groceries.py
"""
Groceries Vertical - Simple retail store for food and household items
"""
from __future__ import annotations

import logging
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from inventory.authz import require_business_kind
from inventory.business_kinds import BusinessKind
from inventory.helpers import get_active_business
from inventory.models import MerchProduct
from inventory.models_verticals import GrocerySale, PaymentMethod

logger = logging.getLogger(__name__)
from inventory.verticals.groceries_seed import (
    CATEGORIES,
    SEED_ITEMS,
    get_category_by_key,
    get_item_by_key,
    get_items_by_category,
    get_seed_key,
    get_variant_by_label,
    parse_seed_key,
)
from tenants.utils import require_business


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def dashboard(request):
    """Groceries dashboard with KPIs and wholesale/retail toggle"""
    business = get_active_business(request)

    # Get/set mode from session (retail, wholesale, both)
    mode = request.GET.get("mode", request.session.get("groceries_mode", "both"))
    if mode not in ("retail", "wholesale", "both"):
        mode = "both"
    request.session["groceries_mode"] = mode

    # Get all grocery products
    products = MerchProduct.objects.filter(business=business, kind=BusinessKind.GROCERY, is_active=True)

    # Calculate KPIs
    total_products = products.count()
    total_stock_value = sum((p.quantity_in_stock or 0) * (p.cost_price or Decimal("0")) for p in products)
    items_in_stock = sum(p.quantity_in_stock or 0 for p in products)

    # Sales data (from actual sales)
    today = timezone.localdate()
    from django.db import connection
    from django.db.models import DecimalField, F, Sum, Value
    from django.db.models.functions import Coalesce

    # Check if total_price column exists in GrocerySale table (works for both SQLite and Postgres)
    def _has_column(model, column_name):
        """Check if a column exists in the database table (database-agnostic)"""
        try:
            table_name = model._meta.db_table
            with connection.cursor() as cursor:
                columns = {col.name for col in connection.introspection.get_table_description(cursor, table_name)}
                return column_name in columns
        except Exception:
            # If introspection fails, assume column doesn't exist to be safe
            return False

    has_total_price = _has_column(GrocerySale, "total_price")

    # Build base queryset
    live_sales = GrocerySale.objects.filter(business=business, is_deleted=False)
    today_sales = live_sales.filter(sold_at__date=today)
    if mode != "both":
        today_sales = today_sales.filter(sale_mode=mode)

    sold_today_count = today_sales.count()

    # Use DecimalField for all calculations
    dec_field = DecimalField(max_digits=12, decimal_places=2)

    if has_total_price:
        # Column exists - use efficient aggregation
        revenue_result = today_sales.aggregate(
            total_revenue=Coalesce(Sum("total_price"), Value(0), output_field=dec_field)
        )
        total_revenue = Decimal(str(revenue_result.get("total_revenue") or 0))

        # Calculate profit: sum(total_price - total_cost) = sum(total_price) - sum(total_cost)
        profit_result = today_sales.aggregate(
            total_revenue_sum=Coalesce(Sum("total_price"), Value(0), output_field=dec_field),
            total_cost_sum=Coalesce(Sum("total_cost"), Value(0), output_field=dec_field),
        )
        revenue_sum = Decimal(str(profit_result.get("total_revenue_sum") or 0))
        cost_sum = Decimal(str(profit_result.get("total_cost_sum") or 0))
        total_profit = revenue_sum - cost_sum
    else:
        # Column doesn't exist - calculate manually from quantity * unit_price
        # Use aggregation for efficiency even without total_price column
        revenue_result = today_sales.aggregate(
            total_revenue=Coalesce(
                Sum(F("quantity") * F("unit_price"), output_field=dec_field), Value(0), output_field=dec_field
            )
        )
        total_revenue = Decimal(str(revenue_result.get("total_revenue") or 0))

        # Calculate profit: sum(quantity * unit_price - quantity * unit_cost)
        profit_result = today_sales.aggregate(
            revenue_sum=Coalesce(
                Sum(F("quantity") * F("unit_price"), output_field=dec_field), Value(0), output_field=dec_field
            ),
            cost_sum=Coalesce(
                Sum(F("quantity") * F("unit_cost"), output_field=dec_field), Value(0), output_field=dec_field
            ),
        )
        revenue_sum = Decimal(str(profit_result.get("revenue_sum") or 0))
        cost_sum = Decimal(str(profit_result.get("cost_sum") or 0))
        total_profit = revenue_sum - cost_sum
    total_costs = total_stock_value

    # Low stock items (less than 10 units)
    low_stock_items = products.filter(quantity_in_stock__lt=10, quantity_in_stock__gt=0).order_by("quantity_in_stock")[
        :10
    ]

    # Recent stock-ins (last 10 products added/updated)
    recent_products = products.order_by("-id")[:10]

    # Every figure below comes from this business's own records. When there is
    # nothing recorded yet the dashboard says so; it never shows sample values
    # (unification mandate 10.5: no fake financial data in merchant workspaces).
    from datetime import timedelta

    from django.db.models.functions import TruncDate

    rev_expr = (Sum("total_price") if has_total_price
                else Sum(F("quantity") * F("unit_price"), output_field=dec_field))
    week_start = today - timedelta(days=6)
    week_sales = live_sales.filter(sold_at__date__range=(week_start, today))
    if mode != "both":
        week_sales = week_sales.filter(sale_mode=mode)

    def category_name(value):
        return (value or "").replace("_", " ").title()

    top_products_today = [
        {"name": r["product__name"], "category": category_name(r["product__category"]), "units_sold": r["units"],
         "revenue": r["revenue"]}
        for r in today_sales.values("product__name", "product__category")
        .annotate(units=Sum("quantity"), revenue=rev_expr).order_by("-revenue")[:5]
    ]
    top_cat = (today_sales.exclude(product__category="").values("product__category")
               .annotate(revenue=rev_expr).order_by("-revenue").first())

    by_day = {r["d"]: r["revenue"] or Decimal("0") for r in
              week_sales.annotate(d=TruncDate("sold_at")).values("d").annotate(revenue=rev_expr)}
    peak = max(by_day.values(), default=Decimal("0"))
    weekly_trend = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        amount = by_day.get(d, Decimal("0"))
        weekly_trend.append({"label": d.strftime("%a"), "amount": amount,
                             "height_pct": int(amount / peak * 100) if peak else 0,
                             "is_peak": bool(peak) and amount == peak})

    units_7d = {r["product_id"]: r["units"] or 0 for r in
                week_sales.values("product_id").annotate(units=Sum("quantity"))}
    names = {p.pk: p for p in products}
    fast_movers = [{"name": names[pid].name, "units_sold": u} for pid, u in
                   sorted(units_7d.items(), key=lambda kv: kv[1], reverse=True) if pid in names and u][:5]
    slow_movers = [{"name": p.name, "units_sold": units_7d.get(p.pk, 0)} for p in
                   sorted((p for p in products if (p.quantity_in_stock or 0) > 0),
                          key=lambda p: units_7d.get(p.pk, 0))][:5] if units_7d else []
    reorder_suggestions = [
        {"name": p.name, "stock_left": p.quantity_in_stock,
         "sold_7d": units_7d.get(p.pk, 0)} for p in low_stock_items]

    n_out = sum(1 for p in products if (p.quantity_in_stock or 0) <= 0)
    n_low = sum(1 for p in products if 0 < (p.quantity_in_stock or 0) < 10)
    n_ok = max(0, total_products - n_out - n_low)
    pct = (lambda n: int(round(n * 100 / total_products))) if total_products else (lambda n: 0)

    has_records = bool(total_products or sold_today_count or by_day)
    smart_insight = None
    if fast_movers:
        top = fast_movers[0]
        smart_insight = f"{top['name']} sold the most units in the last 7 days ({top['units_sold']})."

    # Keep the sales filter separate from stock, which is shared by both modes.
    methods = dict(PaymentMethod.choices)
    payments = [
        {"label": methods.get(r["payment_method"], "Other"), "method": r["payment_method"], "amount": r["amount"]}
        for r in today_sales.values("payment_method").annotate(amount=rev_expr).order_by("-amount")
    ]
    for product in products:
        product.category_label = category_name(product.category)
    context = {
        "today": today,
        "payments": payments,
        "restock": sorted((p for p in products if (p.quantity_in_stock or 0) < 10),
                          key=lambda p: (p.quantity_in_stock or 0, p.name))[:5],
        "business": business,
        "has_records": has_records,
        "total_revenue": total_revenue,
        "total_profit": total_profit,
        "total_costs": total_costs,
        "stock_value": total_stock_value,
        "sold_today": sold_today_count,
        "items_in_stock": items_in_stock,
        "total_products": total_products,
        "low_stock_items": low_stock_items,
        "recent_products": recent_products,
        "active_mode": mode,
        "active_tab": "dashboard",
        "avg_basket_size": (total_revenue / sold_today_count) if sold_today_count else None,
        "top_category": category_name(top_cat["product__category"]) if top_cat else None,
        "top_products_today": top_products_today,
        "fast_movers": fast_movers,
        "slow_movers": slow_movers,
        "reorder_suggestions": reorder_suggestions,
        "weekly_trend": weekly_trend,
        "week_revenue": sum(by_day.values(), Decimal("0")),
        "inv_counts": {"ok": n_ok, "low": n_low, "out": n_out},
        "inv_ok_pct": pct(n_ok), "inv_low_pct": pct(n_low), "inv_out_pct": pct(n_out),
        "smart_insight": smart_insight,
    }

    # Apply SSOT defaults to prevent KeyError failures
    from reports.services.context_defaults import apply_default_report_context
    context = apply_default_report_context(context)

    return render(request, "verticals/groceries/dashboard.html", context)


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def stock_list(request):
    """List all grocery products"""
    business = get_active_business(request)

    products = MerchProduct.objects.filter(business=business, kind=BusinessKind.GROCERY, is_active=True).order_by(
        "name"
    )

    # Compute stock values in Python (avoid template math)
    products_with_values = []
    for product in products:
        product.category_label = product.category.replace("_", " ").title()
        quantity = product.quantity_in_stock or 0
        cost_price = product.cost_price or Decimal("0")
        stock_value = Decimal(str(quantity)) * Decimal(str(cost_price))
        products_with_values.append(
            {
                "product": product,
                "stock_value": stock_value,
            }
        )

    context = {
        "business": business,
        "products": products,
        "products_with_values": products_with_values,
        "stock_value": sum(item["stock_value"] for item in products_with_values),
        "low_count": sum(1 for p in products if 0 < p.quantity_in_stock < 10),
        "out_count": sum(1 for p in products if not p.quantity_in_stock),
        "stock_filter": request.GET.get("status", "all") if request.GET.get("status") in ("out", "low") else "all",
        "active_tab": "stock",
    }

    return render(request, "verticals/groceries/stock_list.html", context)


class GroceryDeliveryForm(forms.Form):
    """Select by primary key, keeping the original name-only POST for older tills."""
    product_id = forms.ModelChoiceField(queryset=MerchProduct.objects.none(), required=False)
    product_name = forms.CharField(max_length=MerchProduct._meta.get_field("name").max_length, required=False)
    category = forms.CharField(max_length=30, required=False)
    unit = forms.CharField(max_length=10, required=False)
    quantity = forms.IntegerField(min_value=1, max_value=2147483647)
    cost_price = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    selling_price = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0)

    def __init__(self, *args, products, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product_id"].queryset = products

    def clean(self):
        data = super().clean()
        if not self.errors and not data.get("product_id") and not data.get("product_name"):
            self.add_error("product_name", "Choose an existing product or enter a new name.")
        return data


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def stock_in(request):
    business = get_active_business(request)
    products = MerchProduct.objects.filter(
        business=business, kind=BusinessKind.GROCERY, is_active=True,
    ).order_by("name", "pk")
    form = GroceryDeliveryForm(request.POST if request.method == "POST" else None, products=products)
    selected = request.GET.get("product", "")
    if request.method == "POST":
        selected = request.POST.get("product_id", "")
        if form.is_valid():
            data = form.cleaned_data
            quantity = data["quantity"]
            try:
                with transaction.atomic():
                    product = data.get("product_id")
                    if not product:
                        product, created = MerchProduct.objects.get_or_create(
                            business=business, kind=BusinessKind.GROCERY, name=data["product_name"],
                            defaults={
                                "category": data["category"] or "other", "spec_label": "",
                                "quantity_in_stock": 0, "base_unit": data["unit"] or "pcs",
                                "is_active": True, "track_inventory": True,
                            },
                        )
                        if not created and request.POST.get("new_product"):
                            raise forms.ValidationError("That product already exists. Select it from stock.")
                    # Both the selection and the locked row must belong to the active shop.
                    product = products.select_for_update().get(pk=product.pk)
                    if product.quantity_in_stock + quantity > 2147483647:
                        raise forms.ValidationError("The resulting stock quantity is too large.")
                    product.quantity_in_stock += quantity
                    product.cost_price = data["cost_price"]
                    product.selling_price = data["selling_price"]
                    product.save(update_fields=["quantity_in_stock", "cost_price", "selling_price"])
                messages.success(request, f"Added {quantity} {product.base_unit} of {product.name}. "
                                          f"Now in stock: {product.quantity_in_stock} {product.base_unit}.")
                return redirect("groceries:stock_in")
            except forms.ValidationError as exc:
                form.add_error(None, exc)
            except (MerchProduct.DoesNotExist, MerchProduct.MultipleObjectsReturned, IntegrityError):
                form.add_error(None, "Check the product in your stock list and select it again.")

    for product in products:
        product.category_label = product.category.replace("_", " ").title()
    categories = {"food": "Food items", "beverages": "Beverages", "household": "Household",
                  "dairy": "Dairy", "frozen": "Frozen foods"}
    categories.update({row["key"]: row["name"] for row in CATEGORIES})
    units = [("pcs", "Pieces"), ("kg", "Kilograms"), ("g", "Grams"), ("l", "Litres"),
             ("ml", "Millilitres"), ("pack", "Pack"), ("box", "Box")]
    context = {
        "business": business,
        "products": products,
        "selected_id": int(selected) if selected.isascii() and selected.isdigit() and len(selected) <= 19 else None,
        "form": form,
        "categories": list(categories.items()),
        "units": units,
        "suggestions": [item for item in SEED_ITEMS if item["name"] in {
            "Cooking Oil", "Bread", "Milk", "Maize Flour", "Eggs", "Soap",
        }],
        "active_tab": "stock_in",
    }
    return render(request, "verticals/groceries/stock_in.html", context)


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def sell(request):
    """Sell grocery products"""
    business = get_active_business(request)

    if request.method == "POST":
        try:
            product_id = int(request.POST.get("product_id", 0))
            quantity = int(request.POST.get("quantity", 0))
        except (ValueError, TypeError) as e:
            messages.error(request, f"Invalid input: {e}")
            return redirect("groceries:sell")

        if quantity <= 0:
            messages.error(request, "Quantity must be greater than 0")
            return redirect("groceries:sell")

        # Get sale mode (retail/wholesale)
        sale_mode = request.POST.get("sale_mode", "retail").strip()
        if sale_mode not in ["retail", "wholesale"]:
            sale_mode = "retail"

        # Keep the historical generic mobile money option alongside the two named networks.
        raw_pm = request.POST.get("payment_method", "cash").strip().lower()
        payment_method = raw_pm if raw_pm in {"cash", "bank", "mobile_money", "airtel_money", "tnm_mpamba"} else "cash"
        notes = request.POST.get("notes", "")

        try:
            with transaction.atomic():
                # --- Lock the product row INSIDE the atomic block (correct select_for_update usage) ---
                try:
                    product = MerchProduct.objects.select_for_update().get(
                        pk=product_id,
                        business=business,
                        kind=BusinessKind.GROCERY,
                        is_active=True,
                    )
                except MerchProduct.DoesNotExist:
                    messages.error(request, "Product not found or not available")
                    return redirect("groceries:sell")

                # Stock validation (re-checked inside lock)
                if product.quantity_in_stock < quantity:
                    messages.error(
                        request,
                        f"Insufficient stock. Available: {product.quantity_in_stock}, "
                        f"Requested: {quantity}",
                    )
                    return redirect("groceries:sell")

                # --- Explicit field calculation ---
                unit_cost = product.cost_price or Decimal("0")
                unit_price = product.selling_price or Decimal("0")
                total_cost = unit_cost * Decimal(quantity)
                total_revenue = unit_price * Decimal(quantity)
                profit = total_revenue - total_cost

                # --- Reduce stock ---
                product.quantity_in_stock -= quantity
                product.save(update_fields=["quantity_in_stock"])

                # --- Create sale record: ALL required DB fields explicitly provided ---
                # Legacy NOT NULL columns (old DB schema: sale_type, total_amount,
                # customer_name, customer_phone, is_deleted, created_at) are included
                # so SQLite's FK enforcement never sees a NULL where NOT NULL is required.
                sale = GrocerySale.objects.create(
                    business=business,
                    product=product,
                    quantity=quantity,
                    unit_price=unit_price,
                    total_price=total_revenue,
                    unit_cost=unit_cost,
                    total_cost=total_cost,
                    sale_mode=sale_mode,
                    sale_type="regular",
                    total_amount=total_revenue,
                    customer_name="",
                    customer_phone="",
                    is_deleted=False,
                    payment_method=payment_method,
                    sold_by=request.user,
                    notes=notes,
                )

                # --- Success message via on_commit ---
                # CRITICAL: Using transaction.on_commit() ensures the success message is
                # queued ONLY after the DB transaction has truly committed. If the commit
                # fails (e.g. deferred FK violation), on_commit callbacks are NOT fired,
                # so no false-positive success message ever appears alongside an error.
                _qty = quantity
                _unit = product.base_unit
                _name = product.name
                _mode = sale_mode
                _rev = total_revenue
                _prof = profit

                def _success(_qty=_qty, _unit=_unit, _name=_name, _mode=_mode,
                             _rev=_rev, _prof=_prof):
                    messages.success(
                        request,
                        f"✅ Sold {_qty} {_unit} of {_name} ({_mode}). "
                        f"Revenue: MK {_rev:,.2f}, Profit: MK {_prof:,.2f}",
                    )

                transaction.on_commit(_success)

            # Redirect OUTSIDE the atomic block so it only runs on successful commit
            return redirect("groceries:sell")

        except IntegrityError as e:
            # Log the full traceback so the server log tells us exactly which FK failed
            logger.exception(
                "GrocerySale IntegrityError for business=%s product=%s user=%s",
                business.id if business else None,
                product_id,
                request.user.id if request.user.is_authenticated else None,
            )
            messages.error(
                request,
                f"Sale could not be saved due to a database constraint error. "
                f"Please contact support if this persists. (Detail: {e})",
            )
            return redirect("groceries:sell")
        except MerchProduct.DoesNotExist:
            messages.error(request, "Product not found")
            return redirect("groceries:sell")
        except (ValueError, TypeError) as e:
            messages.error(request, f"Invalid input: {e}")
            return redirect("groceries:sell")
        except Exception as e:
            logger.exception(
                "GrocerySale unexpected error for business=%s product=%s",
                business.id if business else None,
                product_id,
            )
            messages.error(request, f"Error processing sale: {e}")
            return redirect("groceries:sell")

    # GET: Show products
    products = MerchProduct.objects.filter(
        business=business, kind=BusinessKind.GROCERY, is_active=True, quantity_in_stock__gt=0
    ).order_by("name")

    context = {
        "business": business,
        "products": products,
        "active_tab": "sell",
        "methods": [(key, label) for key, label in PaymentMethod.choices if key != "credit"],
    }

    return render(request, "verticals/groceries/sell.html", context)


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def analytics(request):
    """Basic analytics for groceries"""
    business = get_active_business(request)

    products = MerchProduct.objects.filter(business=business, kind=BusinessKind.GROCERY, is_active=True)

    # Basic stats
    total_products = products.count()
    total_stock_value = sum((p.quantity_in_stock or 0) * (p.cost_price or Decimal("0")) for p in products)

    context = {
        "business": business,
        "total_products": total_products,
        "total_stock_value": total_stock_value,
        "active_tab": "analytics",
    }

    return render(request, "verticals/groceries/analytics.html", context)


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def product_add(request):
    """Add grocery product via wizard flow (seed catalog or custom)"""
    business = get_active_business(request)
    step = int(request.GET.get("step", 1))

    # Handle POST - save product
    if request.method == "POST":
        try:
            # Check if this is a seed product or custom
            seed_key = request.POST.get("seed_key", "").strip()
            is_custom = request.POST.get("is_custom", "false") == "true"

            if seed_key and not is_custom:
                # Seed product path
                parsed = parse_seed_key(seed_key)
                if not parsed:
                    messages.error(request, "Invalid product selection")
                    return redirect("groceries:product_add")

                category_key, item_name, variant_label = parsed
                item = get_item_by_key(category_key, item_name)
                if not item:
                    messages.error(request, "Product not found in catalog")
                    return redirect("groceries:product_add")

                variant = get_variant_by_label(item, variant_label)
                if not variant:
                    messages.error(request, "Variant not found")
                    return redirect("groceries:product_add")

                # Build product name
                product_name = f"{item_name} {variant_label}"

                # Map unit types to base_unit field
                unit_type = variant["unit_type"]
                if unit_type == "pcs":
                    base_unit = "pcs"
                elif unit_type == "kg":
                    base_unit = "kg"
                elif unit_type == "litre":
                    base_unit = "l"
                elif unit_type == "tray":
                    base_unit = "pcs"  # Store as pieces, label shows "tray"
                else:
                    base_unit = "pcs"

            else:
                # Custom product path
                product_name = request.POST.get("product_name", "").strip()
                base_unit = request.POST.get("unit_type", "pcs").strip()
                variant_label = ""

                if not product_name:
                    messages.error(request, "Product name is required")
                    return redirect("groceries:product_add?step=4&custom=true")

            # Get pricing
            cost_price_str = request.POST.get("cost_price", "").strip()
            selling_price_str = request.POST.get("selling_price", "").strip()
            initial_stock_str = request.POST.get("initial_stock", "0").strip()

            cost_price = None
            if cost_price_str:
                try:
                    cost_price = Decimal(cost_price_str)
                    if cost_price < 0:
                        raise ValueError("Cost price must be non-negative")
                except (ValueError, Exception) as e:
                    messages.error(request, f"Invalid cost price: {e}")
                    return redirect(
                        f'groceries:product_add?step=4&{"custom=true&" if is_custom else ""}seed_key={seed_key}'
                    )

            selling_price = None
            if selling_price_str:
                try:
                    selling_price = Decimal(selling_price_str)
                    if selling_price < 0:
                        raise ValueError("Selling price must be non-negative")
                except (ValueError, Exception) as e:
                    messages.error(request, f"Invalid selling price: {e}")
                    return redirect(
                        f'groceries:product_add?step=4&{"custom=true&" if is_custom else ""}seed_key={seed_key}'
                    )

            # Get initial stock (must be integer >= 0)
            initial_stock = 0
            if initial_stock_str:
                try:
                    initial_stock_int = int(float(initial_stock_str))  # Allow "24.0" -> 24
                    if initial_stock_int < 0:
                        raise ValueError("Stock quantity must be non-negative")
                    initial_stock = initial_stock_int
                except (ValueError, TypeError) as e:
                    messages.error(request, f"Invalid stock quantity: must be a whole number >= 0. {e}")
                    return redirect(
                        f'groceries:product_add?step=4&{"custom=true&" if is_custom else ""}seed_key={seed_key}'
                    )

            # Get spec_label (size/weight/volume specification)
            spec_label = ""
            if seed_key and not is_custom:
                # For seed products, variant_label contains the spec (e.g., "5L", "10L", "9kg")
                spec_label = variant_label or ""
                # Extract base product name (remove variant label if it's in the name)
                full_name = product_name
            else:
                # For custom products, get spec_label from form field
                spec_label = request.POST.get("spec_label", "").strip()
                full_name = product_name

            # Create product
            with transaction.atomic():
                # Get category
                if seed_key and not is_custom:
                    category = category_key
                else:
                    category = request.POST.get("category", "other").strip()

                product, created = MerchProduct.objects.get_or_create(
                    business=business,
                    name=full_name,
                    kind=BusinessKind.GROCERY,
                    defaults={
                        "category": category,
                        "cost_price": cost_price,
                        "selling_price": selling_price,
                        "quantity_in_stock": initial_stock,
                        "base_unit": base_unit,
                        "spec_label": spec_label,
                        "is_active": True,
                        "track_inventory": True,
                    },
                )

                if not created:
                    # Update existing product (locked so concurrent stock-ins both count)
                    product = MerchProduct.objects.select_for_update().get(pk=product.pk)
                    if cost_price is not None:
                        product.cost_price = cost_price
                    if selling_price is not None:
                        product.selling_price = selling_price
                    product.quantity_in_stock += initial_stock
                    # Update spec_label if provided
                    if spec_label:
                        product.spec_label = spec_label
                    product.save(update_fields=["cost_price", "selling_price", "quantity_in_stock", "spec_label"])
                    messages.info(request, f"📝 Updated {full_name} (added {initial_stock} to stock)")
                else:
                    messages.success(request, f"✅ Product saved: {full_name}")

            # Redirect to stock list with success
            return redirect("groceries:stock_list")

        except Exception as e:
            messages.error(request, f"Error saving product: {e}")
            return redirect("groceries:product_add")

    # GET: Show wizard steps
    context = {
        "business": business,
        "step": step,
        "categories": CATEGORIES,
    }

    # Step 1: Categories
    if step == 1:
        context["active_tab"] = "product_add"
        return render(request, "verticals/groceries/product_add.html", context)

    # Step 2: Items for category
    if step == 2:
        category_key = request.GET.get("category", "").strip()
        if not category_key:
            messages.error(request, "Please select a category")
            return redirect("groceries:product_add")

        category = get_category_by_key(category_key)
        if not category:
            messages.error(request, "Invalid category")
            return redirect("groceries:product_add")

        items = get_items_by_category(category_key)
        context.update(
            {
                "category": category,
                "category_key": category_key,
                "items": items,
            }
        )
        return render(request, "verticals/groceries/product_add.html", context)

    # Step 3: Variants for item
    if step == 3:
        category_key = request.GET.get("category", "").strip()
        item_name = request.GET.get("item", "").strip()

        if not category_key or not item_name:
            messages.error(request, "Please select a category and item")
            return redirect("groceries:product_add")

        item = get_item_by_key(category_key, item_name)
        if not item:
            messages.error(request, "Item not found")
            return redirect("groceries:product_add")

        category = get_category_by_key(category_key)
        context.update(
            {
                "category": category,
                "category_key": category_key,
                "item": item,
                "item_name": item_name,
            }
        )
        return render(request, "verticals/groceries/product_add.html", context)

    # Step 4: Pricing and stock
    if step == 4:
        seed_key = request.GET.get("seed_key", "").strip()
        is_custom = request.GET.get("custom", "false") == "true"

        if seed_key and not is_custom:
            parsed = parse_seed_key(seed_key)
            if not parsed:
                messages.error(request, "Invalid product selection")
                return redirect("groceries:product_add")

            category_key, item_name, variant_label = parsed
            item = get_item_by_key(category_key, item_name)
            if not item:
                messages.error(request, "Product not found")
                return redirect("groceries:product_add")

            variant = get_variant_by_label(item, variant_label)
            if not variant:
                messages.error(request, "Variant not found")
                return redirect("groceries:product_add")

            category = get_category_by_key(category_key)
            context.update(
                {
                    "category": category,
                    "category_key": category_key,
                    "item": item,
                    "item_name": item_name,
                    "variant": variant,
                    "variant_label": variant_label,
                    "seed_key": seed_key,
                }
            )
        else:
            # Custom product
            context.update(
                {
                    "is_custom": True,
                }
            )

        return render(request, "verticals/groceries/product_add.html", context)

    # Default: redirect to step 1
    return redirect("groceries:product_add")


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def rollback_sale(request, sale_id):
    """
    Rollback/cancel a grocery sale and restore product inventory.
    Manager-only feature for correcting mistakes.
    """
    from django.contrib import messages
    from django.db import transaction
    from django.http import JsonResponse
    from django.shortcuts import redirect

    from tenants.models import Membership

    business = get_active_business(request)

    # Check if user is manager/owner/admin (managers must always be able to rollback)
    try:
        membership = Membership.objects.get(user=request.user, business=business, status="ACTIVE")
        role = membership.role.upper()
        if role not in ["MANAGER", "OWNER", "ADMIN", "HQ_ADMIN"]:
            if request.method == "POST":
                return JsonResponse({"ok": False, "error": "Only managers can rollback sales"}, status=403)
            messages.error(request, "Only managers can rollback sales")
            return redirect("groceries:stock_list")
    except Membership.DoesNotExist:
        if request.method == "POST":
            return JsonResponse({"ok": False, "error": "User is not a member of this business"}, status=403)
        messages.error(request, "User is not a member of this business")
        return redirect("groceries:stock_list")

    # Get the sale
    try:
        sale = GrocerySale.objects.get(id=sale_id, business=business)
    except GrocerySale.DoesNotExist:
        if request.method == "POST":
            return JsonResponse({"ok": False, "error": "Sale not found"}, status=404)
        messages.error(request, "Sale not found")
        return redirect("groceries:stock_list")

    if request.method == "POST":
        with transaction.atomic():
            # Lock the sale and refuse a second rollback: the sale row is kept
            # (only a note marks it), so rolling back twice used to restore the
            # stock twice.
            sale = GrocerySale.objects.select_for_update().get(pk=sale.pk)
            if (sale.notes or "").startswith("[ROLLED BACK"):
                msg = f"Sale #{sale_id} was already rolled back."
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"ok": False, "error": msg}, status=409)
                messages.info(request, msg)
                return redirect("groceries:stock_list")
            # Restore product inventory (locked row)
            product = MerchProduct.objects.select_for_update().get(pk=sale.product_id)
            product.quantity_in_stock += sale.quantity
            product.save(update_fields=["quantity_in_stock"])

            # Mark sale as rolled back by adding note (GrocerySale doesn't have is_rolled_back field)
            sale.notes = f"[ROLLED BACK by {request.user.username} on {timezone.now()}] {sale.notes or ''}"
            sale.save(update_fields=["notes"])

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": True, "message": f"Sale #{sale_id} rolled back successfully. Inventory restored."}
            )

        messages.success(request, f"Sale #{sale_id} rolled back successfully. Inventory restored.")
        return redirect("groceries:stock_list")

    # GET request: show confirmation page
    context = {
        "business": business,
        "sale": sale,
        "active_tab": "stock",
    }
    return render(request, "verticals/groceries/rollback_confirm.html", context)


# ---------------------------------------------------------------------------
# Phase 2: Inventory Intelligence
# ---------------------------------------------------------------------------

@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def inventory_intelligence(request):
    """Advanced inventory analytics: turnover, fast/slow movers, category performance."""
    business = get_active_business(request)

    try:
        from inventory.services.groceries_intelligence import get_inventory_intelligence
        intel = get_inventory_intelligence(business)
    except Exception:
        intel = {}

    context = {
        "business": business,
        "active_tab": "intelligence",
        "intel": intel,
    }
    return render(request, "verticals/groceries/inventory_intelligence.html", context)


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def sales_analytics(request):
    """Sales analytics: daily trends, product performance, payment mix."""
    business = get_active_business(request)
    days = int(request.GET.get("days", 30))

    try:
        from inventory.services.groceries_intelligence import get_sales_analytics
        analytics = get_sales_analytics(business, days=days)
    except Exception:
        analytics = {}

    context = {
        "business": business,
        "active_tab": "sales_analytics",
        "analytics": analytics,
        "days": days,
    }
    return render(request, "verticals/groceries/sales_analytics.html", context)


@login_required
@require_business
@require_business_kind(BusinessKind.GROCERY)
def smart_restocking(request):
    """Smart restocking recommendations based on sales velocity."""
    business = get_active_business(request)

    try:
        from inventory.services.groceries_intelligence import get_restock_recommendations
        recommendations = get_restock_recommendations(business)
    except Exception:
        recommendations = []

    total_cost = sum(r.get("estimated_cost", 0) for r in recommendations)

    context = {
        "business": business,
        "active_tab": "restocking",
        "recommendations": recommendations,
        "total_restock_cost": total_cost,
    }
    return render(request, "verticals/groceries/smart_restocking.html", context)
