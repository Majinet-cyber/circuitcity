# inventory/views_phones.py
"""
Gamified phone scan-in and scan-sell views.

Brand-card UI for ITEL, TECNO, SAMSUNG with:
- Visual brand selection
- Model dropdown filtered by brand
- Gamification stats (daily targets, progress bars)
- Premium success screens with profit/sales stats
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import logging

logger = logging.getLogger(__name__)
from typing import Dict, List, Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

# Tenant/business scoping
from tenants.utils import get_active_business, require_business, require_role
from tenants.scope import resolve_location_for_user

# Models
from inventory.models import InventoryItem
from inventory.models_phone_products import PhoneProductCatalog

# Helpers
from inventory.phone_catalog_seed import get_brands_for_business, get_models_for_brand
from inventory.business_kinds import BusinessKind

# Decorators
from core.decorators import manager_required

# Role helpers
from core.roles import is_manager, is_agent


# =============================================================================
# BRAND CONFIG (with logos and taglines) - 5 BRANDS
# =============================================================================
PHONE_BRANDS = [
    {
        "key": "tecno",
        "name": "TECNO",
        "logo": "img/brands/tecno.svg",
        "tagline": "Africa's bestseller",
        "color": "#3b82f6",  # blue
    },
    {
        "key": "itel",
        "name": "ITEL",
        "logo": "img/brands/itel.svg",
        "tagline": "Budget workhorse",
        "color": "#ef4444",  # red
    },
    {
        "key": "infinix",
        "name": "INFINIX",
        "logo": "img/brands/infinix.svg",
        "tagline": "Big screens, big batteries",
        "color": "#16a34a",  # green
    },
    {
        "key": "samsung",
        "name": "SAMSUNG",
        "logo": "img/brands/samsung.svg",
        "tagline": "Premium experience",
        "color": "#f97316",  # orange
    },
    {
        "key": "google_pixel",
        "name": "GOOGLE PIXEL",
        "logo": "img/brands/google-pixel.svg",
        "tagline": "Pure Android",
        "color": "#10b981",  # green
    },
    {
        "key": "redmi",
        "name": "REDMI",
        "logo": "img/brands/redmi.svg",
        "tagline": "Value leader",
        "color": "#8b5cf6",  # purple
    },
    {
        "key": "iphone",
        "name": "IPHONE",
        "logo": "img/brands/iphone.svg",
        "tagline": "Premium Apple experience",
        "color": "#111827",  # dark gray/black
    },
]


# =============================================================================
# HELPER: Get phone models for a brand + business
# =============================================================================
def get_phone_models_for_brand(business, brand_key: str) -> List[Dict[str, Any]]:
    """
    Get available phone models for a brand, scoped to business.
    Returns list of dicts with id, model_name, variant_label, etc.
    """
    if not business:
        return []

    try:
        models = get_models_for_brand(business, brand_key.upper())
        return models
    except Exception:
        return []


# =============================================================================
# INTELLIGENT IMEI PICKER API
# =============================================================================
@never_cache
@login_required
@require_business
def phone_available_imeis(request: HttpRequest, product_id: int) -> JsonResponse:
    """
    Return available IMEIs for a given product, scoped by business + location + role.

    Definition of "available":
    - IMEIs that currently exist in stock for this business
    - Status = IN_STOCK (not sold)
    - is_active = True

    Scoping rules:
    - Managers: see all IMEIs across all locations in their business
    - Agents: see only IMEIs in their current location
    """
    business = get_active_business(request)
    if not business:
        return JsonResponse({"ok": False, "error": "No active business"}, status=400)

    location_id = resolve_location_for_user(request)
    location = None
    if location_id:
        try:
            from inventory.models import Location

            location = Location.objects.get(pk=location_id, business=business)
        except Location.DoesNotExist:
            pass

    # Base queryset: in-stock items for this business and product
    qs = InventoryItem.objects.filter(
        business=business,
        product_id=product_id,
        status="IN_STOCK",
        is_active=True,
        imei__isnull=False,  # Only show items with IMEIs
    ).exclude(
        imei=""
    )  # Exclude empty strings

    # Role-based scoping
    user = request.user
    if is_manager(user):
        # Managers see all IMEIs across all locations in their business
        pass  # No additional filtering needed
    else:
        # Agents see only their location's IMEIs
        if location:
            qs = qs.filter(current_location=location)
        else:
            # If no location, return empty (agents must have a location)
            return JsonResponse({"ok": True, "imeis": []})

    # Get IMEIs, ordered for consistency
    imeis = list(qs.values_list("imei", flat=True).order_by("imei"))

    return JsonResponse(
        {
            "ok": True,
            "imeis": imeis,
            "count": len(imeis),
        }
    )


# =============================================================================
# GAMIFIED SCAN-IN (Phones only)
# =============================================================================
@never_cache
@login_required
@require_business
@require_role(["Manager", "Admin", "Agent"])
@require_http_methods(["GET", "POST"])
@transaction.atomic
def phone_scan_in(request: HttpRequest) -> HttpResponse:
    """
    Gamified scan-in page for PHONES vertical.

    Shows brand cards (ITEL, TECNO, SAMSUNG) → model dropdown → IMEI → submit.
    Displays daily scan target progress bar at top.
    
    For non-PHONES businesses (e.g., hardware), renders the generic scan_in template
    directly to avoid redirect loops.
    """
    business = get_active_business(request)
    if not business:
        messages.error(request, "No active business selected.")
        return redirect("inventory:inventory_dashboard")

    # Non-PHONES businesses: render generic scan-in directly (no redirect to avoid loops)
    if getattr(business, "business_kind", None) != BusinessKind.PHONES:
        # Use ScanInView's get_context_data to build context, then render template
        from inventory.views_scan import (
            _query_products, _query_locations, 
            _pick_default_location
        )
        from inventory.models import Location
        from django.urls import reverse_lazy
        
        # Resolve location for user (same as in phone_scan_in flow)
        location_id = resolve_location_for_user(request)
        location = None
        if location_id:
            try:
                location = Location.objects.get(pk=location_id, business=business)
            except Location.DoesNotExist:
                pass
        
        # If no location found, ensure a default location exists
        if not location:
            location = Location.ensure_default_for_business(business)
        
        # Build context manually (same as ScanInView.get_context_data)
        products = _query_products(request)
        locations = _query_locations(request)
        default_loc_id, default_loc_name = _pick_default_location(request, locations)
        
        # Always provide a dict with id/name keys to avoid template lookup errors
        default_location_dict = {
            "id": default_loc_id or (location.id if location else ""),
            "name": default_loc_name or (location.name if location else ""),
        }
        
        context = {
            "post_url": reverse_lazy("inventory:api_scan_in"),
            "products": products,
            "locations": locations,
            "default_location": default_location_dict,
            "default_location_id": default_location_dict["id"],
            "default_location_name": default_location_dict["name"],
            "active_business_name": getattr(business, "name", None),
            "business": business,
            "location": location,
            "lock_location": True,
            "received_date_default": timezone.localdate(),
            "phone_brands": [],
            "rules": {
                "imei_length": 15,
                "require_product": True,
                "order_price_autofill": True,
            },
        }
        return render(request, "inventory/scan_in.html", context)

    location_id = resolve_location_for_user(request)

    # Get the actual Location object (required for creating InventoryItem)
    from inventory.models import Location
    location = None
    if location_id:
        try:
            location = Location.objects.get(pk=location_id, business=business)
        except Location.DoesNotExist:
            pass

    # If no location found, ensure a default location exists (creates one if needed)
    if not location:
        location = Location.ensure_default_for_business(business)

    # --- Gamification stats: today's scans (role-based) ---
    today = timezone.localdate()
    base_qs = InventoryItem.objects.filter(
        business=business,
        received_at=today,
        is_active=True,
    )

    # Role-based scoping for stats
    if is_manager(request.user):
        # Managers see all scans for the business (across all locations)
        scanned_today = base_qs.count()
    else:
        # Agents see only their own contributions in their location
        scanned_today = base_qs.filter(
            assigned_agent=request.user,
        ).count()

        # Further restrict to location if available
        if location:
            scanned_today = base_qs.filter(
                assigned_agent=request.user,
                current_location=location,
            ).count()

    # No invented target: show only what was really scanned today.
    daily_target = 0
    progress_pct = 0

    # --- GET: Render UI ---
    if request.method == "GET":
        # A new phone shop has no catalog yet and could only add models through
        # Django admin. Seed the standard model list (names and RAM/ROM only, no
        # prices); managers can add their own models on this screen.
        try:
            from inventory.phone_catalog_seed import seed_phone_catalog, should_seed_phone_catalog
            if should_seed_phone_catalog(business):
                seed_phone_catalog(business, created_by=request.user)
        except Exception:
            logger.exception("phone catalog seeding failed for business %s", getattr(business, "pk", None))
        # Get brands available in this business's catalog (safe: returns [] if empty)
        try:
            available_brands = get_brands_for_business(business)
        except Exception:
            available_brands = []

        # Filter PHONE_BRANDS to only those available
        brands_with_data = [
            b for b in PHONE_BRANDS if b["name"] in available_brands or b["key"].upper() in available_brands
        ]

        # DEFENSIVE: If no brands seeded, show empty state (fallback to all brand cards for UI)
        # Template must handle empty catalog gracefully with "No models/products yet" message
        # How many phones of each brand are in stock right now
        from django.db.models import Count as _Count
        _stock = {
            (r["product__brand"] or "").strip().upper(): r["n"]
            for r in InventoryItem.objects.filter(business=business, is_active=True, status="IN_STOCK",
                                                  sold_at__isnull=True)
            .values("product__brand").annotate(n=_Count("id"))
        }
        brands_with_data = [dict(b, in_stock=_stock.get(b["name"].upper(), 0)) for b in brands_with_data]
        stock_total = sum(_stock.values())

        context = {
            "brands": brands_with_data or PHONE_BRANDS,  # fallback to all brand cards for UI
            "has_catalog": len(available_brands) > 0,  # Flag for template to show empty state
            "stock_total": stock_total,
            "scanned_today": scanned_today,
            "daily_target": daily_target,
            "progress_pct": progress_pct,
            "business": business,
            "location": location,
            "active_tab": "scan_in",  # For base.html bottom nav highlighting
            "draft": request.session.pop("phone_scan_in_draft", None) or {},
        }
        # Category selector when accessed from unified scan-in (Phones/Laptops/Desktops)
        if getattr(request, "_show_electronics_category_selector", False):
            context["show_category_selector"] = True
            context["scan_in_url"] = getattr(request, "_electronics_scan_in_url", reverse("inventory:scan_in"))
            from inventory.views_phone_pos import stock_counts
            context["cat_counts"] = stock_counts(business)
        return render(request, "inventory/phones_scan_in.html", context)

    # --- POST: Process scan-in ---
    # One phone (`imei`, optional `imei2`) or a batch of the same model
    # (`imeis`: one phone per line, "IMEI1" or "IMEI1 IMEI2"). Every line is
    # checked before anything is saved; a batch is recorded all-or-nothing.
    from django.db import IntegrityError
    from django.db.models import Q
    from inventory import imei as imei_lib

    brand_key = request.POST.get("brand", "").strip()
    catalog_id = request.POST.get("catalog_product_id", "").strip()
    imei = request.POST.get("imei", "").strip()
    imei2_raw = request.POST.get("imei2", "").strip()
    batch_text = request.POST.get("imeis", "").strip()

    def _keep_draft():
        # Never lose what the merchant typed or scanned.
        request.session["phone_scan_in_draft"] = {
            "brand": brand_key, "catalog_product_id": catalog_id, "imeis": batch_text or imei,
            "imei2": imei2_raw, "order_price": request.POST.get("order_price", ""),
            "selling_price": request.POST.get("selling_price", ""),
        }

    # NEW: Barcode workflow
    has_barcode = request.POST.get("has_barcode", "no").strip()
    barcode_value = request.POST.get("barcode", "").strip()

    # Basic validation
    if not (brand_key and catalog_id and (imei or batch_text)):
        _keep_draft()
        messages.error(request, "Please select a brand, model, and enter IMEI.")
        return redirect("inventory:phone_scan_in")

    # NEW: Barcode validation (conditional)
    if has_barcode == "yes":
        if not barcode_value:
            _keep_draft()
            messages.error(request, "Barcode is required when 'Has Barcode' is Yes.")
            return redirect("inventory:phone_scan_in")

        from inventory.utils_barcodes import validate_barcode, normalize_barcode, find_by_barcode

        is_valid, error_msg = validate_barcode(barcode_value)
        if not is_valid:
            _keep_draft()
            messages.error(request, f"Invalid barcode: {error_msg}")
            return redirect("inventory:phone_scan_in")

        barcode_value = normalize_barcode(barcode_value)

        # Two different products may not share one barcode in a business.
        if find_by_barcode(barcode_value, business=business).exists():
            _keep_draft()
            messages.error(
                request,
                f"Barcode {barcode_value} is already used by another product in your business. "
                "Each barcode must be unique.",
            )
            return redirect("inventory:phone_scan_in")

    # Security: Ensure the catalog product belongs to THIS business (prevent cross-business attacks)
    try:
        catalog_product_check = PhoneProductCatalog.objects.get(
            id=int(catalog_id),
            business=business,
            is_active=True,
        )
    except (ValueError, PhoneProductCatalog.DoesNotExist):
        messages.error(request, "Invalid phone model selected or product not found in your business.")
        return redirect("inventory:phone_scan_in")

    # ---- Parse devices -------------------------------------------------
    if batch_text:
        # Batch: strict. A failed check digit is refused unless the merchant
        # confirmed the numbers are printed that way on the devices.
        lines = imei_lib.parse_batch(batch_text, allow_bad_checksum=request.POST.get("allow_bad_checksum") == "1")
    else:
        # Single phone. Accepts a scanned label carrying both IMEIs; otherwise
        # keeps the long-standing rule (digits only, last 15). The page warns
        # about a failed check digit before submitting.
        line = imei_lib.parse_device_line(f"{imei} {imei2_raw}", allow_bad_checksum=True)
        if not line.imei1:
            digits = "".join(ch for ch in imei if ch.isdigit())
            digits = digits[-15:] if len(digits) >= 15 else digits
            if len(digits) != 15:
                _keep_draft()
                messages.error(request, f"IMEI must be exactly 15 digits. Got {len(digits)} digits.")
                return redirect("inventory:phone_scan_in")
            line = imei_lib.DeviceLine(raw=imei, imei1=digits)
        lines = [line]
    if not lines:
        _keep_draft()
        messages.error(request, "Scan or type at least one IMEI.")
        return redirect("inventory:phone_scan_in")

    # Purchase cost and selling price are the merchant's own numbers. The last
    # ones entered for this model are remembered as its suggestion.
    catalog_product = catalog_product_check

    def _money(raw):
        raw = (raw or "").replace(",", "").strip()
        if not raw:
            return None
        try:
            v = Decimal(raw)
        except Exception:
            return "bad"
        return v if v >= 0 else "bad"

    cost_in = _money(request.POST.get("order_price"))
    sell_in = _money(request.POST.get("selling_price"))
    if cost_in == "bad" or sell_in == "bad":
        _keep_draft()
        messages.error(request, "Enter prices as numbers, e.g. 450000.")
        return redirect("inventory:phone_scan_in")
    order_price = cost_in if cost_in is not None else (catalog_product.default_cost_price or Decimal("0.00"))
    remember = []
    if cost_in is not None and cost_in != catalog_product.default_cost_price:
        catalog_product.default_cost_price = cost_in
        remember.append("default_cost_price")
    if sell_in is not None and sell_in != catalog_product.default_selling_price:
        catalog_product.default_selling_price = sell_in
        remember.append("default_selling_price")

    # ---- Duplicates against existing devices -----------------------------
    # An IMEI may only be IN STOCK once. A device this shop sold before
    # (returned or bought back) is restocked on its own record, so its sales
    # history stays intact. IMEIs (slot 1 or 2) are unique across Emajinet.
    _all = getattr(InventoryItem, "all_objects", InventoryItem.objects)  # unscoped: IMEIs are unique platform-wide
    numbers = imei_lib.all_numbers(lines)
    known = list(_all.filter(Q(imei__in=numbers) | Q(imei2__in=numbers)))
    restock: dict = {}
    for idx, ln in enumerate(lines):
        if ln.errors:
            continue
        mine = {it.pk: it for it in known if {it.imei, it.imei2} & {ln.imei1, ln.imei2} - {None, ""}}
        if not mine:
            continue
        if len(mine) > 1:
            ln.errors.append(f"{ln.imei1}: these IMEIs belong to two different devices already recorded.")
            continue
        existing = next(iter(mine.values()))
        if existing.business_id != business.id:
            ln.errors.append(f"IMEI {ln.imei1} is registered to another business on Emajinet. "
                             "Check the number, or contact support if this device was transferred to you.")
        elif existing.status == "IN_STOCK" and existing.is_active:
            ln.errors.append(f"IMEI {ln.imei1} is already in your stock. We never stock the same device twice.")
        else:
            restock[idx] = existing

    bad = [ln for ln in lines if ln.errors]
    if bad:
        _keep_draft()
        msgs = [e for ln in bad for e in ln.errors]
        head = msgs[0] if len(lines) == 1 else (
            f"Nothing was saved. {len(bad)} of {len(lines)} phones need attention: " + " ".join(msgs[:6])
            + (f" (+{len(msgs) - 6} more)" if len(msgs) > 6 else ""))
        messages.error(request, head)
        return redirect("inventory:phone_scan_in")

    # Get or create a Product entry for this catalog item (required by InventoryItem)
    from inventory.models import Product

    product, _ = Product.objects.get_or_create(
        brand=catalog_product.brand,
        model=catalog_product.model_name,
        variant=catalog_product.variant_label,
        defaults={
            "code": f"{catalog_product.brand}-{catalog_product.model_name}-{catalog_product.variant_label}".replace(
                " ", "-"
            ),
            "name": catalog_product.display_name,
            "cost_price": catalog_product.default_cost_price or Decimal("0.00"),
            "sale_price": catalog_product.default_selling_price or Decimal("0.00"),
        },
    )

    # Create inventory items (or restock returned/bought-back devices), all or nothing
    agent = request.user if not request.user.is_staff else None
    try:
        with transaction.atomic():
            if has_barcode == "yes" and barcode_value:
                from inventory.utils_barcodes import set_barcode

                set_barcode(product, barcode_value)
                product.save()
            if remember:
                catalog_product.save(update_fields=remember)
            for idx, ln in enumerate(lines):
                existing = restock.get(idx)
                if existing:
                    existing.product = product
                    existing.order_price = order_price
                    existing.status = "IN_STOCK"
                    existing.current_location = location
                    existing.is_active = True
                    existing.received_at = timezone.localdate()
                    existing.sold_at = None
                    existing.assigned_agent = agent
                    if ln.imei2 and not existing.imei2:
                        existing.imei2 = ln.imei2
                    existing.save()
                else:
                    InventoryItem.objects.create(
                        business=business,
                        imei=ln.imei1,
                        imei2=ln.imei2 or None,
                        product=product,
                        order_price=order_price,
                        status="IN_STOCK",
                        current_location=location,
                        is_active=True,
                        received_at=timezone.localdate(),
                        sold_at=None,
                        assigned_agent=agent,
                    )
    except IntegrityError:
        # Lost a race with another save of the same IMEI.
        _keep_draft()
        messages.error(request, "One of these IMEIs was just recorded by someone else. Nothing was saved; please check and try again.")
        return redirect("inventory:phone_scan_in")
    except Exception:
        logger.exception("phone scan-in failed for business %s", business.pk)
        _keep_draft()
        messages.error(request, "We could not save these phones. Nothing was recorded. Please try again.")
        return redirect("inventory:phone_scan_in")

    total_today = scanned_today + len(lines)
    if len(lines) == 1:
        ln = lines[0]
        extra = f" and {ln.imei2}" if ln.imei2 else ""
        messages.success(
            request,
            f"{catalog_product.display_name} (IMEI: {ln.imei1}{extra}) added to stock. {total_today} received today.",
        )
    else:
        messages.success(
            request,
            f"{len(lines)} × {catalog_product.display_name} added to stock. {total_today} received today.",
        )
    warned = [w for ln in lines for w in ln.warnings]
    if warned and batch_text:
        messages.warning(request, "Recorded with numbers that fail the IMEI check digit: " + " ".join(warned[:3]))
    return redirect("inventory:phone_scan_in")


# =============================================================================
# GAMIFIED SCAN-SELL (Phones only)
# =============================================================================
@never_cache
@login_required
@require_business
@require_role(["Manager", "Admin", "Agent"])
@require_http_methods(["GET", "POST"])
@transaction.atomic
def phone_scan_sell(request: HttpRequest) -> HttpResponse:
    """
    Gamified scan-sell page for PHONES vertical.

    Shows brand cards → in-stock models dropdown → IMEI → selling price → submit.
    Displays daily sales target progress bar and premium success screen with profit.
    """
    business = get_active_business(request)
    if not business:
        messages.error(request, "No active business selected.")
        return redirect("inventory:inventory_dashboard")

    # Only for PHONES businesses
    if getattr(business, "business_kind", None) != BusinessKind.PHONES:
        # Redirect to generic scan-sold
        return redirect("inventory:scan_sold")

    location_id = resolve_location_for_user(request)

    # Get the actual Location object (required for querying InventoryItem)
    from inventory.models import Location
    location = None
    if location_id:
        try:
            location = Location.objects.get(pk=location_id, business=business)
        except Location.DoesNotExist:
            pass

    # If no location found, ensure a default location exists (creates one if needed)
    if not location:
        location = Location.ensure_default_for_business(business)

    # --- Gamification stats: today's sales ---
    today = timezone.localdate()
    today_start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()))
    today_end = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.max.time()))

    sold_today = InventoryItem.objects.filter(
        business=business,
        status="SOLD",
        sold_at__range=(today_start, today_end),
    ).count()

    # Filter by location if available
    if location:
        sold_today = InventoryItem.objects.filter(
            business=business,
            current_location=location,
            status="SOLD",
            sold_at__range=(today_start, today_end),
        ).count()

    # Daily sales target
    daily_sales_target = 30
    sales_progress_pct = min(100, int(sold_today * 100 / daily_sales_target)) if daily_sales_target else 0

    # --- GET: Render UI ---
    if request.method == "GET":
        # Get brands available in this business's catalog
        available_brands = get_brands_for_business(business)

        # Filter PHONE_BRANDS to only those available
        brands_with_data = [
            b for b in PHONE_BRANDS if b["name"] in available_brands or b["key"].upper() in available_brands
        ]

        context = {
            "brands": brands_with_data or PHONE_BRANDS,
            "sold_today": sold_today,
            "daily_sales_target": daily_sales_target,
            "sales_progress_pct": sales_progress_pct,
            "business": business,
            "location": location,
            "active_tab": "sell",  # For base.html bottom nav highlighting
        }
        # Category selector when accessed from unified scan-sell
        if getattr(request, "_show_electronics_category_selector", False):
            context["show_category_selector"] = True
            context["scan_sell_url"] = getattr(request, "_electronics_scan_sell_url", reverse("inventory:scan_sell"))
            from inventory.views_phone_pos import stock_counts
            context["cat_counts"] = stock_counts(business)
        # Apply SSOT defaults to prevent KeyError failures
        from reports.services.context_defaults import apply_default_report_context
        context = apply_default_report_context(context)
        return render(request, "inventory/phones_scan_sell.html", context)

    # --- POST: Process sale ---
    brand_key = request.POST.get("brand", "").strip()
    imei = request.POST.get("imei", "").strip()
    selling_price_raw = request.POST.get("selling_price", "").strip()
    payment_method = request.POST.get("payment_method", "CASH").strip()

    # Basic validation
    if not (brand_key and imei and selling_price_raw):
        messages.error(request, "Please select a brand, enter IMEI, and selling price.")
        return redirect("inventory:phone_scan_sell")

    # Normalize IMEI
    imei_clean = "".join(ch for ch in imei if ch.isdigit())
    if len(imei_clean) >= 15:
        imei_clean = imei_clean[-15:]

    if len(imei_clean) != 15:
        messages.error(request, f"IMEI must be exactly 15 digits. Got {len(imei_clean)} digits.")
        return redirect("inventory:phone_scan_sell")

    # Find in-stock item (AGENTS CAN SELL ANY UNSOLD PHONE IN BUSINESS)
    # No longer filter by assigned_agent - allow agents to sell any business stock
    # A dual-SIM phone can be scanned by either of its IMEIs.
    from django.db.models import Q as _Q

    item_qs = InventoryItem.objects.filter(
        _Q(imei=imei_clean) | _Q(imei2=imei_clean),
        business=business,
        status="IN_STOCK",
        is_active=True,
    )

    if location:
        item_qs = item_qs.filter(current_location=location)

    # Use select_for_update to prevent race conditions (double-sell)
    item = item_qs.select_for_update().first()

    if not item:
        already = InventoryItem.objects.filter(
            _Q(imei=imei_clean) | _Q(imei2=imei_clean), business=business, status="SOLD"
        ).exists()
        if already:
            messages.error(request, f"IMEI {imei_clean} is already sold. A device can only be sold once; "
                                    "if it came back, receive it again first.")
        else:
            messages.error(
                request, f"IMEI {imei_clean} not found in stock. " "Please scan in the phone first or check the IMEI."
            )
        return redirect("inventory:phone_scan_sell")

    # Parse selling price
    from inventory.utils_pricing import parse_currency_input, validate_selling_price, validate_phone_selling_price

    try:
        selling_price = parse_currency_input(selling_price_raw)
        if selling_price <= 0:
            raise ValueError("Selling price must be positive")
    except (ValueError, Decimal.InvalidOperation):
        messages.error(request, f"Invalid selling price: {selling_price_raw}")
        return redirect("inventory:phone_scan_sell")

    # PHONE PRICE VALIDATION: Block suspiciously low prices
    is_valid, error_msg, suggested_price = validate_phone_selling_price(selling_price, is_blocking=True)
    if not is_valid:
        messages.error(request, error_msg)
        if suggested_price:
            # Store suggestion in session for potential UI enhancement
            request.session["price_suggestion"] = float(suggested_price)
        return redirect("inventory:phone_scan_sell")

    # Calculate profit and validate pricing intelligence
    cost = item.order_price or Decimal("0.00")
    profit = selling_price - cost

    # PRICING INTELLIGENCE: Validate and warn
    validation = validate_selling_price(
        selling_price=selling_price, cost_price=cost, product_name=item.product.name if item.product else "Phone"
    )

    # Log warnings but don't block (assistive, not policing)
    if validation["warnings"]:
        for warning in validation["warnings"]:
            messages.warning(request, warning)

    # Record the sale through the shared, atomic phone sale service: creates
    # the Sale record (commission, cash ledger, reversal history) and marks
    # the device sold. Previously this view only flipped the device to SOLD,
    # so no Sale/commission/cash entry existed and it could not be reversed.
    try:
        from inventory.services.sales import mark_item_sold

        mark_item_sold(
            code=item.imei,
            price=selling_price,
            location_id=item.current_location_id,
            user=request.user,
            payment_method=payment_method,
        )

        # Premium success message with profit
        sales_left = max(0, daily_sales_target - (sold_today + 1))
        profit_msg = f"💰 Profit: MK {profit:,.0f}" if profit > 0 else ""
        target_msg = f"🎯 {sales_left} sales away from today's target!" if sales_left > 0 else "🎉 Target reached!"

        messages.success(
            request, f"✅ Sold! {item.product or 'Phone'} (IMEI: {imei_clean}) · " f"{profit_msg} · {target_msg}"
        )

        # FIXED: Redirect to phones dashboard (not scan-sell page)
        return redirect("inventory_verticals:phones_dashboard")

    except Exception:
        logger.exception("phone scan-sell failed for business %s", business.pk)
        messages.error(request, "The sale was not recorded and the phone is still in stock. Please try again.")
        return redirect("inventory:phone_scan_sell")


@login_required
@require_business
@require_http_methods(["POST"])
def api_phone_model_add(request: HttpRequest) -> JsonResponse:
    """Add a phone model the merchant sells (any name, any RAM/ROM) to this
    business's catalog, straight from the scan-in screen."""
    business = get_active_business(request)
    from inventory.models_phone_products import ElectronicsCategory

    brand = (request.POST.get("brand") or "").strip().upper()[:50]
    model_name = " ".join((request.POST.get("model_name") or "").split())[:100]
    try:
        ram = int(request.POST.get("ram_gb") or 0)
        rom = int(request.POST.get("rom_gb") or 0)
    except ValueError:
        return JsonResponse({"ok": False, "error": "RAM and storage must be whole numbers of GB."}, status=400)
    if not brand or not model_name:
        return JsonResponse({"ok": False, "error": "Enter the model name."}, status=400)
    if not (0 < ram <= 64) or not (0 < rom <= 4096):
        return JsonResponse({"ok": False, "error": "Enter RAM (1-64 GB) and storage (1-4096 GB)."}, status=400)
    obj, created = PhoneProductCatalog.objects.get_or_create(
        business=business, category=ElectronicsCategory.PHONE, brand=brand, model_name=model_name,
        ram_gb=ram, rom_gb=rom,
        defaults={"variant_label": f"{ram}+{rom}", "is_active": True, "created_by": request.user},
    )
    if not obj.is_active:
        obj.is_active = True
        obj.save(update_fields=["is_active"])
    return JsonResponse({"ok": True, "created": created, "model": {
        "id": obj.pk, "display_name": obj.display_name,
        "default_cost_price": str(obj.default_cost_price or ""), "default_selling_price": str(obj.default_selling_price or ""),
    }})
