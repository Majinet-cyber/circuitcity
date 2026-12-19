"""
Phones "Sell" on one screen (replaces the 5-step wizard as the main way to sell).

- Shows what is actually in stock, grouped by model, with counts and prices,
  so the seller never picks blindly.
- The camera / keyboard IMEI scanner stays: scan and the phone drops into the
  sale.
- Several phones in one sale; each goes through the shared `mark_item_sold`
  service (Sale record, commission, Cash & Bank, reversible).
- Payment like liquor: cash, Airtel Money, TNM Mpamba, bank, or a split.
- Game stats use real numbers only: phones sold today, your best day, and
  your selling streak. No invented targets.
"""
from __future__ import annotations

import json
import logging
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import redirect, render
from django.utils import timezone

logger = logging.getLogger(__name__)

PAY_METHODS = ("cash", "airtel_money", "mpamba", "bank")
# Sale.payment_method / InventoryItem.payment_method only know these three.
LEGACY_METHOD = {"cash": "CASH", "bank": "BANK", "airtel_money": "MOBILE_MONEY", "mpamba": "MOBILE_MONEY"}
BRAND_COLORS = {
    "TECNO": "#2563eb", "ITEL": "#dc2626", "SAMSUNG": "#1d4ed8", "INFINIX": "#16a34a", "REDMI": "#f97316",
    "XIAOMI": "#f97316", "IPHONE": "#111827", "APPLE": "#111827", "HUAWEI": "#b91c1c", "GOOGLE PIXEL": "#059669",
    "OPPO": "#0f766e", "VIVO": "#4338ca", "NOKIA": "#1e40af", "DELL": "#007db8", "LENOVO": "#e2231a",
    "HP": "#0096d6", "ACER": "#83b81a", "ASUS": "#00529b", "MOTOROLA": "#5c92fa", "TOSHIBA": "#cc0000",
}
# Official brand marks in static/img/brands (Simple Icons / Wikimedia Commons).
BRAND_LOGOS = {
    "TECNO": "tecno", "ITEL": "itel", "SAMSUNG": "samsung", "INFINIX": "infinix", "REDMI": "xiaomi",
    "XIAOMI": "xiaomi", "IPHONE": "apple", "APPLE": "apple", "HUAWEI": "huawei", "GOOGLE PIXEL": "google",
    "GOOGLE": "google", "OPPO": "oppo", "VIVO": "vivo", "NOKIA": "nokia", "MOTOROLA": "motorola",
    "DELL": "dell", "LENOVO": "lenovo", "HP": "hp", "ACER": "acer", "ASUS": "asus",
}
CATEGORY_OF = {"LAPTOP": "laptops", "DESKTOP": "desktops"}


def brand_logo(brand: str) -> str:
    from django.templatetags.static import static

    name = BRAND_LOGOS.get((brand or "").strip().upper())
    return static(f"img/brands/{name}.svg") if name else ""


def _money(raw) -> Decimal:
    try:
        d = Decimal(str(raw or "").replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValidationError("Enter a valid price.")
    if d <= 0:
        raise ValidationError("Price must be more than zero.")
    return d.quantize(Decimal("0.01"))


def _is_manager(request, business) -> bool:
    user = request.user
    if user.is_superuser or user.is_staff:
        return True
    from tenants.models import Membership

    return Membership.objects.filter(user=user, business=business, status="ACTIVE",
                                     role__in=("MANAGER", "OWNER", "ADMIN")).exists()


def _location(request, business):
    from inventory.models import Location
    from inventory.views_phones import resolve_location_for_user

    loc_id = resolve_location_for_user(request)
    loc = Location.objects.filter(pk=loc_id, business=business).first() if loc_id else None
    return loc or Location.ensure_default_for_business(business)


def _stock_qs(business, location, manager: bool):
    from inventory.models import InventoryItem

    qs = (InventoryItem.objects.filter(business=business, is_active=True, status="IN_STOCK", sold_at__isnull=True)
          .select_related("product", "current_location"))
    # Managers sell from any shop; an agent sees their own shop's phones.
    if not manager and location is not None:
        qs = qs.filter(current_location=location)
    return qs


def stock_groups(items):
    """In-stock phones grouped by model + variant, most stock first."""
    groups: "OrderedDict[str, dict]" = OrderedDict()
    for it in items:
        p = it.product
        brand = (getattr(p, "brand", "") or "Other").strip().upper()
        model = (getattr(p, "model", "") or getattr(p, "name", "") or "Phone").strip()
        variant = (getattr(p, "variant", "") or "").strip()
        key = f"{brand}|{model}|{variant}"
        g = groups.setdefault(key, {
            "key": key, "brand": brand, "model": model, "variant": variant,
            "color": BRAND_COLORS.get(brand, "#475569"), "logo": brand_logo(brand), "cat": "phones",
            "units": [], "price": None,
        })
        price = it.selling_price or getattr(p, "sale_price", None)
        g["units"].append({
            "id": it.pk, "imei": it.imei or "", "imei2": getattr(it, "imei2", "") or "",
            "price": str(price or ""), "cost": str(it.order_price or ""),
            "shop": getattr(it.current_location, "name", "") or "",
        })
        if price and (g["price"] is None or Decimal(price) < Decimal(g["price"])):
            g["price"] = str(price)
    out = list(groups.values())
    for g in out:
        g["count"] = len(g["units"])
    out.sort(key=lambda g: (-g["count"], g["brand"], g["model"]))
    return out


def electronics_groups(items):
    """In-stock laptops / desktops grouped by catalog model, most stock first."""
    groups: "OrderedDict[str, dict]" = OrderedDict()
    for it in items:
        p = it.catalog_product
        brand = (p.brand or "Other").strip().upper()
        variant = " · ".join(x for x in (p.ram_str, p.storage_str, p.cpu) if x)
        key = f"e{p.pk}"
        g = groups.setdefault(key, {
            "key": key, "brand": brand, "model": p.model_name, "variant": variant,
            "color": BRAND_COLORS.get(brand, "#475569"), "logo": brand_logo(brand),
            "cat": CATEGORY_OF.get(str(p.category).upper(), "laptops"), "units": [], "price": None,
        })
        price = it.selling_price or p.default_selling_price
        g["units"].append({
            "id": f"e{it.pk}", "imei": it.serial_number or "", "imei2": "",
            "price": str(price or ""), "cost": str(it.order_price or ""),
            "shop": getattr(it.current_location, "name", "") or "",
        })
        if price and (g["price"] is None or Decimal(price) < Decimal(g["price"])):
            g["price"] = str(price)
    out = list(groups.values())
    for g in out:
        g["count"] = len(g["units"])
    out.sort(key=lambda g: (-g["count"], g["brand"], g["model"]))
    return out


def _electronics_qs(business, location, manager: bool):
    from inventory.models_phone_products import ElectronicsStockItem

    qs = (ElectronicsStockItem.objects.filter(business=business, is_active=True, status="IN_STOCK")
          .select_related("catalog_product", "current_location"))
    if not manager and location is not None:
        qs = qs.filter(current_location=location)
    return qs


def stock_counts(business) -> dict:
    """Units in stock per category, for the Phones / Laptops / Desktops switcher."""
    from inventory.models import InventoryItem
    from inventory.models_phone_products import ElectronicsStockItem

    out = {"phones": InventoryItem.objects.filter(business=business, is_active=True, status="IN_STOCK",
                                                  sold_at__isnull=True).count(), "laptops": 0, "desktops": 0}
    for cat, n in (ElectronicsStockItem.objects.filter(business=business, is_active=True, status="IN_STOCK")
                   .values_list("catalog_product__category").annotate(n=Count("id"))):
        key = CATEGORY_OF.get(str(cat).upper())
        if key:
            out[key] += n
    try:  # accessories are counted by quantity
        from django.db.models import Sum
        from inventory.models_accessories import AccessoryStock

        out["accessories"] = (AccessoryStock.objects.filter(business=business, product__is_active=True)
                              .aggregate(n=Sum("qty_on_hand"))["n"] or 0)
    except Exception:
        out["accessories"] = 0
    return out


def game_stats(business, user, today=None) -> dict:
    """Real selling stats for this seller: today, best day, streak."""
    from inventory.models import InventoryItem

    today = today or timezone.localdate()
    mine = InventoryItem.objects.filter(business=business, status="SOLD", sold_by=user, sold_at__isnull=False)
    since = timezone.now() - timedelta(days=120)
    per_day = dict(mine.filter(sold_at__gte=since).annotate(d=TruncDate("sold_at")).values("d")
                   .annotate(n=Count("id")).values_list("d", "n"))
    try:
        from inventory.models_phone_products import ElectronicsStockItem

        for d, n in (ElectronicsStockItem.objects.filter(business=business, status="SOLD", sold_by=user,
                                                         sold_at__gte=since)
                     .annotate(d=TruncDate("sold_at")).values("d").annotate(n=Count("id")).values_list("d", "n")):
            per_day[d] = per_day.get(d, 0) + n
    except Exception:  # pragma: no cover - table missing on very old databases
        logger.exception("electronics game stats failed")
    today_n = per_day.get(today, 0)
    best = max([n for d, n in per_day.items() if d != today] or [0])
    streak, day = 0, today if today_n else today - timedelta(days=1)
    while per_day.get(day, 0) > 0:
        streak += 1
        day -= timedelta(days=1)
    shop_today = InventoryItem.objects.filter(business=business, status="SOLD", sold_at__date=today)
    agg = shop_today.aggregate(n=Count("id"), total=Sum("selling_price"))
    if today_n and today_n > best:
        badge = "New personal best today!"
    elif best and today_n == best:
        badge = "You matched your best day. One more beats it!"
    elif best and today_n:
        badge = f"{best - today_n} more to beat your best day ({best})."
    elif streak:
        badge = f"{streak}-day selling streak. Sell one today to keep it going."
    else:
        badge = "Scan or tap a phone to make the first sale of the day."
    return {"today": today_n, "best": best, "streak": streak, "badge": badge,
            "shop_today": agg["n"] or 0, "shop_total": agg["total"] or Decimal("0")}


@login_required
def phone_pos(request):
    from inventory.business_kinds import BusinessKind
    from tenants.services.active_business import get_active_business

    business = getattr(request, "business", None) or get_active_business(request)
    if business is None:
        return redirect("dashboard:home")
    if str(getattr(business, "business_kind", "")).lower() != str(BusinessKind.PHONES).lower():
        return redirect("inventory:scan_sold")

    try:
        from inventory.phone_catalog_seed import ensure_phone_catalog

        ensure_phone_catalog(business, created_by=request.user)
    except Exception:
        logger.exception("phone catalog seeding failed for business %s", business.pk)

    manager = _is_manager(request, business)
    location = _location(request, business)

    if request.method == "POST":
        return _checkout(request, business, location, manager)

    items = list(_stock_qs(business, location, manager)[:2000])
    groups = stock_groups(items)
    extra = list(_electronics_qs(business, location, manager)[:1000])
    egroups = electronics_groups(extra)
    cats = {"phones": len(items), "laptops": 0, "desktops": 0}
    for g in egroups:
        cats[g["cat"]] += g["count"]
    last = request.session.pop("phone_pos_last", None)
    return render(request, "verticals/phones/pos.html", {
        "business": business, "location": location, "is_manager": manager,
        "groups": groups + egroups, "in_stock": len(items) + len(extra), "phones_in_stock": len(items),
        "cats": cats, "has_computers": bool(extra),
        "models_in_stock": len(groups) + len(egroups), "game": game_stats(business, request.user), "last_sale": last,
        "active_tab": "sell",
    })


def _checkout(request, business, location, manager):
    from inventory.services.sales import mark_item_sold
    from notifications.sale_receipts import sale_basket
    from inventory.utils_pricing import validate_phone_selling_price
    from wallet import payment_allocation as PA

    try:
        lines = json.loads(request.POST.get("lines") or "[]")
        if not isinstance(lines, list) or not lines:
            raise ValidationError("Add at least one phone to the sale.")
        method = (request.POST.get("payment_method") or "cash").strip().lower()
        split = request.POST.get("split") == "1"
        customer = (request.POST.get("customer_name") or "").strip()[:120]
        phone = (request.POST.get("customer_phone") or "").strip()[:30]

        stock = _stock_qs(business, location, manager)
        estock = _electronics_qs(business, location, manager)
        chosen, seen, total = [], set(), Decimal("0")
        for line in lines:
            raw = str(line.get("id") or "")
            if raw.startswith("e"):
                item = estock.filter(pk=int(raw[1:])).first()
            else:
                item = stock.filter(pk=int(raw)).first()
            if item is None:
                raise ValidationError("One of the phones is no longer in stock. Refresh and try again.")
            ident = (type(item).__name__, item.pk)
            if ident in seen:
                continue
            seen.add(ident)
            price = _money(line.get("price"))
            ok, err, _ = validate_phone_selling_price(price, is_blocking=True)
            if not ok:
                raise ValidationError(err)
            chosen.append((item, price))
            total += price

        if split:
            amounts = {m: request.POST.get(f"pay_{m}") for m in PA_FIELDS}
            alloc = PA.validate(total, amounts, customer_name=customer, customer_phone=phone)
        else:
            if method not in PAY_METHODS:
                raise ValidationError("Choose how the customer paid.")
            alloc = PA.single(total, method)
        if alloc.credit:
            raise ValidationError("Phones are not sold on credit here. Use Dealer Credit for that.")

        # Spread each method across the phones in order, so every Sale carries
        # its own exact split and the totals still match.
        remaining = dict(alloc.parts)
        profit = Decimal("0")
        with transaction.atomic(), sale_basket():
            for item, price in chosen:
                need, parts = price, {}
                for m in PAY_METHODS:
                    take = min(need, remaining.get(m, Decimal("0")))
                    if take > 0:
                        parts[m] = take
                        remaining[m] -= take
                        need -= take
                primary = max(parts, key=lambda m: parts[m])
                if not hasattr(item, "imei"):
                    _sell_computer(request, business, item, price, parts, LEGACY_METHOD[primary], customer, phone)
                    profit += price - (item.order_price or Decimal("0"))
                    continue
                mark_item_sold(code=item.imei, price=price, location_id=item.current_location_id or location.pk,
                               user=request.user, payment_method=LEGACY_METHOD[primary], payments=parts,
                               customer_name=customer, customer_phone=phone)
                profit += price - (item.order_price or Decimal("0"))
        request.session["phone_pos_last"] = {
            "count": len(chosen), "total": str(total), "profit": str(profit) if manager else "",
            "method": " + ".join(lbl for lbl, _ in alloc.breakdown()),
            "names": [str(getattr(i, "product", None) or getattr(i, "catalog_product", None) or "Item")
                      for i, _ in chosen][:4],
        }
        return redirect("inventory:phone_pos")
    except (ValidationError, ValueError, TypeError) as e:
        msg = "; ".join(getattr(e, "messages", None) or [str(e)])
        messages.error(request, f"Sale not saved. {msg}")
        return redirect("inventory:phone_pos")


def _sell_computer(request, business, item, price, parts, legacy_method, customer, phone):
    """Sell one laptop / desktop: lock it, mark SOLD, record how it was paid."""
    from inventory.models_phone_products import ElectronicsStockItem
    from wallet import payment_allocation as PA

    unit = ElectronicsStockItem.objects.select_for_update().get(pk=item.pk, business=business)
    if unit.status != "IN_STOCK" or not unit.is_active:
        raise ValidationError("One of the laptops / desktops was just sold. Refresh and try again.")
    unit.status = "SOLD"
    unit.sold_at = timezone.now()
    unit.sold_by = request.user
    unit.selling_price = price
    unit.payment_method = legacy_method
    unit.save(update_fields=["status", "sold_at", "sold_by", "selling_price", "payment_method", "updated_at"])
    PA.record(business, f"sale:ElectronicsStockItem:{unit.pk}",
              PA.validate(price, parts, customer_name=customer, customer_phone=phone),
              created_by=request.user, category="Laptop / desktop sale")


PA_FIELDS = PAY_METHODS
