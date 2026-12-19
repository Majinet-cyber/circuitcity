# --- PART 1/3 START (inventory/views.py) ---# --- PART 1/3 â€” circuitcity/inventory/views.py ---

from __future__ import annotations

import csv
import json
import logging
import math

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse

from .forms import MerchProductForm, MerchUnitPriceFormSet
from .models import BusinessKind
from .utils import get_invite_token, invite_join_url

logger = logging.getLogger(__name__)


# ------------------------------
# Helpers (keep above all views)
# ------------------------------
def _wants_json(request):
    """Return True only if JSON was explicitly requested."""
    if request.GET.get("as") == "json":
        return True
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


from datetime import date, datetime, time, timedelta  # NOTE: keep 'time' for wallet calc in Part 2
from decimal import Decimal
from functools import wraps
from urllib.parse import urlencode

# ORM bits for subqueries/annotations
from django.db.models import BooleanField, Exists, OuterRef, Q, Subquery, Value
from django.urls import reverse
from django.utils.translation import gettext as _

from .api import predictions_summary as api_predictions
from .forms import MerchProductForm, MerchUnitPriceFormSet

# --- Safe, module-level binding so functions can read Sale without shadowing
try:
    from sales.models import Sale as Sale  # noqa: F401
except Exception:
    Sale = None  # type: ignore
    # ----- Optional Sales models (Order / OrderItem) -------------------
    try:
        from sales.models import Order, OrderItem  # type: ignore
    except Exception:
        Order = None  # type: ignore[assignment]
        OrderItem = None  # type: ignore[assignment]

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta

# === HOTFIX: active business + default location helpers (non-breaking) ========
# (Additive only; does not replace your existing helpers. Double-underscore
#  names avoid collisions. The decorator is defined here so it's available
#  before it is used further down in the file.)
from functools import wraps as _wraps_hotfix

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator

# add near top of file
from django.db import IntegrityError, connection, transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.exceptions import TemplateDoesNotExist
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from sales.models import Sale  # if not already imported
from tenants.utils import require_business, require_role

from .models import InventoryItem
from .utils_status import mark_item_sold  # <— use your canonical updater

# --- add near the top of inventory/views.py (after imports) ---


try:
    # Prefer your existing helpers if present
    from tenants.utils import get_active_business  # or circuitcity.tenants.utils
except Exception:
    get_active_business = None

# If you have a Location model in tenants (or inventory) import it:
try:
    from tenants.models import Location
except Exception:
    Location = None

# --- Header counters computed from the single source of truth ---
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import Coalesce

# if not already imported:
from .scope import active_scope, get_inventory_model, stock_queryset_for_request


def _inventory_header_stats(request):
    """
    Returns dict with counters for the four header badges, computed
    from the same queryset as the table so numbers always match.
    """
    Model = get_inventory_model()
    if Model is None:
        return {"in_stock_count": 0, "sold_count": 0, "sum_order": Decimal("0.00"), "sum_selling": Decimal("0.00")}

    # 1) "In stock" and sums are from the canonical stock queryset
    qs = stock_queryset_for_request(request)

    sums = qs.aggregate(
        sum_order=Coalesce(Sum("order_price"), Decimal("0.00")),
        sum_selling=Coalesce(Sum("selling_price"), Decimal("0.00")),
    )
    in_stock_count = qs.count()

    # 2) "Sold" uses the same business/location scope, but with 'sold' filter
    biz_id, loc_id = active_scope(request)
    base = getattr(Model, "_base_manager", Model.objects).all()

    # scope by business
    try:
        if biz_id is not None:
            try:
                base = base.filter(business_id=biz_id)
            except Exception:
                base = base.filter(business__id=biz_id)
    except Exception:
        pass

    # scope by location (prefer current_location)
    try:
        loc_fields = {f.name for f in Model._meta.get_fields()}
    except Exception:
        loc_fields = set()
    if loc_id is not None:
        for fk in ("current_location", "location", "store", "branch"):
            if fk in loc_fields or f"{fk}_id" in loc_fields:
                try:
                    base = base.filter(**{f"{fk}_id": loc_id})
                except Exception:
                    base = base.filter(**{fk: loc_id})
                break

    # sold filter (cover common schemas)
    if "sold_at" in loc_fields:
        sold_qs = base.exclude(sold_at__isnull=True)
    elif "status" in loc_fields:
        sold_qs = base.filter(status__iexact="sold")
    elif "available" in loc_fields:
        sold_qs = base.filter(available=False)
    else:
        sold_qs = base.none()

    sold_count = sold_qs.count()

    # expose with multiple keys to be template-friendly
    return {
        "in_stock": in_stock_count,
        "in_stock_count": in_stock_count,
        "sold": sold_count,
        "sold_count": sold_count,
        "sum_order": sums["sum_order"] or Decimal("0.00"),
        "sum_selling": sums["sum_selling"] or Decimal("0.00"),
    }


# --- Add if these imports are not already present ---
# TextChoices you added (PHARMACY, PHONES, LIQUOR, etc.)


def _detect_kind(business: Business) -> str | None:
    """
    Return a normalized business kind string that matches BusinessKind values.
    Tries a few common field names on your Business model.
    """
    if not business:
        return None
    for attr in ("kind", "business_kind", "industry", "category", "type"):
        val = getattr(business, attr, None)
        if val:
            return str(val)
    return None


@login_required
def merch_add_router(request):
    """
    One URL that decides WHICH 'Add Products' form to render based on the active business.
    """
    biz = getattr(request, "business", None)
    if not biz:
        # No active business selected â†’ send user to chooser
        return redirect("tenants:choose_business")

    kind = _detect_kind(biz)

    # Map business kind â†’ template
    template_map = {
        BusinessKind.PHARMACY: "inventory/add_product_pharmacy.html",
        BusinessKind.PHONES: "inventory/add_product_phones.html",
        BusinessKind.LIQUOR: "inventory/add_product_liquor.html",
        # If you have a separate TextChoice for clothing, add it; otherwise treat as 'grocery' fallback
        "clothing": "inventory/add_product_clothing.html",
        BusinessKind.GROCERY: "inventory/add_product_clothing.html",  # change if you have a dedicated grocery template
    }

    template = template_map.get(kind) or "inventory/add_product_clothing.html"

    ctx = {
        "page_title": "Add Products",
        "business": biz,
        "BUSINESS_KIND": kind,
    }
    return render(request, template, ctx)


def _ensure_active_business_and_location(request):
    """
    Ensure request has an active business (and pick a default location).
    - If user has exactly one membership, pick it (your URL shim already tries this,
      but this makes the view self-contained).
    - Pick active_location if set; else first active Location for the business.
    Returns (business, location) or (None, None) if not resolvable.
    """
    biz = getattr(request, "active_business", None)
    loc = getattr(request, "active_location", None)

    # Try central helper if available
    if not biz and callable(get_active_business):
        try:
            biz = get_active_business(request)
        except Exception:
            biz = None

    # Fallback: single membership auto-select (mirrors your cc.urls logic)
    if not biz:
        try:
            from tenants.models import Business, BusinessMembership  # noqa

            qs = BusinessMembership.objects.filter(user=request.user)
            for f in ("is_active", "active", "accepted"):
                if f in [fld.name for fld in BusinessMembership._meta.fields]:
                    try:
                        qs = qs.filter(**{f: True})
                    except Exception:
                        pass
            if qs.count() == 1:
                m = qs.first()
                biz = getattr(m, "business", None)
                if biz:
                    request.active_business = biz
                    request.session["active_business_id"] = getattr(biz, "id", None)
                    request.session["biz_id"] = getattr(biz, "id", None)
        except Exception:
            pass

    # Choose a location automatically if missing
    if biz and not loc and Location:
        try:
            # Prefer default location, fallback to any location
            loc = (
                Location.objects.filter(business=biz, is_default=True).first()
                or Location.objects.filter(business=biz).order_by("name").first()
            )
            if loc:
                request.active_location = loc
                request.active_location_id = getattr(loc, "id", None)
        except Exception:
            pass

    return biz, loc


# --- Example: Scan IN view (adapt to your projectâ€™s view name) ---

# --- Example: Scan SOLD view gets the same treatment ---

# ---------------- Business/Store auto-select helpers ----------------
from django.contrib import messages
from django.shortcuts import redirect
from django.utils import timezone


def _resolve_default_location_id(request):
    """
    Returns a location id to use when nothing is chosen yet:
      1) session['active_location_id']
      2) request.user.agent_profile.location_id (if present)
      3) business default (if present)
      4) first Location id for this business
    """
    # 1) session
    sid = request.session.get("active_location_id")
    if sid:
        return sid

    # 2) agent home
    try:
        ap = getattr(request.user, "agent_profile", None)
        if ap and ap.location_id:
            return ap.location_id
    except Exception:
        pass

    # 3) business default, then 4) first for business
    try:
        biz = getattr(request, "business", None) or getattr(request, "active_business", None)
        if biz:
            default = Location.default_for(biz.id)
            if default:
                return default.id
    except Exception:
        pass

    # Last fallback: any location at all
    first = Location.objects.values_list("id", flat=True).first()
    if first:
        return first
    return None


def with_active_location(view):
    """Decorator: sets request.active_location(_id) and persists to session."""

    @wraps(view)
    def _wrapped(request, *args, **kwargs):
        lid = _resolve_default_location_id(request)
        request.active_location_id = lid
        request.active_location = Location.objects.filter(id=lid).first() if (Location and lid) else None
        if lid:
            request.session["active_location_id"] = lid
        return view(request, *args, **kwargs)

    return _wrapped


def _get_active_business(request):
    # 1) already attached by middleware or prior selection?
    biz = getattr(request, "business", None)
    if biz:
        return biz

    # 2) session?
    biz_id = request.session.get("active_business_id")
    if biz_id:
        from tenants.models import Business  # adjust path if different

        try:
            biz = Business.objects.get(pk=biz_id, is_active=True)
            request.business = biz
            return biz
        except Business.DoesNotExist:
            pass

    # 3) auto-pick for manager: first active business they manage
    user = request.user
    if user.is_authenticated:
        from tenants.models import Business  # adjust path if different

        biz = (
            Business.objects.filter(is_active=True, managers=user)  # or owners=user depending on your schema
            .order_by("name")
            .first()
        )
        if biz:
            request.business = biz
            request.session["active_business_id"] = biz.id
            return biz

    return None


from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .models import BusinessKind


@login_required
def merch_add_router(request):
    """
    One URL that decides WHICH 'Add Products' form to render based on the active business.
    """
    biz = getattr(request, "business", None)
    if not biz:
        return redirect("tenants:choose_business")

    # try several field names on your Business model
    kind = None
    for attr in ("kind", "business_kind", "industry", "category", "type"):
        v = getattr(biz, attr, None)
        if v:
            kind = str(v)
            break

    template_map = {
        BusinessKind.PHARMACY: "inventory/add_product_pharmacy.html",
        BusinessKind.PHONES: "inventory/add_product_phones.html",
        BusinessKind.LIQUOR: "inventory/add_product_liquor.html",
        # if you have a dedicated clothing TextChoice, add it; otherwise use clothing as grocery fallback
        "clothing": "inventory/add_product_clothing.html",
        BusinessKind.GROCERY: "inventory/add_product_clothing.html",
    }
    template = template_map.get(kind) or "inventory/add_product_clothing.html"

    # Router logging removed to avoid console spam
    # Use DEBUG logging if needed: logger.debug("merch_add_router: kind=%s", kind)

    ctx = {
        "page_title": "Add Products",
        "BUSINESS_KIND": kind,
        "business": biz,
    }
    return render(request, template, ctx)


def _require_active_business(request):
    """
    Attach/choose a business for this request, or show error + redirect.

    GUARD: To avoid redirect loops, redirect to choose-business page instead of dashboard:home
    when no active business is found.
    """
    biz = _get_active_business(request)
    if not biz:
        messages.error(request, "No active business selected. Switch business and try again.")
        # Redirect to choose-business to avoid loops (dashboard:home also needs a business)
        try:
            from django.urls import NoReverseMatch, reverse

            try:
                return redirect(reverse("tenants:choose_business"))
            except NoReverseMatch:
                return redirect("/tenants/choose/")
        except Exception:
            return redirect("/tenants/choose/")
    return None  # OK


def __active_business_id(request):
    """
    Resolve active business id using your existing _get_active_business helper,
    which sometimes returns (biz, id) and sometimes a biz. Falls back to session.
    """
    bid = None
    try:
        res = _get_active_business(request)
        if isinstance(res, tuple) and len(res) == 2:
            _, bid = res
        else:
            bid = getattr(res, "id", None)
    except Exception:
        pass
    if not bid:
        bid = request.session.get("active_business_id")
    if bid:
        request.session["active_business_id"] = bid
    return bid


# Ensure Django views return HttpResponse, not tuples
from functools import wraps

from django.http import HttpResponseBase


def __default_location_id(request):
    """
    Priority:
      1) ?location=<id>
      2) session['active_location_id']
      3) default_location_for_request(request) (your function)
      4) None (no fallback to random store)
    """
    lid = request.GET.get("location")
    if lid and str(lid).isdigit():
        lid = int(lid)
        request.session["active_location_id"] = lid
        return lid

    lid = request.session.get("active_location_id")
    if lid:
        return lid

    try:
        loc = default_location_for_request(request)
        if loc:
            lid = getattr(loc, "pk", getattr(loc, "id", None))
            if lid:
                request.session["active_location_id"] = lid
                return lid
    except Exception:
        pass
    return None


def __apply_scope(qs, request):
    """
    Apply business + location filters to any queryset, supporting either
    `location/current_location` and optional `business` FKs.
    Uses *only* the helpers above; does not change your other functions.
    """
    try:
        fields = {f.name for f in qs.model._meta.get_fields()}
    except Exception:
        fields = set()

    # Business
    bid = __active_business_id(request)
    if bid and (("business" in fields) or ("business_id" in fields)):
        qs = qs.filter(business_id=bid)

    # Location
    lid = __default_location_id(request)
    if lid:
        if ("location_id" in fields) or ("location" in fields):
            qs = qs.filter(location_id=lid)
        elif ("current_location_id" in fields) or ("current_location" in fields):
            qs = qs.filter(current_location_id=lid)

    return qs


# Define with_active_location early so decorators below can use it.
try:
    with_active_location  # type: ignore[name-defined]
except NameError:

    def with_active_location(view):
        """
        Decorator: sets request.active_location(_id) using the same rules
        as stock_list. Name matches your existing decorator to avoid template edits.
        """

        @_wraps_hotfix(view)
        def _wrapped(request, *args, **kwargs):
            lid = __default_location_id(request)
            request.active_location_id = lid
            try:
                # Location may not yet be imported at this point; guard it.
                from .models import Location as _LocModel

                loc = _LocModel.objects.filter(id=lid).first() if (lid) else None
            except Exception:
                loc = None
            request.active_location = loc
            return view(request, *args, **kwargs)

        return _wrapped


# === END HOTFIX ===============================================================
# inventory/views.py
from decimal import Decimal

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone

try:
    from sales.models import Sale
except Exception:
    Sale = None  # keep app import-safe


def _json_ok(data, **extra):
    out = {"ok": True, "data": data}
    out.update(extra)
    return JsonResponse(out)


def _json_err(msg, status=400):
    return JsonResponse({"ok": False, "error": msg}, status=status)


def _to_decimal(x, default=Decimal("0")):
    try:
        if x is None or str(x).strip() == "":
            return default
        return Decimal(str(x))
    except Exception:
        return default


# --- Role helper import (safe) ----------------------------------------
try:
    from accounts.utils import user_is_manager  # type: ignore[attr-defined]
except Exception:  # pragma: no cover

    def user_is_manager(user) -> bool:  # type: ignore[no-redef]
        if not getattr(user, "is_authenticated", False):
            return False
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return True
        try:
            return user.groups.filter(name__in=["Manager", "Admin"]).exists()
        except Exception:
            return False


# --- Optional Business model (safe) ----------------------------------
try:
    from tenants.models import Business  # type: ignore
except Exception:  # pragma: no cover
    Business = None  # graceful fallback when multi-tenant app is absent

# OTP alias: when ENABLE_2FA=1 use django-otp, else fall back to login_required
try:
    if getattr(settings, "ENABLE_2FA", False):
        from django_otp.decorators import otp_required  # type: ignore
    else:
        raise ImportError
except Exception:  # pragma: no cover
    from django.contrib.auth.decorators import login_required as otp_required  # type: ignore

# Forms
from .forms import InventoryItemForm, ScanInForm, ScanSoldForm

# Inventory models
from .models import InventoryAudit, InventoryItem, Location, Product, TimeLog, WarrantyCheckLog

# ---- Safe model imports (no booleans!) ----
InventoryItem = Stock = Product = AuditLog = Location = Sale = None

try:
    # adjust import paths to match your project
    from .models import AuditLog as _AuditLog
    from .models import InventoryItem as _InventoryItem
    from .models import Location as _Location
    from .models import Product as _Product
    from .models import Stock as _Stock

    InventoryItem, Stock, Product, AuditLog, Location = _InventoryItem, _Stock, _Product, _AuditLog, _Location
except Exception:
    pass

try:
    # if Sale lives in a different app, fix the dotted path
    from sales.models import Sale as _Sale

    Sale = _Sale
except Exception:
    pass

# Wallet models live in the wallet app (safe import)
try:
    from wallet.models import WalletTransaction  # type: ignore
except Exception:  # pragma: no cover
    WalletTransaction = None  # graceful fallback

# Sales (safe import; used to record a sale on mark-sold)
try:
    from sales.models import Sale  # type: ignore
except Exception:  # pragma: no cover
    Sale = None

# Admin Purchase Orders (wallet app)
try:
    from wallet.models import AdminPurchaseOrder, AdminPurchaseOrderItem  # type: ignore
except Exception:  # pragma: no cover
    AdminPurchaseOrder = None
    AdminPurchaseOrderItem = None

# Cache version (signals may bump this). Safe fallback.
try:
    from .cache_utils import get_dashboard_cache_version
except Exception:  # pragma: no cover

    def get_dashboard_cache_version() -> int:
        return 1


User = get_user_model()

# ------------------------------------------------------------------
# Warranty lookups DISABLED: do NOT import warranty.py or requests.
# ------------------------------------------------------------------
_WARRANTY_LOOKUPS_DISABLED = True


# -----------------------
# Role helpers
# -----------------------
def is_manager_like(user) -> bool:
    if getattr(user, "is_staff", False):
        return True
    try:
        manager_group_names = set(getattr(settings, "ROLE_GROUP_MANAGER_NAMES", ["Manager", "Admin"]))
    except Exception:
        manager_group_names = {"Manager", "Admin"}
    return user.groups.filter(name__in=manager_group_names).exists()


# ---- safe imports used by helpers ----
try:
    from tenants.utils import default_location_for_request
    from tenants.utils import user_is_admin as _utils_is_admin
    from tenants.utils import user_is_manager as _utils_is_manager
except Exception:

    def default_location_for_request(_request):
        return None

    def _utils_is_manager(_u):
        return False

    def _utils_is_admin(_u):
        return False


def _user_home_location(user):
    def _effective_default_location(request):
        """
        Return a default Location strictly within the *active business*:
          1) user's profile.home_location if it belongs to the active business
          2) otherwise the first location in the active business (prefer 'is_default' / 'is_primary' if present)
          3) otherwise None (no misleading global fallback like 'Area 25, Dwenza')
        """
        # Which FK does InventoryItem use for a location?
        loc_field = (
            "current_location"
            if _model_has_field(InventoryItem, "current_location")
            else ("location" if _model_has_field(InventoryItem, "location") else None)
        )
        if not loc_field:
            return None

        try:
            f = InventoryItem._meta.get_field(loc_field)
            Loc = getattr(getattr(f, "remote_field", None), "model", None)
        except Exception:
            Loc = None
        if Loc is None:
            return None

        # Active business id
        biz, biz_id = _require_active_business(request)

        # 1) user home_location only if it belongs to active business
        try:
            home = _user_home_location(request.user)
            if home and _obj_belongs_to_active_business(home, request):
                return home
        except Exception:
            pass

        # 2) some location inside the active business
        try:
            qs = Loc.objects.all()
            if biz_id:
                qs = qs.filter(**_biz_filter_kwargs(Loc, biz_id))
            # Prefer any boolean default flag if your model has it
            order = []
            for flag in ("is_default", "is_primary", "default"):
                if _model_has_field(Loc, flag):
                    order.append(f"-{flag}")
                    break
            order += ["name", "pk"]  # stable, readable ordering
            qs = qs.order_by(*order)
            return qs.first()
        except Exception:
            return None

    # views.py (top-level helper used by scan_in / scan_sold / update_stock)

    def _effective_default_location(request):
        """
        Pick the correct default store/location for the current user & active business.
        Priority:
          1) The user's home/store (_user_home_location)
          2) Location for the active business flagged is_default=True
          3) Location whose name == business name
          4) First location that belongs to the active business
        """

        # Figure out which model is used for the InventoryItem's location FK
        def _get_location_model():
            if _model_has_field(InventoryItem, "current_location"):
                f = InventoryItem._meta.get_field("current_location")
            elif _model_has_field(InventoryItem, "location"):
                f = InventoryItem._meta.get_field("location")
            else:
                return None
            return getattr(getattr(f, "remote_field", None), "model", None)

        Loc = _get_location_model()
        if not Loc:
            return None

        # Active business scope
        biz, biz_id = _require_active_business(request)
        qs = Loc.objects.all()
        if biz_id and hasattr(Loc, "business"):
            qs = qs.filter(**_biz_filter_kwargs(Loc, biz_id))

        if not qs.exists():
            return None

        # 1) user's home/store if it belongs to this business
        home = _user_home_location(request.user)
        if home and qs.filter(pk=getattr(home, "pk", getattr(home, "id", None))).exists():
            return home

        # 2) business default flag
        if _model_has_field(Loc, "is_default"):
            loc = qs.filter(is_default=True).order_by("id").first()
            if loc:
                return loc

        # 3) name matches business
        biz, _ = _get_active_business(request)
        if biz and _model_has_field(Loc, "name"):
            loc = qs.filter(name__iexact=getattr(biz, "name", "")).first()
            if loc:
                return loc

        # 4) final fallback â€“ first for the business
        return qs.order_by("id").first()

    """
    Best-effort 'home' location for a user.
    If you have profile.home_location, we use it; otherwise None.
    """
    try:
        prof = getattr(user, "profile", None)
        loc = getattr(prof, "home_location", None)
        if getattr(loc, "id", None) is not None:
            return loc
    except Exception:
        pass
    return None


def _is_manager_or_admin(user):
    """
    Treat platform admins, managers, Django staff and superusers as managers/admins.
    """
    try:
        if getattr(user, "is_superuser", False):
            return True
        if _utils_is_admin(user) or _utils_is_manager(user):
            return True
        if getattr(user, "is_staff", False):
            return True
        prof = getattr(user, "profile", None)
        if getattr(prof, "is_manager", False):
            return True
    except Exception:
        pass
    return False


# --- Permissions: safe imports + fallbacks -----------------------------------
from django.contrib.auth.decorators import user_passes_test


def _in_groups(user, names):
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    return user.groups.filter(name__in=names).exists()


try:
    # optional centralization if you created tenants/roles.py earlier
    from circuitcity.tenants.roles import is_auditor, is_manager_or_admin, is_store_clerk
except Exception:
    is_auditor = lambda u: _in_groups(u, ["Auditor", "Finance", "Admin"])
    is_manager_or_admin = lambda u: _in_groups(u, ["Manager", "Admin"])
    is_store_clerk = lambda u: _in_groups(u, ["Clerk", "Seller", "Manager", "Admin"])

# Existing decorators (used by other views)
_is_auditor = user_passes_test(is_auditor)
_is_manager_or_admin = user_passes_test(is_manager_or_admin)
_is_store_clerk = user_passes_test(is_store_clerk)


# NEW: who can view *all* time logs? (managers, finance, admins)
def _pred_can_view_all(user):
    # allow Django permission too, if you've granted it in admin
    has_perm = user.has_perm("inventory.view_timelog") if user.is_authenticated else False
    return has_perm or _in_groups(user, ["Manager", "Finance", "Admin"])


_can_view_all = user_passes_test(_pred_can_view_all)


# -----------------------
# JSON helpers / safe API wrapper
# -----------------------
def json_ok(payload=None, **extra):
    data = {"ok": True}
    if payload:
        data.update(payload)
    if extra:
        data.update(extra)
    return JsonResponse(data)


# ---- SAFE calendar window helper (no WSGIRequest usage) ----
from datetime import date, datetime
from datetime import time as dtime
from datetime import timedelta

from django.utils import timezone


def _get_preset_window_safe(request, default_preset: str = "month"):
    """
    Returns (range_preset, day_str, start_dt, end_dt)
    range_preset: 'month' | '7d' | 'all' | 'day'
    start_dt/end_dt: timezone-aware datetimes or None
    """
    qs = request.GET
    range_preset = (qs.get("range") or default_preset).strip().lower()
    day_str = qs.get("day")

    now = timezone.now()
    today = timezone.localdate()

    start_dt = end_dt = None

    if range_preset == "day":
        try:
            day_obj = datetime.strptime(day_str, "%Y-%m-%d").date() if day_str else today
        except Exception:
            day_obj = today
        start_dt = timezone.make_aware(datetime.combine(day_obj, dtime.min))
        end_dt = timezone.make_aware(datetime.combine(day_obj, dtime.max))

    elif range_preset == "7d":
        start_dt = now - timedelta(days=7)
        end_dt = now

    elif range_preset == "all":
        start_dt = None
        end_dt = None

    else:  # default month
        month_start = today.replace(day=1)
        start_dt = timezone.make_aware(datetime.combine(month_start, dtime.min))
        end_dt = now
        range_preset = "month"

    return range_preset, (day_str or None), start_dt, end_dt


# ---- SAFE calendar window helper (no WSGIRequest usage) ----
from datetime import date, datetime
from datetime import time as dtime
from datetime import timedelta

from django.utils import timezone


def _get_preset_window_safe(request, default_preset: str = "month"):
    """
    Returns (range_preset, day_str, start_dt, end_dt)
    start_dt/end_dt are tz-aware datetimes or None for 'all'.
    """
    qs = request.GET
    range_preset = (qs.get("range") or default_preset).strip().lower()
    day_str = qs.get("day")

    now = timezone.now()
    today = timezone.localdate()
    start_dt = end_dt = None

    if range_preset == "day":
        try:
            day_obj = datetime.strptime(day_str, "%Y-%m-%d").date() if day_str else today
        except Exception:
            day_obj = today
        start_dt = timezone.make_aware(datetime.combine(day_obj, dtime.min))
        end_dt = timezone.make_aware(datetime.combine(day_obj, dtime.max))
    elif range_preset == "7d":
        start_dt = now - timedelta(days=7)
        end_dt = now
    elif range_preset == "all":
        start_dt = None
        end_dt = None
    else:  # default: month
        month_start = today.replace(day=1)
        start_dt = timezone.make_aware(datetime.combine(month_start, dtime.min))
        end_dt = now
        range_preset = "month"

    return range_preset, (day_str or None), start_dt, end_dt


# >>> HARD OVERRIDE any bad implementation imported earlier
get_preset_window = _get_preset_window_safe
# <<<


def json_err(message, status=400, **extra):
    data = {"ok": False, "error": str(message)}
    if extra:
        data.update(extra)
    return JsonResponse(data, status=status)


def safe_api(fn):
    @wraps(fn)
    def _wrap(request, *args, **kwargs):
        try:
            return fn(request, *args, **kwargs)
        except PermissionError as e:
            return json_err(e, status=403)
        except ValueError as e:
            return json_err(e, status=400)
        except Exception as e:
            return json_err(f"Unexpected error: {e}", status=500)

    return _wrap


# --- Role helper import (safe fallbacks) -------------------------------------
from django.contrib.auth.decorators import user_passes_test


def _in_groups(user, names: list[str]) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    # superusers always pass
    if getattr(user, "is_superuser", False):
        return True
    return user.groups.filter(name__in=names).exists()


try:
    # If you have a central roles module, greatâ€”use it.
    # Adjust the import path to wherever your project keeps role predicates.
    from circuitcity.tenants.roles import is_auditor as _pred_is_auditor
    from circuitcity.tenants.roles import is_manager_or_admin as _pred_is_manager_or_admin
    from circuitcity.tenants.roles import is_store_clerk as _pred_is_store_clerk
except Exception:
    # Fallbacks so the app never breaks if the roles module is missing
    def _pred_is_auditor(user):
        # allow Finance/Auditor/Admin to read audit-y pages
        return _in_groups(user, ["Auditor", "Finance", "Admin"])

    def _pred_is_manager_or_admin(user):
        return _in_groups(user, ["Manager", "Admin"])

    def _pred_is_store_clerk(user):
        return _in_groups(user, ["Clerk", "Seller", "Manager", "Admin"])


# Expose decorators used throughout the file (these names were causing NameError)
_is_auditor = user_passes_test(_pred_is_auditor)
_is_manager_or_admin = user_passes_test(_pred_is_manager_or_admin)
_is_store_clerk = user_passes_test(_pred_is_store_clerk)
# inventory/views.py (near the other imports)
try:
    from tenants.utils import user_is_admin, user_is_manager
except Exception:
    # ultra-defensive fallbacks so the view never crashes if tenants.utils is unavailable
    def user_is_admin(u):
        return bool(getattr(u, "is_superuser", False) or getattr(u, "is_staff", False))

    def user_is_manager(u):
        return user_is_admin(u)


def _is_manager_or_admin(user):
    """Return True if user is a platform admin, manager, or superuser."""
    try:
        if not getattr(user, "is_authenticated", False):
            return False
        return bool(getattr(user, "is_superuser", False) or user_is_admin(user) or user_is_manager(user))
    except Exception:
        return False


# ---- Safe imports used by helpers (place near other imports) ----
try:
    from tenants.utils import default_location_for_request
except Exception:
    # ultra-defensive fallback: if tenants.utils isn't loaded yet
    def default_location_for_request(_request):
        return None


# ---- Guard: ensure Django views return HttpResponse, not tuples ----------
from functools import wraps

# If you have a Location model, we don't need to import it here for this helper.
# The view already falls back to default_location_for_request(request).
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBase
from django.views.decorators.cache import never_cache


def _enforce_http_response(viewfunc):
    @wraps(viewfunc)
    def _inner(request, *args, **kwargs):
        rv = viewfunc(request, *args, **kwargs)
        if isinstance(rv, tuple):
            # Common accident: (HttpResponse, None) or a trailing comma.
            first_http = next((x for x in rv if isinstance(x, HttpResponseBase)), None)
            if first_http is not None:
                return first_http
            raise TypeError(f"{viewfunc.__name__} returned a tuple; Django views must return HttpResponse.")
        return rv

    return _inner


import logging
import re
from decimal import Decimal
from typing import Any, Dict, Optional, Tuple

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import get_template
from django.views.decorators.cache import never_cache

# circuitcity/inventory/views.py


# ---------------------------------------------------------------------------
# Safe/lazy imports (never hard-crash at import time)
# ---------------------------------------------------------------------------
try:
    from tenants.utils import get_active_business  # canonical tenant picker
except Exception:  # pragma: no cover

    def get_active_business(_request):  # type: ignore
        return None


try:
    from .models import InventoryItem, Location, Product  # type: ignore
except Exception:  # pragma: no cover
    InventoryItem = None  # type: ignore
    Product = None  # type: ignore
    Location = None  # type: ignore


log = logging.getLogger(__name__)


# =============================================================================
# Small helpers (IMEI normalization, safe params, etc.)
# =============================================================================
def _digits(raw: Optional[str | int]) -> str:
    if raw is None:
        return ""
    return re.sub(r"\D+", "", str(raw))


def _normalize_code(raw: Optional[str]) -> str:
    """
    Normalize scanned codes.
      • If 15+ digits present → keep last 15 (IMEI semantics)
      • Else uppercase trimmed string
    """
    if not raw:
        return ""
    s = str(raw).strip()
    d = _digits(s)
    if len(d) >= 15:
        return d[-15:]
    return s.upper()


def _hasf(model, name: str) -> bool:
    try:
        return any(f.name == name for f in model._meta.get_fields())
    except Exception:
        return False


def _sum(qs, names: tuple[str, ...]) -> Decimal:
    for n in names:
        if n and _hasf(Model := qs.model, n):
            try:
                v = qs.aggregate(_t=Sum(n))["_t"]
                return Decimal(v or 0)
            except Exception:
                continue
    return Decimal("0")


def _sold_status_key(model) -> str:
    """
    Return the 'SOLD' key from a model.STATUS if present, else 'SOLD'.
    """
    try:
        choices = getattr(model, "STATUS", None)
        if isinstance(choices, (list, tuple)):
            for key, _label in choices:
                if str(key).upper() == "SOLD":
                    return str(key)
    except Exception:
        pass
    return "SOLD"


def _select_first_existing_template(candidates: tuple[str, ...], default: str) -> str:
    try:
        for cand in candidates:
            try:
                get_template(cand)
                return cand
            except Exception:
                continue
    except Exception:
        pass
    return default


# =============================================================================
# Stock List (HTML + JSON)
# =============================================================================
@login_required
@never_cache
def stock_list(request: HttpRequest, *args, **kwargs) -> HttpResponse:
    """
    Inventory · Stock List

    • Always scoped to active business.
    • Location filter is opt-in (?location / ?location_id).
    • Default table hides SOLD; use status=sold to view sold rows.
    • Badges are computed business-wide.
    • Hardened query parsing so bad params never 500.

    VERTICAL GATE: This view is for phones/pharmacy/clothing/gym.
    Liquor businesses must use liquor:stock_list instead.
    """

    # ---------- tiny helpers (safe param parsing) ----------
    def _int(key, default, min_=1, max_=200):
        try:
            v = int(request.GET.get(key, default))
            return max(min_, min(v, max_))
        except (TypeError, ValueError):
            return default

    def _choice(key, allowed, default):
        v = (request.GET.get(key) or "").lower()
        return v if v in allowed else default

    # ---------- business context ----------
    biz = get_active_business(request)
    biz_id = getattr(biz, "id", None)
    if not biz_id:
        messages.error(request, "No active business selected. Switch business and try again.")
        try:
            return redirect("tenants:activate_mine")
        except Exception:
            return redirect("/tenants/activate-mine/")

    # ---------- VERTICAL GATE: Prevent liquor businesses from accessing phone stock list ----------
    from .helpers_core import LIQUOR, business_vertical

    vertical = business_vertical(request)

    if vertical == LIQUOR:
        # Liquor businesses MUST use their own stock list
        # Redirect to liquor stock list with same query params
        from django.http import QueryDict
        from django.urls import reverse

        try:
            liquor_url = reverse("liquor:stock_list")
            # Preserve query params (category, search, etc.)
            if request.GET:
                liquor_url += f"?{request.GET.urlencode()}"
            return redirect(liquor_url)
        except Exception:
            # Fallback: return 404 to prevent leakage
            from django.http import Http404

            raise Http404("This feature is not available for your business type")

    # ---------- canonical model ----------
    Model = None
    try:
        from .models import InventoryItem as _InventoryItem

        Model = _InventoryItem
    except Exception:
        # very defensive fallback names
        for alt in ("Stock", "Inventory"):
            try:
                Model = getattr(__import__(f"{__package__}.models", fromlist=[alt]), alt)
                break
            except Exception:
                continue

    if Model is None:
        return JsonResponse({"ok": False, "error": "No inventory model found"}, status=500)

    # Prefer tenant-scoped manager; fall back to _base_manager if needed
    manager = getattr(Model, "objects", None) or getattr(Model, "_base_manager", None)
    if manager is None:
        return JsonResponse({"ok": False, "error": "No valid manager on model"}, status=500)

    qs = manager.all()

    # ---------- archived filter (manager/admin only) - CHECK EARLY ----------
    show_archived = request.GET.get("archived") == "1"

    # ---------- base scope (biz + active + not archived) ----------
    # Hard guard 1: item must belong to active business
    if _hasf(Model, "business_id"):
        qs = qs.filter(business_id=biz_id)
    elif _hasf(Model, "business"):
        qs = qs.filter(business__id=biz_id)

    # Only filter by is_active if NOT showing archived items
    if _hasf(Model, "is_active") and not show_archived:
        qs = qs.filter(is_active=True)
    if _hasf(Model, "archived") and not show_archived:
        qs = qs.filter(archived=False)

    # Hard guard 2: if there’s a location relation, its business must also match
    # (This prevents leakage where item.business was backfilled incorrectly.)
    for locfk in ("current_location", "location", "store", "branch"):
        if _hasf(Model, locfk):
            # allow rows with null location, but if present it must match the active biz
            qs = qs.filter(
                Q(**{f"{locfk}__isnull": True})
                | Q(**{f"{locfk}__business_id": biz_id})
                | Q(**{f"{locfk}__business__id": biz_id})
            )
            break  # apply once to the first matching FK

    # ---------- optional location filter (user param) ----------
    loc_id = request.GET.get("location") or request.GET.get("location_id")
    if loc_id:
        try:
            loc_id = int(str(loc_id).strip())
        except Exception:
            loc_id = None
        if loc_id:
            for fk in ("current_location", "location", "store", "branch"):
                if _hasf(Model, f"{fk}_id"):
                    qs = qs.filter(**{f"{fk}_id": loc_id})
                    break
                if _hasf(Model, fk):
                    qs = qs.filter(**{fk: loc_id})
                    break

    # ---------- AGENT VISIBILITY RULES (Part 1: Stock Ownership) ----------
    # Agents can only see stock assigned to them; Managers see all stock
    # CRITICAL: Use authoritative role flags from middleware
    user_is_manager = False
    try:
        # Use AUTHORITATIVE flag from middleware (set by tenants.utils_roles)
        if hasattr(request, "cc_is_manager"):
            user_is_manager = getattr(request, "cc_is_manager", False)
        else:
            # Fallback: if middleware hasn't set flag (shouldn't happen in normal flow)
            user_is_manager = (
                request.user.is_staff
                or request.user.is_superuser
                or getattr(getattr(request.user, "profile", None), "is_manager", False)
            )

            # Also check Membership role (fallback)
            if not user_is_manager and biz:
                try:
                    from tenants.models import Membership

                    membership = Membership.objects.filter(
                        user=request.user, business=biz, role="MANAGER", status="ACTIVE"
                    ).first()
                    if membership:
                        user_is_manager = True
                except Exception:
                    pass

        # If user is NOT a manager (i.e., they are an agent), filter stock to only what's assigned to them
        # CRITICAL: Manager precedence means managers see ALL stock even if they have agent indicators
        if not user_is_manager and _hasf(Model, "assigned_agent"):
            # Agents only see items where assigned_agent = them OR assigned_role = 'AGENT' and assigned_agent = them
            qs = qs.filter(Q(assigned_agent=request.user) | Q(assigned_role="AGENT", assigned_agent=request.user))
    except Exception:
        # On any error, default to safe behavior (show nothing for non-staff)
        if not (request.user.is_staff or request.user.is_superuser):
            qs = qs.none()

    # ---------- archived filter (manager/admin only) - APPLY ----------
    # show_archived was already set earlier (before base scope filters)
    if show_archived:
        # Only managers/admin can view archived items
        if user_is_manager and _hasf(Model, "archived_at"):
            qs = qs.filter(archived_at__isnull=False)
        else:
            # Non-managers shouldn't see archived view
            qs = qs.none()
    else:
        # Default: exclude archived items
        if _hasf(Model, "archived_at"):
            qs = qs.filter(archived_at__isnull=True)

    # ---------- SOLD vs IN-STOCK predicates ----------
    def SOLD_Q() -> Q:
        q = Q()
        if _hasf(Model, "status"):
            q |= Q(status__iexact="SOLD") | Q(status__iexact="sold")
        if _hasf(Model, "sold_at"):
            q |= Q(sold_at__isnull=False)
        if _hasf(Model, "in_stock"):
            q |= Q(in_stock=False)
        if _hasf(Model, "quantity"):
            q |= Q(quantity=0)
        if _hasf(Model, "qty"):
            q |= Q(qty=0)
        return q

    def INSTOCK_Q() -> Q:
        q = Q()
        if _hasf(Model, "status"):
            # Prefer strict IN_STOCK if present; else "not SOLD"
            q |= Q(status__iexact="IN_STOCK") | ~Q(status__iexact="SOLD")
        if _hasf(Model, "sold_at"):
            q |= Q(sold_at__isnull=True)
        if _hasf(Model, "in_stock"):
            q |= Q(in_stock=True)
        if _hasf(Model, "quantity"):
            q |= Q(quantity__gt=0)
        if _hasf(Model, "qty"):
            q |= Q(qty__gt=0)
        return q

    # ---------- badge snapshot (business-wide) ----------
    qs_base = qs
    try:
        instock_all = qs_base.filter(INSTOCK_Q())
        sold_all = qs_base.filter(SOLD_Q())
    except Exception:
        instock_all, sold_all = qs_base, qs_base.none()

    try:
        in_stock_count = int(instock_all.count())
    except Exception:
        in_stock_count = 0
    try:
        sold_count = int(sold_all.count())
    except Exception:
        sold_count = 0

    sum_order_amt = _sum(instock_all, ("order_price", "order_cost", "cost_price"))
    sum_selling_amt = _sum(sold_all, ("selling_price", "sale_price", "price"))

    # ---------- table filters (status + search) ----------
    status = _choice(
        "status",
        {"sold", "s", "in", "in_stock", "stock", "all", "al", "ai"},
        "in_stock",
    )
    q_text = (request.GET.get("q") or "").strip()

    if status in {"sold", "s"}:
        qs = sold_all
    elif status in {"in", "in_stock", "stock"}:
        qs = instock_all
    elif status in {"all", "al", "ai"}:
        qs = qs_base
    else:
        qs = instock_all  # default hide sold

    if q_text:
        OR = Q()
        # direct fields commonly present on InventoryItem
        for fname in ("imei", "serial", "code", "sku", "name"):
            if _hasf(Model, fname):
                OR |= Q(**{f"{fname}__icontains": q_text})

        # product fields through FK
        try:
            prod_field = Model._meta.get_field("product")
            Rel = getattr(prod_field, "related_model", None)
            if Rel:
                for pf in ("name", "brand", "model", "variant"):
                    if any(f.name == pf for f in Rel._meta.get_fields()):
                        OR |= Q(**{f"product__{pf}__icontains": q_text})
        except Exception:
            pass

        if OR:
            qs = qs.filter(OR)

    # joins for UI
    rels = [r for r in ("product", "current_location", "location", "store", "business") if _hasf(Model, r)]
    if rels:
        try:
            qs = qs.select_related(*rels)
        except Exception:
            pass

    # ---------- negotiate & paginate ----------
    accept = (request.headers.get("Accept") or "").lower()
    wants_json = (
        (request.GET.get("format") or "").lower() == "json"
        or (request.headers.get("x-requested-with") or "").lower() == "xmlhttprequest"
        or "application/json" in accept
    )

    per_page = _int("page_size", default=50, min_=1, max_=200)
    page = _int("page", default=1, min_=1, max_=10_000)

    def _loc(o):
        loc = getattr(o, "current_location", None) or getattr(o, "location", None) or getattr(o, "store", None)
        return {"id": getattr(loc, "id", None), "name": getattr(loc, "name", None)} if loc else None

    def _qty(o) -> int:
        for n in ("quantity", "qty"):
            if hasattr(o, n):
                try:
                    return int(getattr(o, n) or 0)
                except Exception:
                    return 0
        return 1

    def _first_price(o, names: tuple[str, ...]):
        for n in names:
            if hasattr(o, n):
                v = getattr(o, n)
                if v is not None:
                    return v
        return None

    def _row(o):
        prod = getattr(o, "product", None)
        name = getattr(o, "name", None) or (getattr(prod, "name", None) if prod else "") or ""
        sku = None
        for k in ("imei", "serial", "sku", "code"):
            if getattr(o, k, None):
                sku = getattr(o, k)
                break
        return {
            "id": getattr(o, "id", None),
            "sku": sku,
            "name": name,
            "qty": _qty(o),
            "status": getattr(o, "status", None),
            "order_price": _first_price(o, ("order_price", "order_cost", "cost_price")),
            "selling_price": _first_price(o, ("selling_price", "sale_price", "price")),
            "location": _loc(o),
        }

    try:
        total = qs.count()
    except Exception:
        total = 0
    qs = qs.order_by("-id")

    # ---------- badge payload (with wide compatibility aliases) ----------
    header = {
        "in_stock": in_stock_count,
        "sold": sold_count,
        "sum_order": sum_order_amt,
        "sum_selling": sum_selling_amt,
    }

    badge_aliases = {
        "in_stock": in_stock_count,
        "in_stock_count": in_stock_count,
        "count_in_stock": in_stock_count,
        "stocks_in_stock": in_stock_count,
        "sold": sold_count,
        "sold_count": sold_count,
        "count_sold": sold_count,
        "stocks_sold": sold_count,
        "sold_total": sold_count,
        "sum_order": sum_order_amt,
        "order_sum": sum_order_amt,
        "total_order": sum_order_amt,
        "sum_selling": sum_selling_amt,
        "selling_sum": sum_selling_amt,
        "total_selling": sum_selling_amt,
    }

    if wants_json:
        data = [_row(o) for o in qs[:per_page]]
        out_header = {
            "in_stock": in_stock_count,
            "sold": sold_count,
            "sum_order": str(sum_order_amt),
            "sum_selling": str(sum_selling_amt),
        }
        out_header.update({k: (str(v) if isinstance(v, Decimal) else v) for k, v in badge_aliases.items()})
        return JsonResponse(
            {"ok": True, "count": total, "page": page, "limit": per_page, "header": out_header, "data": data},
            status=200,
        )

    items = list(qs[:per_page])

    template = _select_first_existing_template(
        ("inventory/stock_list.html", "inventory/list.html"),
        default="inventory/stock_list.html",
    )

    # Add manager agents for stock assignment (if manager)
    manager_agents = []
    transfer_agents_by_location = []
    try:
        from collections import defaultdict

        from tenants.models import Membership

        _is_mgr = (
            request.user.is_staff
            or getattr(request, "is_manager_plus", False)
            or getattr(request.user, "is_manager", False)
            or hasattr(request, "membership")
            or Membership.objects.filter(
                business=biz, user=request.user,
                role__in=["MANAGER", "ADMIN", "OWNER"], status="ACTIVE"
            ).exists()
        )
        if _is_mgr:
            # Get active agent AND manager memberships for current business
            memberships = (
                Membership.objects.filter(business=biz, role__in=["AGENT", "MANAGER"], status="ACTIVE")
                .select_related("user", "location")
                .order_by("location__name", "user__first_name", "user__last_name")
            )

            # Keep manager_agents for backwards compatibility
            manager_agents = [m for m in memberships if m.role == "AGENT"]

            # Group by location for transfer modal
            by_location = defaultdict(list)
            for m in memberships:
                location_name = m.location.name if m.location else "No Location"
                by_location[location_name].append(m)

            # Convert to sorted list of tuples: [(location_name, [memberships...]), ...]
            transfer_agents_by_location = sorted(by_location.items(), key=lambda x: (x[0] == "No Location", x[0]))
    except Exception:
        pass

    # Create a simple page_obj-like object for template compatibility
    class SimplePaginator:
        def __init__(self, count, per_page):
            self.num_pages = max(1, (count + per_page - 1) // per_page)
            self.per_page = per_page

    class SimplePage:
        def __init__(self, object_list, number, paginator):
            self.object_list = object_list
            self.number = number
            self.paginator = paginator

        def has_previous(self):
            return self.number > 1

        def has_next(self):
            return self.number < self.paginator.num_pages

        def previous_page_number(self):
            return self.number - 1

        def next_page_number(self):
            return self.number + 1

    paginator = SimplePaginator(total, per_page)
    page_obj = SimplePage(items, page, paginator)

    # Get view mode safely from request
    view_mode = request.GET.get("view", "table")

    # Get membership safely (if available)
    membership = None
    try:
        if biz:
            from tenants.models import Membership

            membership = Membership.objects.filter(user=request.user, business=biz, status="ACTIVE").first()
    except Exception:
        pass

    # Get suspicious prices count for phones businesses (manager-only)
    suspicious_count = 0
    if user_is_manager:
        try:
            # Decimal is imported at module level (a local import here made it
            # unbound earlier in this function, breaking ?format=json).

            from django.conf import settings

            from inventory.business_kinds import BusinessKind

            if getattr(biz, "business_kind", None) == BusinessKind.PHONES:
                min_price = Decimal(str(getattr(settings, "MIN_PHONE_SELLING_PRICE_MK", 10000)))
                suspicious_count = InventoryItem.objects.filter(
                    business=biz,
                    status="IN_STOCK",
                    is_active=True,
                    selling_price__isnull=False,
                    selling_price__gt=0,
                    selling_price__lt=min_price,
                ).count()
        except Exception:
            pass

    # Phone shops: one stock page for phones, laptops, desktops and accessories.
    is_phone_shop = str(getattr(biz, "business_kind", "") or "").lower() == "phones"
    device_counts = {}
    if is_phone_shop:
        try:
            from inventory.views_phone_pos import stock_counts

            device_counts = stock_counts(biz)
        except Exception:
            logger.exception("device counts failed for business %s", getattr(biz, "pk", None))
    ctx = {
        "is_phone_shop": is_phone_shop,
        "device_counts": device_counts,
        "items": items,
        "rows": items,
        "count": total,
        "rows_per_page": per_page,
        "header": header,
        "in_stock": in_stock_count,
        "sold": sold_count,
        "sum_order": sum_order_amt,
        "sum_selling": sum_selling_amt,
        "active_tab": "stock_list",  # ✅ For sidebar nav highlighting
        "manager_agents": manager_agents,  # For stock assignment UI
        "transfer_agents_by_location": transfer_agents_by_location,  # Grouped agents for transfer modal
        "show_archived": show_archived,
        "include_archived": show_archived,  # Alias for template compatibility
        "is_manager": user_is_manager,
        "can_edit": user_is_manager,
        "is_admin": user_is_manager,
        "page_obj": page_obj,  # For pagination in templates
        "target_full": 100,  # Default target for stock battery
        "q": q_text,  # Search query
        "status": status,  # Status filter
        "view_mode": view_mode,  # Safe view mode from request.GET
        "show_search": False,  # Stock list has its own search, don't show global search
        "membership": membership,  # Safe membership object
        "suspicious_count": suspicious_count,  # Count of suspicious prices (phones only)
        **badge_aliases,
    }
    return render(request, template, ctx)


# =============================================================================
# API: tolerant in-stock lookup for scan_sold/scan_in probes
# =============================================================================
@login_required
@never_cache
def api_stock_status(request: HttpRequest) -> HttpResponse:
    """
    Return a normalized stock snapshot used by the scan-sold / scan-in UI.

    Query params:
      - code or q: scanned value (IMEI or other)
    Response (JSON):
      {
        "ok": True,
        "found": True|False,
        "code": "<normalized>",
        "status": "IN_STOCK"|"SOLD"|...,
        "item_id": 123,
        "product": {"id": ..., "name": "..."},
        "location": {"id": ..., "name": "..."}
      }
    """
    try:
        raw = (request.GET.get("code") or request.GET.get("q") or "").strip()
    except Exception:
        raw = ""
    code = _normalize_code(raw)

    if not code:
        return JsonResponse({"ok": False, "error": "Missing code"}, status=400)

    # Active business scope (hard requirement)
    biz = get_active_business(request)
    biz_id = getattr(biz, "id", None)
    if not biz_id:
        return JsonResponse({"ok": False, "error": "No active business selected"}, status=400)

    if InventoryItem is None:
        return JsonResponse({"ok": False, "error": "Inventory model unavailable"}, status=500)

    # 1) Try strict, tenant-aware lookup via the model's helper (if available)
    item = None
    try:
        if hasattr(InventoryItem, "lookup_in_stock"):
            item = InventoryItem.lookup_in_stock(biz, code)
    except Exception:
        item = None

    # 2) Fallback tolerant search within this business
    if item is None:
        qs = InventoryItem.objects.filter(business_id=biz_id, is_active=True)
        d = _digits(code)

        # Prefer exact IMEI when 15 digits present
        if len(d) >= 15:
            item = qs.filter(imei=d[-15:], status="IN_STOCK").select_related("product", "current_location").first()
        # Else try partial IMEI icontains or product text match
        if item is None:
            or_q = Q()
            if d:
                or_q |= Q(imei__icontains=d)
            # Product fields
            try:
                or_q |= (
                    Q(product__name__icontains=code)
                    | Q(product__brand__icontains=code)
                    | Q(product__model__icontains=code)
                )
            except Exception:
                pass
            item = qs.filter(or_q).select_related("product", "current_location").first()

    if not item:
        return JsonResponse({"ok": True, "found": False, "code": code})

    sold_key = _sold_status_key(InventoryItem)
    status_val = getattr(item, "status", None)
    is_sold = str(status_val).upper() == str(sold_key).upper()

    data = {
        "ok": True,
        "found": True,
        "code": code,
        "status": str(status_val) if status_val is not None else None,
        "is_sold": is_sold,
        "item_id": getattr(item, "id", None),
        "product": {
            "id": getattr(getattr(item, "product", None), "id", None),
            "name": getattr(getattr(item, "product", None), "name", None),
            "brand": getattr(getattr(item, "product", None), "brand", None),
            "model": getattr(getattr(item, "product", None), "model", None),
            "variant": getattr(getattr(item, "product", None), "variant", None),
        },
        "location": (lambda loc: {"id": getattr(loc, "id", None), "name": getattr(loc, "name", None)} if loc else None)(
            getattr(item, "current_location", None)
        ),
    }
    return JsonResponse(data, status=200)


# Put near your other helpers in inventory/views.py

# inventory/views.py  â€” REPLACE your existing get_preset_window with this


# ---- REPLACE the whole get_preset_window with this safe version ----
from datetime import datetime
from datetime import time as dtime
from datetime import timedelta

from django.utils import timezone


def get_preset_window(request, default_preset: str = "month"):
    """
    Returns (range_preset, day_str, start_dt, end_dt)
    range_preset âˆˆ {'month','7d','all','day'}
    start_dt/end_dt are tz-aware datetimes, or None for 'all'.
    """
    qs = request.GET
    range_preset = (qs.get("range") or default_preset).strip().lower()
    day_str = qs.get("day")

    now = timezone.now()
    today = timezone.localdate()
    start_dt = end_dt = None

    if range_preset == "day":
        try:
            day_obj = datetime.strptime(day_str, "%Y-%m-%d").date() if day_str else today
        except Exception:
            day_obj = today
        start_dt = timezone.make_aware(datetime.combine(day_obj, dtime.min))
        end_dt = timezone.make_aware(datetime.combine(day_obj, dtime.max))

    elif range_preset == "7d":
        start_dt = now - timedelta(days=7)
        end_dt = now

    elif range_preset == "all":
        start_dt = None
        end_dt = None

    else:  # default: month
        month_start = today.replace(day=1)
        start_dt = timezone.make_aware(datetime.combine(month_start, dtime.min))
        end_dt = now
        range_preset = "month"

    return range_preset, (day_str or None), start_dt, end_dt


# ---------------- End helpers ----------------
# --- helpers to ensure default location & scoped form querysets ---

# --- inventory/views.py (snippet) ---

from typing import Optional, Tuple

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from .models import InventoryItem  # used by _inv_location_model()
from .utils import ensure_default_location  # new helper we added earlier

# If your project exposes a tenant-biz helper, import it defensively.
try:
    from tenants.utils import get_active_business as _tenants_get_active_business  # type: ignore
except Exception:
    _tenants_get_active_business = None  # type: ignore


# ------- Location helpers -------
def _model_has_field(model, field_name: str) -> bool:
    try:
        model._meta.get_field(field_name)  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def _inv_location_model() -> Tuple[Optional[type], Optional[str]]:
    """
    Returns (LocationModel, field_name_on_InventoryItem) or (None, None).
    Detects whether your InventoryItem points to 'current_location' or 'location'.
    """
    for fname in ("current_location", "location"):
        try:
            if _model_has_field(InventoryItem, fname):
                f = InventoryItem._meta.get_field(fname)
                Loc = getattr(getattr(f, "remote_field", None), "model", None)
                if Loc:
                    return Loc, fname  # type: ignore[return-value]
        except Exception:
            pass
    return None, None


def _get_active_business(request):
    """
    Try to read request.business first (set by TenantResolutionMiddleware);
    fall back to tenants.utils.get_active_business(request) when available.
    Returns (business_obj_or_None, business_id_or_None).
    """
    biz = getattr(request, "business", None)
    if biz is None and _tenants_get_active_business:
        try:
            biz = _tenants_get_active_business(request)
        except Exception:
            biz = None
    return biz, getattr(biz, "id", None)


def default_location_for_request(request):
    """
    Return a default Location for the active business; create one if none.
    Uses utils.ensure_default_location so it works whether you have Location or Store.
    """
    biz, biz_id = _get_active_business(request)
    if not biz_id:
        return None
    try:
        return ensure_default_location(biz)
    except Exception:
        return None


# ------------------- SCAN SOLD -------------------


# --- Inventory Â· Scan SOLD (paste over your current function) ---
@never_cache
@login_required
@require_business
@require_role(["Manager", "Admin", "Agent"])
def scan_sold(request, *args, **kwargs):
    """
    Scan-to-sell screen.

    - Pulls identifier rules from your business rules SSoT
    - Shows the FULL list of locations for the active business (not clamped)
    - Defaults the picker to the user's active/default location
    - Keeps compatibility with templates that expect {{ form.location }} OR a custom <select> using 'locations'
    """
    from django.shortcuts import render
    from django.utils import timezone

    # ---------- safe helpers ----------
    def _safe_has_field(model, name: str) -> bool:
        try:
            return any(getattr(f, "name", None) == name for f in getattr(model, "_meta").get_fields())
        except Exception:
            return False

    _has_field = globals().get("_model_has_field", _safe_has_field)
    InventoryItem = globals().get("InventoryItem", None)
    Location = globals().get("Location", None)
    scoped = globals().get("scoped", lambda qs, _r: qs)

    # Optional ScanSoldForm (kept for template compatibility)
    try:
        from inventory.forms import ScanSoldForm  # type: ignore
    except Exception:
        ScanSoldForm = None  # type: ignore

    # May be provided by tenants/helpers layer
    _get_active_business = globals().get("_get_active_business", None)
    default_location_for_request_fn = globals().get("default_location_for_request", None)

    # ---------- 1) Active business ----------
    biz = getattr(request, "business", None)
    biz_id = getattr(biz, "id", None)
    if callable(_get_active_business):
        try:
            g_biz, g_id = _get_active_business(request)
            biz = g_biz or biz
            biz_id = g_id or biz_id
        except Exception:
            pass

    # ---------- 2) Ensure request.active_location (memoize) ----------
    loc = getattr(request, "active_location", None)
    if loc is None and callable(default_location_for_request_fn):
        try:
            loc = default_location_for_request_fn(request)
        except Exception:
            loc = None
        if loc is not None:
            try:
                request.active_location = loc
                request.active_location_id = getattr(loc, "id", None)
            except Exception:
                pass
    loc_id = getattr(loc, "id", None)

    # ---------- 3) Discover InventoryItem's location FK ----------
    def _discover_inv_location_model():
        if not InventoryItem:
            return None, None
        fname = (
            "current_location"
            if _has_field(InventoryItem, "current_location")
            else ("location" if _has_field(InventoryItem, "location") else None)
        )
        if not fname:
            return None, None
        try:
            f = InventoryItem._meta.get_field(fname)
            LocModel = getattr(getattr(f, "remote_field", None), "model", None)
            return LocModel, fname
        except Exception:
            return None, None

    loc_model, loc_field_name = _discover_inv_location_model()

    # ---------- 4) Identifier rules ----------
    uses_imei = bool(InventoryItem and _has_field(InventoryItem, "imei"))
    uses_serial = bool(not uses_imei and InventoryItem and _has_field(InventoryItem, "serial"))
    identifier_field = "imei" if uses_imei else ("serial" if uses_serial else None)

    min_len, max_len, require_imei = 15, 15, True
    rule_name = "Phone sales"

    biz_code = None
    try:
        biz_code = (
            getattr(biz, "business_kind", None)
            or getattr(biz, "business_type", None)
            or getattr(biz, "type", None)
            or getattr(biz, "code", None)
        )
    except Exception:
        biz_code = None

    try:
        from inventory.validators import _active_business_code_from_request  # type: ignore

        try:
            biz_code = _active_business_code_from_request(request) or biz_code
        except Exception:
            pass
    except Exception:
        pass

    try:
        from core.business_rules import get_rule  # type: ignore

        r = get_rule(biz_code)
        rule_name = getattr(r, "name", rule_name) or rule_name
        min_len = int(getattr(r, "serial_min", min_len))
        max_len = int(getattr(r, "serial_max", max_len))
        require_imei = bool(getattr(r, "require_imei", require_imei))
    except Exception:
        pass

    if identifier_field == "imei":
        min_len = max_len = 15
        require_imei = True

    identifier_label = "IMEI" if (require_imei or identifier_field == "imei") else "Serial"
    if min_len == max_len:
        identifier_hint = f"{identifier_label} must be exactly {min_len} digits."
        identifier_pattern = rf"^\d{{{min_len}}}$"
        identifier_placeholder = f"{identifier_label} ({min_len} digits)"
    else:
        identifier_hint = f"{identifier_label} must be {min_len}–{max_len} digits."
        identifier_pattern = rf"^\d{{{min_len},{max_len}}}$"
        identifier_placeholder = f"{identifier_label} ({min_len}–{max_len} digits)"

    # ---------- 5) Locations list (FULL list, scoped to this business) ----------
    locations = []
    location_default = None
    default_location = loc  # expose the object too (template uses .id in data-* attr)

    if Location is not None and biz_id:
        try:
            q = scoped(Location.objects.all(), request)
            # narrow to this business if the FK exists
            try:
                field_names = {f.name for f in Location._meta.get_fields()}
            except Exception:
                field_names = set()

            if "business_id" in field_names or "business" in field_names:
                try:
                    q = q.filter(business_id=biz_id)
                except Exception:
                    q = q.filter(business__id=biz_id)

            q = q.order_by("name")

            # Build labels: "Business · Location"
            biz_label = (
                getattr(biz, "display_name", None)
                or getattr(biz, "name", None)
                or getattr(biz, "code", None)
                or "Business"
            )

            rows = list(q[:500])  # generous cap
            for L in rows:
                lid = getattr(L, "id", None)
                lname = getattr(L, "name", f"Loc #{lid}") or f"Loc #{lid}"
                label = f"{biz_label} · {lname}"
                locations.append({"id": lid, "name": label})

            location_default = loc_id or (locations[0]["id"] if locations else None)

        except Exception:
            # If anything goes wrong, fall back to just the active/default location
            locations = []
            if default_location is not None:
                lid = getattr(default_location, "id", None)
                lname = (
                    getattr(default_location, "store_name", None)
                    or getattr(default_location, "name", None)
                    or getattr(default_location, "title", None)
                    or f"Loc #{lid}"
                )
                biz_label = (
                    getattr(biz, "display_name", None)
                    or getattr(biz, "name", None)
                    or getattr(biz, "code", None)
                    or "Business"
                )
                locations = [{"id": lid, "name": f"{biz_label} · {lname}"}]
                location_default = lid

    # ---------- 6) Optional form (kept for backwards-compat) ----------
    form = None
    if ScanSoldForm is not None:
        try:
            # Do NOT clamp choices; let UI show all. Just set initial.
            form = ScanSoldForm(initial={"location": default_location})
        except Exception:
            form = None

    # ---------- 7) Context ----------
    ctx = {
        # Business
        "active_business": biz,
        "active_business_id": biz_id,
        "active_business_name": getattr(biz, "display_name", None) or getattr(biz, "name", None),
        "active_business_code": biz_code,
        "business_rule_name": rule_name,
        # Locations (for custom select rendering)
        "locations": locations,  # list[{'id','name'}]
        "location_default": location_default,  # id
        "default_location": default_location,  # object (template uses .id)
        "lock_location": False,  # let the user change
        # Inventory location metadata
        "inventory_location_field": loc_field_name,
        "inventory_location_model": getattr(loc_model, "__name__", None),
        # Identifier metadata
        "identifier_field": identifier_field,
        "identifier_label": identifier_label,
        "identifier_min_len": min_len,
        "identifier_max_len": max_len,
        "identifier_digits_only": True,
        "identifier_require_imei": require_imei,
        "identifier_placeholder": identifier_placeholder,
        "identifier_hint": identifier_hint,
        "identifier_regex": identifier_pattern,
        # Defaults
        "sold_date_default": timezone.localdate().isoformat(),
        "commission_default": 0.0,
        "auto_submit_default": False,
        # Optional form for templates that expect {{ form }}
        "form": form,
        # ✅ For sidebar nav highlighting
        "active_tab": "scan_sold",
    }

    return render(request, "inventory/scan_sold.html", ctx)


def _inv_location_model():
    """
    Resolve the Location model class that Inventory items point at.
    Returns (LocationModel, fk_field_name) or (None, None) if missing.
    """
    try:
        from inventory.models import InventoryItem  # local import to avoid cycles
    except Exception:
        return None, None

    if hasattr(InventoryItem, "current_location"):
        return getattr(InventoryItem, "current_location").field.remote_field.model, "current_location"
    if hasattr(InventoryItem, "location"):
        return getattr(InventoryItem, "location").field.remote_field.model, "location"
    return None, None


def _user_home_location(request):
    """
    Best-effort 'home' Location for the logged-in user.
    Looks at user.profile.home_location (if present) and returns the object.
    Does NOT apply tenant filtering here; callers should validate it.
    """
    Loc, _ = _inv_location_model()
    if not Loc:
        return None

    user = getattr(request, "user", None)
    if not user:
        return None

    try:
        prof = getattr(user, "profile", None)
        loc = getattr(prof, "home_location", None)
        if getattr(loc, "id", None) is not None:
            return loc
    except Exception:
        pass
    return None


def default_location_for_request(request):
    """
    Return a Location inside the *active business*:
      1) user.profile.home_location if it belongs to active business
      2) otherwise the first location in that business (prefers is_default / is_primary when available)
      3) otherwise None
    """
    Loc, _ = _inv_location_model()
    if not Loc:
        return None

    # Which business are we in?
    try:
        biz, biz_id = _require_active_business(request)
    except Exception:
        biz_id = None

    def _belongs(loc):
        try:
            for fk in ("business_id", "store_id", "tenant_id"):
                if hasattr(loc, fk):
                    return getattr(loc, fk) == biz_id
        except Exception:
            pass
        return False

    home = _user_home_location(request)
    if home and _belongs(home):
        return home

    try:
        qs = Loc.objects.all()
        if biz_id:
            names = {f.name for f in Loc._meta.fields}
            for fk in ("business_id", "store_id", "tenant_id"):
                if fk in names:
                    qs = qs.filter(**{fk: biz_id})
                    break

        names = {f.name for f in Loc._meta.fields}
        if "is_default" in names:
            first = qs.order_by("-is_default", "id").first()
        elif "is_primary" in names:
            first = qs.order_by("-is_primary", "id").first()
        else:
            first = qs.order_by("id").first()
        return first
    except Exception:
        return None


# A tiny paginator many views use
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator  # noqa: E402 (after Django import)


def _paginate_qs(request, qs, per_page=25, page_param="page"):
    """
    Safe paginator that returns (page_obj, page_number).
    Works with QuerySets or iterables.
    """
    try:
        page_num = request.GET.get(page_param, "1")
        paginator = Paginator(qs, per_page)
        try:
            page_obj = paginator.page(page_num)
        except PageNotAnInteger:
            page_obj = paginator.page(1)
        except EmptyPage:
            page_obj = paginator.page(paginator.num_pages)
        return page_obj, int(page_obj.number)
    except Exception:
        # Fall back to a trivial shape so callers donâ€™t blow up
        class _Trivial:
            object_list = list(qs) if hasattr(qs, "__iter__") else []
            number = 1
            has_next = False
            has_previous = False
            paginator = None

        return _Trivial(), 1


def _location_field_name_for_item():
    """Return the InventoryItem location field name, or None."""
    try:
        if _model_has_field(InventoryItem, "current_location"):
            return "current_location"
        if _model_has_field(InventoryItem, "location"):
            return "location"
    except Exception:
        pass
    return None


def default_location_for_request(request):
    """
    Best-effort default location for this user + active business.
    Tries:
      1) request.user.profile.[store|location|branch|current_location|default_store]
      2) First Location linked to InventoryItem's FK and active business
    Returns a Location-like instance or None.
    """
    user = getattr(request, "user", None)
    biz, biz_id = _require_active_business(request)

    # 1) user.profile hints
    prof = getattr(user, "profile", None)
    for attr in ("store", "location", "current_location", "default_store", "branch"):
        loc = getattr(prof, attr, None)
        if loc and (not biz_id or _obj_belongs_to_active_business(loc, request)):
            return loc

    # 2) infer model from InventoryItem's FK
    loc_field_nm = _location_field_name_for_item()
    if not loc_field_nm:
        return None
    try:
        loc_field = InventoryItem._meta.get_field(loc_field_nm)
        Loc = getattr(getattr(loc_field, "remote_field", None), "model", None)
        if not Loc:
            return None
        qs = Loc.objects.all()
        if biz_id:
            qs = qs.filter(**_biz_filter_kwargs(Loc, biz_id))
        return qs.order_by("id").first()
    except Exception:
        return None


def _restrict_location_to_default_store(form, request, *, set_initial=True):
    """
    Limit the form's location field queryset to ONLY the user's default location.
    Optionally set it as initial.
    Returns the chosen default (or None).
    """
    # find form field
    loc_field_form = None
    if "current_location" in form.fields:
        loc_field_form = "current_location"
    elif "location" in form.fields:
        loc_field_form = "location"
    else:
        return None  # no location field in this form

    default_loc = default_location_for_request(request)

    # Narrow the queryset to the single location (or none if we couldn't resolve)
    try:
        if default_loc is not None:
            LocModel = default_loc.__class__
            form.fields[loc_field_form].queryset = LocModel.objects.filter(pk=getattr(default_loc, "pk", None))
            if set_initial:
                form.fields[loc_field_form].initial = getattr(default_loc, "pk", None)
            # Make the widget show only the one option (nice UX)
            form.fields[loc_field_form].empty_label = None
        else:
            form.fields[loc_field_form].queryset = form.fields[loc_field_form].queryset.none()
            form.fields[loc_field_form].help_text = (
                (form.fields[loc_field_form].help_text or "")
                + " No store found for your account. Ask an admin to set your store."
            ).strip()
    except Exception:
        # If anything odd happens, don't crash the page
        pass

    return default_loc


def _limit_form_querysets(form, request):
    """
    Constrain ScanIn/ScanSold/InventoryItem forms to the active business,
    and preselect the default store as location.
    """
    try:
        if not hasattr(form, "fields"):
            return

        # Products -> only those in this business (order nicely)
        if "product" in form.fields:
            form.fields["product"].queryset = _scoped(
                Product.objects.order_by("brand", "model", "variant", "name"),
                request,
            )

        # Locations -> scope & default to store
        if "location" in form.fields:
            qs = _scoped(Location.objects.order_by("name"), request)
            form.fields["location"].queryset = qs
            default_loc = default_location_for_request(request)
            if default_loc:
                form.fields["location"].initial = getattr(default_loc, "pk", default_loc.id)
    except Exception:
        # never break the page on scoping issues
        pass


from decimal import Decimal

# ---------- Active business helpers (tuple-safe) ----------
# -------- Canonical location resolver (single source of truth) --------
from functools import wraps

# -----------------------
# Scan pages (tenant-scoped)
# -----------------------
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone


def _get_model(app_label, model):
    try:
        return apps.get_model(app_label, model)
    except Exception:
        return None


BusinessModel = _get_model("tenants", "Business")
# Prefer your tenants util if present
try:
    from circuitcity.tenants.utils import get_active_business as _get_active_business  # use project helper if available
except Exception:
    # Fall back to the local implementation defined above in this file
    pass


def get_active_business_pair(request):
    """
    Returns (business_obj_or_None, business_id_or_None).
    """
    biz = _get_active_business(request)
    return biz, getattr(biz, "id", None)


# =========================
# Active business helpers
# =========================


def _set_active_business(request, biz):
    """Persist active business on the session and request object."""
    request.session["active_business_id"] = biz.id
    request.active_business = biz
    request.active_business_id = biz.id


def _get_active_business_from_session(request):
    bid = request.session.get("active_business_id")
    if not bid:
        return None
    try:
        return BusinessModel.objects.get(id=bid)
    except BusinessModel.DoesNotExist:
        return None


def _get_user_businesses(request):
    """Adjust this queryset to match your membership model/relations."""
    u = request.user
    # If you use a many-to-many like Business.managers or members, filter accordingly.
    qs = BusinessModel.objects.all()
    try:
        # Prefer a managers field if you have it
        return qs.filter(managers=u)
    except Exception:
        # Fallback: own/created_by, etc.
        return qs.filter(owner=u) if hasattr(BusinessModel, "owner") else qs.none()


def _get_active_business(request):
    """
    Returns the currently active Business or None.
    Strategy:
      1) Session
      2) If user has exactly one business, auto-select it
      3) Otherwise, None (caller may redirect to join/select)
    """
    biz = _get_active_business_from_session(request)
    if biz:
        return biz

    # Auto-select if the user has exactly one business
    my_biz = list(_get_user_businesses(request)[:2])
    if len(my_biz) == 1:
        _set_active_business(request, my_biz[0])
        return my_biz[0]

    return None


def get_active_business_pair(request):
    """Compatibility helper."""
    biz = _get_active_business(request)
    return biz, (biz.id if biz else None)


def require_active_business(view):
    """
    Decorator for inventory views: ensures an active business.
    If user has one business, auto-selects it; otherwise redirects to join/select.
    """
    from functools import wraps

    from django.shortcuts import redirect

    @wraps(view)
    def _wrapped(request, *args, **kwargs):
        biz = _get_active_business(request)
        if not biz:
            # If they have multiple businesses, send them to a selector if you have one.
            # Otherwise, to join/create.
            return redirect("tenants:join_business")
        return view(request, *args, **kwargs)

    return _wrapped


def _resolve_default_location_id(request):
    """
    Priority:
      1) ?location=<id>
      2) session['active_location_id']
      3) request.user.profile.default_location_id (or home_location_id)
      4) the only location the user manages (if exactly one)
      5) the only location under the active business (if exactly one)
      6) DEBUG: first Location (dev convenience)
    """
    if not Location:
        return None

    # 1) explicit
    lid = request.GET.get("location")
    if lid and str(lid).isdigit():
        return int(lid)

    # 2) session
    lid = request.session.get("active_location_id")
    if lid:
        return lid

    # 3) profile default/home
    prof = getattr(request.user, "profile", None)
    for attr in ("default_location_id", "home_location_id"):
        lid = getattr(prof, attr, None) if prof else None
        if lid:
            return lid

    # 4) exactly one managed location
    try:
        managed = Location.objects.filter(managers=request.user).values_list("id", flat=True)
        if managed.count() == 1:
            return managed.first()
    except Exception:
        pass

    # 5) only location in active business
    try:
        biz, biz_id = _require_active_business(request)
        if biz:
            locs = Location.objects.filter(business_id=biz.id).values_list("id", flat=True)
            if locs.count() == 1:
                return locs.first()
    except Exception:
        pass

    # 6) dev convenience
    if getattr(settings, "DEBUG", False):
        first = Location.objects.values_list("id", flat=True).first()
        if first:
            return first
    return None


def with_active_location(view):
    """Decorator: sets request.active_location(_id) and persists to session."""

    @wraps(view)
    def _wrapped(request, *args, **kwargs):
        lid = _resolve_default_location_id(request)
        request.active_location_id = lid
        request.active_location = Location.objects.filter(id=lid).first() if (Location and lid) else None
        if lid:
            request.session["active_location_id"] = lid
        return view(request, *args, **kwargs)

    return _wrapped


def filter_by_location_and_business(qs, request):
    """
    Reusable filter that works with either `location` or `current_location`,
    and with/without business field.
    """
    model = qs.model
    fields = {f.name for f in model._meta.get_fields()}

    # business
    if ("business" in fields) or ("business_id" in fields):
        biz, biz_id = _require_active_business(request)
        if biz:
            qs = qs.filter(business_id=biz.id)

    # location
    lid = getattr(request, "active_location_id", None) or request.session.get("active_location_id")
    if lid:
        if ("location" in fields) or ("location_id" in fields):
            qs = qs.filter(location_id=lid)
        elif ("current_location" in fields) or ("current_location_id" in fields):
            qs = qs.filter(current_location_id=lid)
    return qs


# --- PART 1/3 ENDS ---
# --- PART 2/3 â€” circuitcity/inventory/views.py (cleaned) ---

# stdlib
import csv
import datetime
import json
import logging
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import DecimalField, Exists, OuterRef, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template import TemplateDoesNotExist
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

# django
from .forms import MerchProductForm, MerchUnitPriceFormSet
from .models import BusinessKind, MerchProduct

# optional OTP decorator (be forgiving if the package name differs or is missing)
try:
    from two_factor.decorators import otp_required  # django-two-factor-auth
except Exception:
    try:
        from django_otp.decorators import otp_required  # django-otp
    except Exception:

        def otp_required(view):
            return view


# ---- optional / defensive imports for models & forms -----------------------
try:
    from .models import InventoryItem as InventoryItem
except Exception:
    InventoryItem = None  # type: ignore

try:
    from .models import Location as Location
except Exception:
    Location = None  # type: ignore

try:
    from sales.models import Sale as Sale
except Exception:
    Sale = None  # type: ignore

try:
    from .forms import ScanInForm, ScanSoldForm
except Exception:
    ScanInForm = None  # type: ignore
    ScanSoldForm = None  # type: ignore

# ---- your project helpers (assumed defined in PART 1/3) --------------------
# _require_active_business, _attach_business_kwargs, _biz_filter_kwargs,
# _model_has_field, _obj_belongs_to_active_business, _limit_form_querysets,
# _audit, _user_home_location, _can_view_all, _is_manager_or_admin, _scoped
# (We just call them; they live in your other parts.)

# ---------------------------------------------------------------------------
# SCAN SOLD
# ---------------------------------------------------------------------------

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Sum

# --- add this tiny helper once near the top of views.py (outside any view) ---
# -----------------------------------------------------------------------------
# --- Wallet page (agent) ------------------------------------------------------
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import WalletTxn  # make sure this import exists


def wallet_page(request):
    """
    Simple read-only wallet page for a specific agent.
    URL expected: /inventory/wallet/?user=<id>  (your urls.py already routes here)
    
    SECURITY: Scoped to active business via Membership to prevent IDOR.
    """
    User = get_user_model()

    # Accept ?user= or ?agent= for convenience
    uid = request.GET.get("user") or request.GET.get("agent")
    if not uid:
        # Nothing to show; send them back to stock list (or anywhere you prefer)
        return redirect("/inventory/list/")

    # SECURITY: Verify user belongs to active business via Membership BEFORE access
    try:
        from tenants.utils import get_active_business
        from tenants.models import Membership
        biz = get_active_business(request)
        if biz:
            # Only allow access to agents in the same business
            if not Membership.objects.filter(user_id=uid, business=biz, status="ACTIVE").exists():
                from django.http import Http404
                raise Http404("Agent not found")
    except ImportError:
        pass  # Fallback if tenant models unavailable

    target = get_object_or_404(User, pk=uid)

    # Balance (lifetime sum)
    balance = WalletTxn.objects.filter(user=target).aggregate(s=Sum("amount"))["s"] or 0

    # Monthly window (local time)
    today = timezone.localdate()
    month_start = today.replace(day=1)
    next_month = (month_start.replace(day=28) + timezone.timedelta(days=4)).replace(day=1)

    monthly_total = (
        WalletTxn.objects.filter(user=target, created_at__gte=month_start, created_at__lt=next_month).aggregate(
            s=Sum("amount")
        )["s"]
        or 0
    )

    # Optional breakdowns (you used these in the template)
    monthly_adv = (
        WalletTxn.objects.filter(
            user=target,
            created_at__gte=month_start,
            created_at__lt=next_month,
            reason="ADVANCE",
        ).aggregate(s=Sum("amount"))["s"]
        or 0
    )
    lifetime_total = balance  # lifetime earnings == balance if no payouts are modeled separately

    # Paginated transaction list
    txns_qs = WalletTxn.objects.filter(user=target).order_by("-created_at")
    paginator = Paginator(txns_qs, 25)
    page = request.GET.get("page") or 1
    page_obj = paginator.get_page(page)

    # Helper for the pager links
    def url_for(n):
        q = request.GET.copy()
        q["page"] = n
        return f"{request.path}?{q.urlencode()}"

    ctx = {
        "target": target,
        "balance": balance,
        "monthly_total": monthly_total,
        "monthly_adv": monthly_adv,
        "lifetime_total": lifetime_total,
        "txns": page_obj.object_list,
        "page_obj": page_obj,
        "url_for": url_for,
    }
    return render(request, "agents/wallet.html", ctx)


# ---------------------------------------------------------------------------
# SCAN WEB
# ---------------------------------------------------------------------------


@never_cache
@login_required
@require_GET
@ensure_csrf_cookie
def scan_web(request):
    """
    Render the web-scanner page; if the template is missing, render a minimal fallback.
    """
    gate = _require_active_business(request)
    if gate:
        return gate

    candidates = [
        "inventory/scan_web.html",
        "circuitcity/templates/inventory/scan_web.html",
    ]
    for tpl in candidates:
        try:
            return render(request, tpl, {})
        except TemplateDoesNotExist:
            continue

    # Minimal fallback (never blank)
    html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Scan (Web) â€” Fallback</title>
  <style>body{font-family:system-ui,Segoe UI,Roboto,Arial,sans-serif;padding:24px;}
  .wrap{max-width:640px;margin:auto}.f{display:flex;gap:8px}</style>
</head>
<body>
  <div class="wrap">
    <h2>Scan (Web) â€” Fallback</h2>
    <p>If you see this, the template wasn't found. You can still mark SOLD here.</p>
    <div class="f">
      <input id="imei" placeholder="IMEI (15 digits)" inputmode="numeric" maxlength="15" />
      <input id="price" type="number" step="0.01" placeholder="Price (optional)" />
      <button id="go">Mark SOLD</button>
    </div>
    <pre id="out"></pre>
  </div>
  <script>
    const CSRFTOKEN_NAME = "{CSRFTOKEN}";
    function getCSRFCookie(){
      const m = document.cookie.match(new RegExp(CSRFTOKEN_NAME+"=([^;]+)"));
      return m ? m[1] : "";
    }
    document.getElementById('go').onclick = async () => {
      const imei = document.getElementById('imei').value.replace(/\\D/g, '');
      const price = document.getElementById('price').value;
      const out = document.getElementById('out');
      if (imei.length !== 15){ out.textContent = 'IMEI must be exactly 15 digits.'; return; }
      try{
        const r = await fetch("/inventory/api/mark-sold/", {
          method: "POST",
          headers: {"Content-Type":"application/json","X-CSRFToken": getCSRFCookie()},
          body: JSON.stringify({imei, price: price || undefined})
        });
        out.textContent = 'HTTP ' + r.status + '\\n' + (await r.text());
      }catch(err){
        out.textContent = 'Network error.';
      }
    };
  </script>
</body></html>"""
    html = html.replace("{CSRFTOKEN}", settings.CSRF_COOKIE_NAME)
    return HttpResponse(html, content_type="text/html")


# ---------------------------------------------------------------------------
# SCAN IN  (single, consolidated version)
# ---------------------------------------------------------------------------

import logging
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

# --- Inventory Â· Scan IN (paste over your current function) ---
# put this tiny helper once near the top of views.py (outside the function)


@never_cache
@login_required
@require_business
@require_role(["Manager", "Admin", "Agent"])
@require_http_methods(["GET", "POST"])
@transaction.atomic
def scan_in(request):
    """
    Inventory · Scan IN
    HTML by default; JSON only when ?as=json or XHR.

    Validates IMEI/serial length via single source of truth (inventory.validators).
    Supports models that use either `imei` OR `serial` (prefers `imei`).
    Duplicate guard checks the correct identifier field within the active business.
    """
    # --- local imports ---
    import logging
    from decimal import Decimal

    from django.apps import apps
    from django.conf import settings
    from django.contrib import messages
    from django.core.exceptions import ValidationError
    from django.db import IntegrityError
    from django.forms import ModelChoiceField
    from django.http import JsonResponse
    from django.shortcuts import redirect, render
    from django.utils import timezone

    log = logging.getLogger(__name__)
    template_name = "inventory/scan_in.html"

    # ---------- small local helpers ----------
    def _get_model(app_label, model_name):
        try:
            return apps.get_model(app_label, model_name)
        except Exception:
            return None

    def _model_has_field(model, name: str) -> bool:
        try:
            return any(getattr(f, "name", None) == name for f in getattr(model, "_meta").get_fields())
        except Exception:
            return False

    def _biz_filter_kwargs(model, business_id):
        # Prefer explicit *_id when present
        if _model_has_field(model, "business_id"):
            return {"business_id": business_id}
        if _model_has_field(model, "business"):
            return {"business_id": business_id}
        return {}

    def _products_queryset_for_business(biz_id):
        Product = _get_model("inventory", "Product")
        if not Product:
            return []
        try:
            qs = Product.objects.order_by("brand", "model", "variant", "name")
            # Narrow to business when possible
            names = {f.name for f in Product._meta.get_fields()}
            if biz_id and ("business_id" in names or "business" in names):
                try:
                    qs = qs.filter(business_id=biz_id)
                except Exception:
                    qs = qs.filter(business__id=biz_id)
            return qs
        except Exception:
            return []

    def _all_business_locations_labeled(biz, biz_id, default_loc):
        """Returns (locations_list, default_location_id, default_location_obj)"""
        Location = _get_model("inventory", "Location")
        rows, default_id = [], getattr(default_loc, "id", None)
        if not Location or not biz_id:
            return rows, default_id, default_loc
        try:
            q = Location.objects.all()
            names = {f.name for f in Location._meta.get_fields()}
            if "business_id" in names or "business" in names:
                try:
                    q = q.filter(business_id=biz_id)
                except Exception:
                    q = q.filter(business__id=biz_id)
            q = q.order_by("name")

            biz_label = (
                getattr(biz, "display_name", None)
                or getattr(biz, "name", None)
                or getattr(biz, "code", None)
                or "Business"
            )
            for L in q[:500]:
                lid = getattr(L, "id", None)
                lname = getattr(L, "name", None) or getattr(L, "title", None) or f"Loc #{lid}"
                rows.append({"id": lid, "name": f"{biz_label} · {lname}"})
            if default_id is None and rows:
                default_id = rows[0]["id"]
        except Exception:
            pass
        return rows, default_id, default_loc

    # serial/IMEI validation (single source of truth)
    try:
        from inventory.validators import validate_serial_for_request  # type: ignore
    except Exception:
        validate_serial_for_request = None  # type: ignore

    # single-source-of-truth helpers
    from inventory.helpers.request_ctx import (
        _get_active_business,
        default_location_for_request,
        ensure_request_defaults,
    )

    # Wants-JSON detection
    _wants_json_fn = globals().get("_wants_json")

    def _wants_json(req):
        if callable(_wants_json_fn):
            return _wants_json_fn(req)
        return (req.GET.get("as") == "json") or (req.headers.get("X-Requested-With") == "XMLHttpRequest")

    # ---------- Ensure active business/location ----------
    biz, biz_id = _get_active_business(request)
    if not biz_id:
        messages.error(request, "No active business selected. Switch business and try again.")
        try:
            return redirect("tenants:activate_mine")
        except Exception:
            return redirect("/tenants/activate-mine/")

    ensure_request_defaults(request)

    # ---------- Forbid superusers on POST ----------
    if request.user.is_superuser and request.method == "POST":
        messages.error(request, "Superusers cannot stock-in devices.")
        return redirect("inventory:stock_list")

    # ---------- models/forms ----------
    try:
        from .models import InventoryItem
    except Exception:
        InventoryItem = None
    try:
        from .forms import ScanInForm
    except Exception:
        ScanInForm = None

    if InventoryItem is None or ScanInForm is None:
        messages.error(request, "Inventory model or form not available.")
        return redirect("inventory:stock_list")

    # ---------- defaults ----------
    default_loc = default_location_for_request(request)
    dflt_pk = getattr(default_loc, "pk", getattr(default_loc, "id", None)) if default_loc else None

    today = timezone.localdate()
    page_initial = {"received_at": today}
    if dflt_pk is not None:
        for key in ("location", "current_location", "store", "branch"):
            page_initial[key] = dflt_pk

    biz_create_kwargs = _biz_filter_kwargs(InventoryItem, biz_id)

    # which FK name carries location?
    def _loc_field_name():
        if _model_has_field(InventoryItem, "current_location"):
            return "current_location"
        if _model_has_field(InventoryItem, "location"):
            return "location"
        return None

    loc_field_name = _loc_field_name()
    loc_is_required = False
    if loc_field_name:
        try:
            loc_field_obj = InventoryItem._meta.get_field(loc_field_name)
            loc_is_required = not getattr(loc_field_obj, "null", True)
        except Exception:
            pass

    # clamp form location to user's default store
    def _restrict_location_to_user_store(form, set_initial=True):
        if not default_loc:
            return
        fname = next(
            (
                n
                for n in ("location", "current_location", "store", "branch")
                if n in form.fields and isinstance(form.fields[n], ModelChoiceField)
            ),
            None,
        )
        if not fname:
            return
        fld = form.fields[fname]
        dpk = dflt_pk

        def _label(loc_obj):
            b = getattr(request, "business", None)
            biz_name = getattr(b, "display_name", None) or getattr(b, "name", None)
            loc_name = (
                getattr(loc_obj, "store_name", None)
                or getattr(loc_obj, "name", None)
                or getattr(loc_obj, "title", None)
                or f"Loc #{getattr(loc_obj, 'id', dpk)}"
            )
            return f"{biz_name or 'Business'} · {loc_name}"

        try:
            fld.empty_label = None
        except Exception:
            pass
        fld.choices = [(dpk, _label(default_loc))]
        try:
            qs = getattr(fld, "queryset", None)
            if qs is not None:
                fld.queryset = qs.model.objects.filter(pk=dpk)
        except Exception:
            pass
        if set_initial:
            fld.initial = dpk

    # ---------- JSON boot (for HTMX/fetch; opt-in) ----------
    locations_boot = []
    try:
        if default_loc is not None:
            LocCls = default_loc.__class__
            q = LocCls.objects.all()
            if any(f.name in ("business", "business_id") for f in LocCls._meta.get_fields()):
                q = q.filter(business_id=biz_id)
            locations_boot = list(q.values("id", "name"))
    except Exception:
        locations_boot = []

    boot = {
        "ok": True,
        "data": {
            "note": "scan_in ready",
            "received_date_default": today.isoformat(),
            "location_default": dflt_pk,
            "auto_submit_default": False,
            "locations": locations_boot,
        },
    }

    # ===================== POST =====================
    if request.method == "POST":
        post_data = request.POST.copy()

        # force location to user's store when missing
        if dflt_pk is not None:
            for key in ("location", "current_location", "store", "branch"):
                if not post_data.get(key):
                    post_data[key] = str(dflt_pk)

        if not post_data.get("received_at"):
            post_data["received_at"] = today

        form = ScanInForm(post_data)
        # Goods without IMEIs (hardware...) can be stocked by barcode / SKU.
        form.allow_code = (getattr(biz, "business_kind", "") or "") != "phones"

        # Ensure product dropdown is correctly scoped (important for validation UX)
        try:
            Product_qs = _products_queryset_for_business(biz_id)
            if "product" in form.fields and hasattr(form.fields["product"], "queryset"):
                form.fields["product"].queryset = Product_qs
        except Exception:
            pass

        _restrict_location_to_user_store(form, set_initial=False)

        if not form.is_valid():
            if _wants_json(request):
                return JsonResponse({"ok": False, "errors": form.errors}, status=400)
            messages.error(request, "Please correct the errors below.")
            return render(
                request,
                template_name,
                {
                    "form": form,
                    "default_location": default_loc,
                    "loc_is_required": loc_is_required,
                    "is_agent_user": True,
                    "today": today,
                },
            )

        data = form.cleaned_data

        # Product required and must belong to active business
        def _obj_belongs_to_active_business(obj):
            try:
                if hasattr(obj, "business_id"):
                    return obj.business_id == biz_id
                if hasattr(obj, "business") and getattr(obj, "business", None):
                    return getattr(obj.business, "id", None) == biz_id
            except Exception:
                pass
            return True

        product = data.get("product")
        if not product or not _obj_belongs_to_active_business(product):
            msg = "Select a valid product model in your store."
            if _wants_json(request):
                return JsonResponse({"ok": False, "error": msg}, status=400)
            messages.error(request, msg)
            return render(request, template_name, {"form": form})

        # Resolve location respecting model field
        location_obj = data.get("location") or data.get("current_location") or default_loc
        if loc_is_required and not location_obj:
            msg = "Your inventory requires a location; none found for this store."
            if _wants_json(request):
                return JsonResponse({"ok": False, "error": msg}, status=400)
            messages.error(request, msg)
            return render(request, template_name, {"form": form})

        # ---- Serial/IMEI (single source of truth rules) ----
        form_imei = (data.get("imei") or "").strip()
        form_serial = (data.get("serial") or "").strip()

        model_uses_imei = _model_has_field(InventoryItem, "imei")
        model_uses_serial = _model_has_field(InventoryItem, "serial")

        chosen_value_raw = None
        chosen_field_name = None
        if model_uses_imei:
            chosen_value_raw = form_imei or form_serial
            chosen_field_name = "imei"
        elif model_uses_serial:
            chosen_value_raw = form_serial or form_imei
            chosen_field_name = "serial"

        # Barcode / SKU (allow_code businesses): several units may share it.
        is_code = bool(getattr(form, "is_code", False)) and _model_has_field(InventoryItem, "sku")
        quantity = int(data.get("quantity") or 1) if is_code else 1
        if is_code:
            chosen_field_name = "sku"
            chosen_value_raw = form_imei

        cleaned_identifier = None
        if is_code:
            cleaned_identifier = form_imei
        elif chosen_field_name and chosen_value_raw:
            try:
                if validate_serial_for_request:
                    cleaned_identifier = validate_serial_for_request(request, chosen_value_raw)
                else:
                    s = chosen_value_raw.replace(" ", "")
                    if not s.isdigit():
                        raise ValidationError("Serial must contain digits only.")
                    cleaned_identifier = s
            except ValidationError as ve:
                msg = ve.messages[0] if ve.messages else "Invalid serial value."
                if _wants_json(request):
                    return JsonResponse({"ok": False, "error": msg}, status=400)
                messages.error(request, msg)
                return render(request, template_name, {"form": form})

        # ---- Duplicate guard within this business ----
        try:
            with transaction.atomic():
                dup_qs = InventoryItem.objects.select_for_update()
                if biz_id:
                    dup_qs = dup_qs.filter(**_biz_filter_kwargs(InventoryItem, biz_id))

                if (not is_code and cleaned_identifier and chosen_field_name
                        and _model_has_field(InventoryItem, chosen_field_name)):
                    if dup_qs.filter(**{chosen_field_name: cleaned_identifier}).exists():
                        msg = (
                            f"Item with {chosen_field_name.upper()} {cleaned_identifier} already exists in your store."
                        )
                        if _wants_json(request):
                            return JsonResponse({"ok": False, "error": msg}, status=400)
                        messages.error(request, msg)
                        return render(request, template_name, {"form": form})

                create_kwargs = {}
                if _model_has_field(InventoryItem, "product"):
                    create_kwargs["product"] = product

                if location_obj:
                    if _model_has_field(InventoryItem, "current_location"):
                        create_kwargs["current_location"] = location_obj
                    elif _model_has_field(InventoryItem, "location"):
                        create_kwargs["location"] = location_obj

                if _model_has_field(InventoryItem, "received_at"):
                    create_kwargs["received_at"] = data.get("received_at") or today
                if _model_has_field(InventoryItem, "order_price"):
                    create_kwargs["order_price"] = data.get("order_price") or Decimal("0.00")

                if cleaned_identifier and chosen_field_name and _model_has_field(InventoryItem, chosen_field_name):
                    create_kwargs[chosen_field_name] = cleaned_identifier

                if _model_has_field(InventoryItem, "status"):
                    create_kwargs.setdefault("status", "IN_STOCK")
                if _model_has_field(InventoryItem, "is_active"):
                    create_kwargs.setdefault("is_active", True)

                # attach business (hard requirement)
                create_kwargs.update(biz_create_kwargs)

                item = InventoryItem(**create_kwargs)
                try:
                    item.full_clean()
                except ValidationError as ve:
                    first_err = "; ".join([f"{k}: {', '.join(v)}" for k, v in ve.message_dict.items()])
                    if _wants_json(request):
                        return JsonResponse({"ok": False, "error": f"Cannot stock-in: {first_err}"}, status=400)
                    messages.error(request, f"Cannot stock-in: {first_err}")
                    return render(request, template_name, {"form": form})

                # Set assigned_agent based on user role
                # Agents get stock assigned to them; Managers get None unless explicitly set
                if _model_has_field(InventoryItem, "assigned_agent"):
                    user_is_manager = (
                        request.user.is_staff
                        or request.user.is_superuser
                        or getattr(getattr(request.user, "profile", None), "is_manager", False)
                    )
                    # Also check Membership role
                    if not user_is_manager and biz_id:
                        try:
                            from tenants.models import Membership

                            membership = Membership.objects.filter(
                                user=request.user, business_id=biz_id, role="MANAGER", status="ACTIVE"
                            ).first()
                            if membership:
                                user_is_manager = True
                        except Exception:
                            pass

                    if user_is_manager:
                        # Manager: set to None (unless agent is selected in form - not implemented yet)
                        item.assigned_agent = None
                        if _model_has_field(InventoryItem, "assigned_role"):
                            item.assigned_role = "MANAGER"
                    else:
                        # Agent: assign to themselves
                        item.assigned_agent = request.user
                        if _model_has_field(InventoryItem, "assigned_role"):
                            item.assigned_role = "AGENT"

                # Set other audit fields
                for name in ("created_by", "added_by", "received_by"):
                    if _model_has_field(InventoryItem, name) and not getattr(item, name, None):
                        try:
                            setattr(item, name, request.user)
                            break
                        except Exception:
                            pass

                item.save()

                # Further units with the same barcode / SKU: same fields, new rows.
                for _ in range(quantity - 1):
                    item.pk = None
                    item.id = None
                    item._state.adding = True
                    item.save()

        except IntegrityError as e:
            msg = "Could not save this item (constraint error). Check values and try again."
            if "unique" in str(e).lower() and cleaned_identifier and chosen_field_name:
                msg = f"Item with {chosen_field_name.upper()} {cleaned_identifier} already exists."
            if _wants_json(request):
                return JsonResponse({"ok": False, "error": msg}, status=400)
            messages.error(request, msg)
            return render(request, template_name, {"form": form})
        except Exception:
            log.exception("Scan IN failed")
            if getattr(settings, "DEBUG", False):
                raise
            if _wants_json(request):
                return JsonResponse(
                    {"ok": False, "error": "Unexpected error while saving this item. Please try again."}, status=500
                )
            messages.error(request, "Unexpected error while saving this item. Please try again.")
            return render(request, template_name, {"form": form})

        saved_msg = f"{quantity} items saved." if quantity > 1 else "Item saved."
        if _wants_json(request):
            return JsonResponse({"ok": True, "message": saved_msg, "quantity": quantity})
        messages.success(request, saved_msg)
        return redirect("inventory:stock_list")

    # ===================== GET -> HTML by default =====================
    form = ScanInForm(initial=page_initial)
    form.allow_code = (getattr(biz, "business_kind", "") or "") != "phones"

    # Wire the product queryset so the dropdown shows up
    try:
        Product_qs = _products_queryset_for_business(biz_id)
        if "product" in form.fields and hasattr(form.fields["product"], "queryset"):
            form.fields["product"].queryset = Product_qs
    except Exception:
        pass

    _restrict_location_to_user_store(form, set_initial=True)
    try:
        if dflt_pk is not None:
            for key in ("location", "current_location", "store", "branch"):
                if key in form.fields:
                    form.fields[key].initial = dflt_pk
    except Exception:
        pass

    # Only return JSON when explicitly requested
    if _wants_json(request):
        return JsonResponse(boot)

    # Provide labeled locations so template can render "Business · Location"
    locations, location_default, default_location_obj = _all_business_locations_labeled(biz, biz_id, default_loc)

    ctx = {
        "form": form,
        "default_location": default_loc,
        "loc_is_required": loc_is_required,
        "today": today,
        "active_tab": "scan_in",  # ✅ For sidebar nav highlighting
        # For custom selects:
        "locations": locations,
        "location_default": location_default,
        "products": Product_qs if isinstance(Product_qs, (list, tuple)) else Product_qs,  # expose either way
    }
    return render(request, template_name, ctx)


# inventory/views.py  (append)

# --- put near the top of inventory/views.py (with other helpers) ---
from django.apps import apps
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Sum
from django.http import HttpRequest, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone

from .models import Location as Store


def _get_inventory_model(*names):
    """
    Return the first model that exists in the 'inventory' app from the
    provided candidate names, else None (so views can degrade gracefully).
    """
    for name in names:
        try:
            m = apps.get_model("inventory", name)
            if m:
                return m
        except Exception:
            pass
    return None


# Try old and new names in order of likelihood
AgentStore = _get_inventory_model("AgentLocation", "AgentStore", "StoreLocation", "Location")

import json
from datetime import date


def _is_manager(u):  # adjust to your own permission system
    return getattr(u, "is_staff", False) or u.groups.filter(name__iexact="Manager").exists()


@login_required
def api_geo_ping(request: HttpRequest) -> JsonResponse:
    """
    Agents call this via JS with current geolocation.
    Body: {lat, lon, accuracy}
    Determines agent's current store, updates timer, logs arrival/exit boundaries.
    """
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)
    try:
        body = json.loads(request.body or "{}")
        lat = float(body.get("lat"))
        lon = float(body.get("lon"))
        acc = float(body.get("accuracy") or 0)
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid payload"}, status=400)

    # Which store is the agent tied to?
    try:
        asg = request.user.agent_store
    except AgentStore.DoesNotExist:
        return JsonResponse({"ok": False, "error": "No store assignment"}, status=400)
    store = asg.store

    now = timezone.now()
    timer, _ = WorkTimer.objects.get_or_create(user=request.user, store=store, day=timezone.localdate())

    # Previous state
    was_in = timer.in_range

    res = timer.apply_ping(now, lat, lon)  # updates state and accumulators

    # Emit arrival/exit edges
    now_in = res["in_range"]
    if now_in != was_in:
        TimeEvent.objects.create(
            user=request.user,
            store=store,
            kind=(TimeEvent.ARRIVAL if now_in else TimeEvent.EXIT),
            at=now,
            latitude=lat,
            longitude=lon,
            accuracy_m=acc,
            distance_m=res["distance_m"],
        )

    return JsonResponse({"ok": True, **res})


@login_required
@user_passes_test(_is_manager)
def api_timers(request: HttpRequest) -> JsonResponse:
    """
    Manager: live timers for my stores (today).
    Optional query: store=<id>
    """
    store_id = request.GET.get("store")
    stores = Store.objects.filter(manager=request.user)
    if store_id:
        stores = stores.filter(pk=store_id)

    day = timezone.localdate()
    data = []
    for st in stores:
        tms = WorkTimer.objects.filter(store=st, day=day).select_related("user")
        for t in tms:
            data.append(
                {
                    "store": st.name,
                    "user": t.user.get_username(),
                    "in_range": t.in_range,
                    "work_s": t.work_seconds,
                    "away_s": t.away_seconds,
                }
            )
    return JsonResponse({"ok": True, "items": data})


@login_required
@user_passes_test(_is_manager)
def api_month_summary(request: HttpRequest) -> JsonResponse:
    """
    Manager monthly totals per agent for a store.
    Query: store=<id>&month=YYYY-MM
    """
    store_id = request.GET.get("store")
    if not store_id:
        return JsonResponse({"ok": False, "error": "store is required"}, status=400)
    store = get_object_or_404(Store, pk=store_id, manager=request.user)

    month = request.GET.get("month")
    if month:
        y, m = map(int, month.split("-"))
        start = date(y, m, 1)
    else:
        today = timezone.localdate()
        start = date(today.year, today.month, 1)
    # end boundary
    if start.month == 12:
        end = date(start.year + 1, 1, 1)
    else:
        end = date(start.year, start.month + 1, 1)

    qs = WorkTimer.objects.filter(store=store, day__gte=start, day__lt=end).select_related("user")
    # aggregate per user
    aggregates = {}
    for t in qs:
        key = t.user.get_username()
        agg = aggregates.setdefault(key, {"user": key, "work_s": 0, "away_s": 0})
        agg["work_s"] += t.work_seconds
        agg["away_s"] += t.away_seconds

    items = list(aggregates.values())
    # grand totals for pie
    total_work = sum(i["work_s"] for i in items)
    total_away = sum(i["away_s"] for i in items)

    return JsonResponse({"ok": True, "items": items, "totals": {"work_s": total_work, "away_s": total_away}})


# inventory/views.py (optional simple form)
from django import forms
from django.shortcuts import render


class StoreGeoForm(forms.ModelForm):
    class Meta:
        model = Store
        fields = ("name", "latitude", "longitude", "geofence_radius_m")


@login_required
@user_passes_test(_is_manager)
def store_settings(request, pk: int):
    store = get_object_or_404(Store, pk=pk, manager=request.user)
    if request.method == "POST":
        form = StoreGeoForm(request.POST, instance=store)
        if form.is_valid():
            form.save()
            return redirect("inventory:time_logs")
    else:
        form = StoreGeoForm(instance=store)
    return render(request, "inventory/store_settings.html", {"form": form, "store": store})


@login_required
@user_passes_test(_is_manager)
def transfer_agent(request: HttpRequest, pk: int, user_id: int):
    """
    Move an agent to another store (manager-owned only).
    """
    store = get_object_or_404(Store, pk=pk, manager=request.user)
    asg = get_object_or_404(AgentStore, user_id=user_id)
    asg.store = store
    asg.save(update_fields=["store"])
    return redirect("inventory:time_logs")  # adjust to your time logs route name


def merch_product_create(request):
    """
    Add Product page (renders MerchProductForm + inline price rows).
    If POST is valid, saves and redirects to stock list.
    """
    log = logging.getLogger(__name__)
    log.info("merch_product_create: %s %s", request.method, request.path)

    # If your middleware attaches an active business to the request,
    # grab it so the form can scope choices correctly.
    business = getattr(request, "business", None) or getattr(request, "active_business", None)

    if request.method == "POST":
        form = MerchProductForm(request.POST, business=business)
        formset = MerchUnitPriceFormSet(request.POST, prefix="unitprice_set")
        if form.is_valid() and formset.is_valid():
            product = form.save()
            formset.instance = product
            formset.save()
            messages.success(request, "Product created.")
            try:
                return redirect("inventory:stock_list")
            except Exception:
                return redirect("/inventory/list/")
    else:
        form = MerchProductForm(business=business)
        formset = MerchUnitPriceFormSet(prefix="unitprice_set")

    ctx = {"form": form, "formset": formset}
    return render(request, "inventory/product_create.html", ctx)


# inventory/views.py


from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

# ----- Optional Sales model (Order) ---------------------------------
# If the sales app (or Order model) isn't available, fall back gracefully.
try:
    from sales.models import Order  # type: ignore
except Exception:
    Order = None  # type: ignore[assignment]


# inventory/views.py


from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

# ---- optional Purchase Order model (from wallet app) ----
try:
    from wallet.models import AdminPurchaseOrder as Order  # type: ignore
except Exception:
    try:
        from sales.models import Order  # type: ignore
    except Exception:
        Order = None  # type: ignore[assignment]


@login_required
@require_GET
def orders_list(request: HttpRequest) -> HttpResponse:
    """
    Orders table page for purchase orders from suppliers.
    If Order exists, paginate it; otherwise show a friendly empty state.
    """
    if Order is None:
        return render(
            request,
            "inventory/orders_list.html",
            {"page_obj": None, "orders": [], "message": "Orders model not available yet."},
        )

    qs = _purchase_order_queryset_for_request(request).order_by("-id")

    # optional filters
    status = request.GET.get("status")
    if status:
        try:
            qs = qs.filter(status=status)
        except Exception:
            pass

    q = request.GET.get("q")
    if q:
        for field in ("reference", "number", "customer_name"):
            try:
                qs = qs.filter(**{f"{field}__icontains": q})
                break
            except Exception:
                continue

    try:
        per_page = int(request.GET.get("per_page") or 25)
    except Exception:
        per_page = 25

    paginator = Paginator(qs, per_page)
    page_obj = paginator.get_page(request.GET.get("page"))

    # Build context with safe defaults
    ctx = {
        "page_obj": page_obj,
        "orders": page_obj.object_list,
        "active_tab": request.GET.get("tab", "all"),  # Default to "all" if not specified
    }

    return render(
        request,
        "inventory/orders_list.html",
        ctx,
    )


@login_required
@require_GET
def po_invoice(request: HttpRequest, po_id: int) -> HttpResponse:
    """
    Display a single purchase order in an invoice-style format.
    Can be printed or downloaded as PDF.
    """
    if Order is None:
        return render(request, "inventory/order_not_found.html", {"message": "Order model is not available."}, status=501)

    order = _purchase_order_queryset_for_request(request).filter(pk=po_id).first()
    if order is None:
        return render(
            request,
            "inventory/order_not_found.html",
            {"message": "Purchase order not found for the current business.", "po_id": po_id},
            status=404,
        )

    # Get order items if they exist
    items = []
    if hasattr(order, "items"):
        try:
            items = list(order.items.select_related("product").all())
        except Exception:
            items = list(order.items.all())

    business = get_active_business(request)
    if request.path.endswith("/download/") or request.GET.get("format") == "pdf":
        return _purchase_order_pdf_response(order, items, business, request)

    return render(
        request,
        "inventory/order_invoice.html",
        {
            "order": order,
            "items": items,
            "business": business,
            "header_title": f"Purchase Order #{order.id}",
            "active_nav": "orders",
        },
    )


def _purchase_order_queryset_for_request(request: HttpRequest):
    if Order is None:
        return None
    qs = Order.objects.all()
    business = get_active_business(request)
    if getattr(request.user, "is_superuser", False) and business is None:
        return qs
    try:
        fields = {f.name for f in Order._meta.get_fields()}
    except Exception:
        fields = set()
    if business is not None and ("business" in fields or "business_id" in fields):
        try:
            scoped_qs = qs.filter(business=business)
            if scoped_qs.exists():
                return scoped_qs
        except Exception:
            pass
    if business is not None and ("created_by" in fields or "created_by_id" in fields):
        try:
            from tenants.models import Membership
            user_ids = list(
                Membership.objects.filter(business=business, status="ACTIVE").values_list("user_id", flat=True)
            )
            return qs.filter(created_by_id__in=user_ids)
        except Exception:
            pass
    return qs.none()


def _purchase_order_pdf_response(order, items, business, request: HttpRequest) -> HttpResponse:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        import io
    except Exception:
        response = render(request, "inventory/order_invoice.html", {"order": order, "items": items, "business": business})
        response["Content-Disposition"] = f'attachment; filename="purchase-order-{order.id}.html"'
        return response

    def money(value):
        try:
            return f"{getattr(order, 'currency', 'MWK') or 'MWK'} {value:,.2f}"
        except Exception:
            return str(value or "")

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=38, rightMargin=38, topMargin=36, bottomMargin=30)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("POInvoiceTitle", parent=styles["Heading1"], textColor=colors.HexColor("#065f46"), fontSize=18)
    business_name = getattr(business, "name", "") or getattr(getattr(order, "business", None), "name", "") or "Emajinet"
    rows = [["Item", "Model", "Code/SKU", "Qty", "Unit Cost", "Line Total"]]
    for item in items:
        product = getattr(item, "product", None)
        name = getattr(product, "name", None) or str(product or "Item")
        model = getattr(product, "model", "") or ""
        code = getattr(product, "code", "") or ""
        qty = getattr(item, "quantity", getattr(item, "qty", ""))
        unit = getattr(item, "unit_price", getattr(item, "unit_cost", 0))
        total = getattr(item, "line_total", getattr(item, "total", 0))
        rows.append([name, model, code, qty, money(unit), money(total)])
    if len(rows) == 1:
        rows.append(["No items recorded", "", "", "", "", ""])
    rows.extend([
        ["", "", "", "", "Subtotal", money(getattr(order, "subtotal", 0))],
        ["", "", "", "", "Total", money(getattr(order, "total", 0))],
    ])
    table = Table(rows, repeatRows=1, colWidths=[160, 90, 80, 45, 95, 105])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#065f46")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -3), [colors.white, colors.HexColor("#f8fafc")]),
        ("FONTNAME", (4, -2), (-1, -1), "Helvetica-Bold"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    contact = " | ".join(v for v in [getattr(order, "supplier_email", ""), getattr(order, "supplier_phone", "")] if v)
    prepared_by = getattr(getattr(order, "created_by", None), "get_username", lambda: "")()
    elements = [
        Paragraph("Purchase Order", title_style),
        Paragraph(f"{business_name} | PO-{order.id:05d}", styles["Normal"]),
        Spacer(1, 12),
        Table(
            [
                ["Supplier", getattr(order, "supplier_name", "") or "Not specified"],
                ["Contact", contact or "Not specified"],
                ["Order date", getattr(order, "created_at", None).strftime("%Y-%m-%d") if getattr(order, "created_at", None) else ""],
                ["Status", str(getattr(order, "status", "") or "").title()],
                ["Expected delivery", getattr(order, "expected_delivery_date", "") or "Not specified"],
                ["Payment terms", getattr(order, "payment_terms", "") or "Not specified"],
                ["Prepared by", prepared_by],
            ],
            colWidths=[140, 360],
            style=[
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d1fae5")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ],
        ),
        Spacer(1, 14),
        table,
        Spacer(1, 16),
        Paragraph(getattr(order, "notes", "") or "", styles["Normal"]),
        Spacer(1, 24),
        Paragraph("Signature: ____________________________    Date: __________________", styles["Normal"]),
    ]
    doc.build(elements)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="purchase-order-{order.id:05d}.pdf"'
    return response


from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBase
from django.shortcuts import redirect, render
from django.template.exceptions import TemplateDoesNotExist
from django.urls import NoReverseMatch, reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


def _normalize_response(request, resp):
    """
    Ensure we always return a Django HttpResponse, never a tuple.
    Handles common mistakes like (response,), (response, status),
    or (template_name, ctx).
    """
    if isinstance(resp, (HttpResponse, HttpResponseBase)):
        return resp
    if isinstance(resp, tuple):
        # If one of the items is an HttpResponse, return it.
        for item in resp:
            if isinstance(item, (HttpResponse, HttpResponseBase)) or hasattr(item, "has_header"):
                return item
        # Maybe got (template_name, context) by mistake â€” render it.
        if len(resp) == 2 and isinstance(resp[0], str) and isinstance(resp[1], dict):
            return render(request, resp[0], resp[1])
        # Fallback: just take the first element if it quacks like a response
        first = resp[0]
        if hasattr(first, "has_header"):
            return first
        raise TypeError(f"Unexpected tuple return from view: {type(resp)} {resp!r}")
    return resp  # allow None for gates; caller should handle


from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBase
from django.shortcuts import redirect, render
from django.template.exceptions import TemplateDoesNotExist
from django.urls import NoReverseMatch, reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


def _as_http_response(resp):
    """Return resp if it is a real HttpResponse, else None."""
    if isinstance(resp, (HttpResponse, HttpResponseBase)) or hasattr(resp, "has_header"):
        return resp
    return None


@never_cache
@login_required
@require_GET
def place_order_page(request):
    """
    Purchase Order page (manager/admin only).
    - Requires an active business (tenant).
    - Soft OTP gate (no @otp_required to avoid AttributeError when OTP isn't wired).
    - Robust to helpers that accidentally return tuples.
    """

    # ---- tenant gate ----
    gate = _require_active_business(request)

    # _require_active_business sometimes returns tuples; handle them:
    #   - (HttpResponse, ...) -> return that response
    #   - (<Business ...>, None) or (<Business ...>, biz_id) -> OK (treat as None)
    #   - anything else tuple: scan for an HttpResponse; otherwise ignore
    if isinstance(gate, tuple):
        # 1) If any element is an HttpResponse, return it
        for item in gate:
            hr = _as_http_response(item)
            if hr is not None:
                return hr
        # 2) If first element looks like a Business instance, treat as "gate passed"
        first = gate[0] if gate else None
        looks_like_business = (
            first is not None
            and hasattr(first, "_meta")
            and getattr(getattr(first, "_meta", None), "model_name", "") == "business"
        )
        if looks_like_business:
            gate = None
        else:
            # Fallthrough: nothing actionable in the tuple; treat as no gate
            gate = None

    # If gate is a plain HttpResponse (redirect, etc.), return it
    if _as_http_response(gate) is not None:
        return gate

    # ---- soft OTP gate (DON'T use @otp_required here) ----
    is_otp_verified = True
    try:
        if hasattr(request.user, "is_verified") and callable(request.user.is_verified):
            is_otp_verified = bool(request.user.is_verified())
    except Exception:
        is_otp_verified = True  # fail-open

    if not is_otp_verified:
        messages.error(request, "Please complete 2-factor verification to place orders.")
        try:
            return redirect(reverse("two_factor:login"))
        except NoReverseMatch:
            return redirect("accounts:login")

    # ---- role gate ----
    if not _is_manager_or_admin(request.user):
        messages.error(request, "Only managers or admins can place purchase orders.")
        return redirect("inventory:stock_list")

    # ---- render page ----
    ctx = {}
    try:
        return render(request, "inventory/place_order.html", ctx)
    except TemplateDoesNotExist:
        return render(request, "inventory/place_order_fallback.html", ctx)


# ---------------------------------------------------------------------------
# API: MARK SOLD
# ---------------------------------------------------------------------------

# inventory/views_api.py  (or wherever api_mark_sold lives)

import json

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

# assumes these helpers / models already exist in your codebase
# _require_active_business, _is_auditor, _model_has_field,
# _biz_filter_kwargs, _attach_business_kwargs, _audit,
# InventoryItem, Location, Sale


def _parse_sold_date(val):
    """
    Accepts 'YYYY-MM-DD' or returns today's local date.
    """
    if not val:
        return timezone.localdate()
    try:
        # Be generous about inputâ€”DateInput sends YYYY-MM-DD
        return timezone.datetime.strptime(str(val), "%Y-%m-%d").date()
    except Exception:
        return timezone.localdate()


def _sold_choice_for(model):
    """
    If the model defines a SOLD constant/choice (e.g. STATUS_SOLD / SOLD),
    use it. Otherwise fall back to literal 'SOLD'.
    """
    for attr in ("STATUS_SOLD", "STATE_SOLD", "STATUS__SOLD", "SOLD"):
        if hasattr(model, attr):
            return getattr(model, attr)
    # fall back to string
    return "SOLD"


import json

from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

# ---------------------------
# tiny local helpers (single source of truth)
# ---------------------------


def _model_has_field(model, name: str) -> bool:
    try:
        model._meta.get_field(name)
        return True
    except Exception:
        return False


def _active_business_from_request(request):
    """Return (biz, biz_id) without relying on custom middleware."""
    biz = getattr(request, "business", None)
    return biz, getattr(biz, "id", None)


def _biz_filter_kwargs(model, biz_id):
    """Map a business id onto the model using common FK names."""
    names = {f.name for f in model._meta.get_fields()}
    if "business_id" in names:
        return {"business_id": biz_id}
    if "tenant_id" in names:
        return {"tenant_id": biz_id}
    if "store_id" in names:
        return {"store_id": biz_id}
    if "business" in names:
        return {"business_id": biz_id}
    return {}


def _sold_status_key(model):
    """
    Resolve the *internal* choice key for 'sold' on the model.status field.
    Works with TextChoices/choices list. Falls back to 'SOLD'.
    """
    try:
        f = model._meta.get_field("status")
        choices = getattr(f, "choices", None)
        if choices:
            for pair in choices:
                try:
                    key, label = pair
                except Exception:
                    key = getattr(pair, "value", None)
                    label = getattr(pair, "label", None) or getattr(pair, "name", None)
                if (label and "sold" in str(label).lower()) or (key and str(key).upper() == "SOLD"):
                    return key
    except Exception:
        pass
    return "SOLD"


def _bool_field_set(obj, name, value):
    if _model_has_field(obj.__class__, name):
        try:
            setattr(obj, name, value)
            return True
        except Exception:
            pass
    return False


def _parse_date(value):
    if not value:
        return timezone.localdate()
    try:
        # support "YYYY-MM-DD" or full ISO; strip time if present
        dt = timezone.datetime.fromisoformat(str(value))
        return dt.date()
    except Exception:
        return timezone.localdate()


def _get_item_for_probe_or_update(InventoryItem, biz_id, code):
    """
    Single fetch path used by both endpoints.
    Looks up by IMEI first, then by serial if present.
    Uses _base_manager + explicit business scoping.
    """
    base = InventoryItem._base_manager
    if biz_id is not None:
        base = base.filter(**_biz_filter_kwargs(InventoryItem, biz_id))

    # Decide which identifiers the model supports
    by = None
    if _model_has_field(InventoryItem, "imei") and code.isdigit():
        by = {"imei": code}
    elif _model_has_field(InventoryItem, "serial"):
        by = {"serial": code}

    if not by:
        return None

    try:
        return base.get(**by)
    except InventoryItem.DoesNotExist:
        return None


# ---------------------------
# PROBE: what is this codeâ€™s stock status?
# ---------------------------

# ---------------------------
# STOCK PROBE (used by Scan SOLD)
# SELL (mark as SOLD)
# ---------------------------

import json
from datetime import datetime

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

# ---------- tiny helpers (kept local so these views are self-contained) ----------


def _digits(s):
    return "".join(ch for ch in str(s or "") if ch.isdigit())


def _normalize_code(s: str) -> str:
    """
    For phone IMEIs we prefer digits-only; otherwise return the stripped string.
    If the string contains 15+ digits, use the first 15 (common IMEI label noise).
    """
    d = _digits(s)
    if len(d) >= 15:
        return d[:15]
    return (s or "").strip()


def _model_has_field(model, name: str) -> bool:
    try:
        model._meta.get_field(name)
        return True
    except Exception:
        return False


def _bool_field_present(model, name: str) -> bool:
    return _model_has_field(model, name)


def _active_business_from_request(request):
    """Best-effort (replace with your global helper if you have one)."""
    biz = getattr(request, "business", None)
    return biz, getattr(biz, "id", None)


def _biz_filter_kwargs(model, biz_id):
    """Map business id onto common FK names the model may use."""
    try:
        names = {f.name for f in model._meta.get_fields()}
    except Exception:
        names = set()
    if "business_id" in names:
        return {"business_id": biz_id}
    if "tenant_id" in names:
        return {"tenant_id": biz_id}
    if "store_id" in names:
        return {"store_id": biz_id}
    if "business" in names:
        return {"business_id": biz_id}
    return {}


def _sold_status_key(model):
    """
    Return the internal key for 'Sold' from choices; fall back sanely.
    Works with TextChoices/IntegerChoices or tuple choices.
    """
    try:
        f = model._meta.get_field("status")
        choices = getattr(f, "choices", None)
        if choices:
            for pair in choices:
                try:
                    key, label = pair
                except Exception:
                    key = getattr(pair, "value", None)
                    label = getattr(pair, "label", None) or getattr(pair, "name", None)
                if label and "sold" in str(label).lower():
                    return key
    except Exception:
        pass
    return "SOLD"


def _parse_date(d):
    if not d:
        return timezone.localdate()
    try:
        if isinstance(d, str):
            # Accept YYYY-MM-DD or ISO
            if len(d) == 10 and d[4] == "-" and d[7] == "-":
                return datetime.strptime(d, "%Y-%m-%d").date()
            return datetime.fromisoformat(d.replace("Z", "+00:00")).date()
        # If a datetime/date slipped through
        if isinstance(d, datetime):
            return d.date()
        return timezone.localdate()
    except Exception:
        return timezone.localdate()


def _get_item_for_probe_or_update(InventoryItem, biz_id, raw_code):
    """
    Find the best candidate for the given code within a business.
    Prefer an in-stock/unsold item; otherwise return the newest matching row.
    """
    code = _normalize_code(raw_code)
    scoped = InventoryItem._base_manager.filter(**_biz_filter_kwargs(InventoryItem, biz_id))

    # build filter by model fields
    if _model_has_field(InventoryItem, "imei"):
        code_filter = {"imei": code}
    elif _model_has_field(InventoryItem, "serial"):
        code_filter = {"serial": code}
    else:
        return None

    sold_key = _sold_status_key(InventoryItem)

    # Try unsold first
    qs = scoped.filter(**code_filter)
    try_unsold = qs
    if _model_has_field(InventoryItem, "status"):
        try_unsold = try_unsold.exclude(status=sold_key)
    if _bool_field_present(InventoryItem, "in_stock"):
        try_unsold = try_unsold.filter(in_stock=True)
    item = try_unsold.order_by("-id").first()
    if item:
        return item

    # Fallback to any match
    return qs.order_by("-id").first()


def _stored_location_meta(item):
    """Return (location_id, location_name) from either current_location or location."""
    loc_id = None
    loc_name = None
    try:
        if hasattr(item, "current_location") and getattr(item, "current_location_id", None):
            loc_id = item.current_location_id
            try:
                loc_name = getattr(item.current_location, "name", None)
            except Exception:
                pass
        elif hasattr(item, "location") and getattr(item, "location_id", None):
            loc_id = item.location_id
            try:
                loc_name = getattr(item.location, "name", None)
            except Exception:
                pass
    except Exception:
        pass
    return loc_id, loc_name


# -----------------------------------------------------------------------------


@never_cache
@require_GET
def api_stock_status(request):
    """
    Return a normalized stock snapshot used by the scan-sold UI.
    Always 200 when 'code' is provided.
    """
    try:
        code_in = (request.GET.get("code") or request.GET.get("q") or "").strip()
    except Exception:
        code_in = ""

    if not code_in:
        # The UI expects 400 only when missing input.
        return JsonResponse({"ok": False, "error": "Missing code"}, status=400)

    # Optional location to detect mismatches
    probe_loc_id = None
    try:
        probe_loc_id = int(request.GET.get("location_id") or 0) or None
    except Exception:
        probe_loc_id = None

    try:
        from inventory.models import InventoryItem
    except Exception:
        return JsonResponse({"ok": False, "error": "Inventory model missing"}, status=500)

    _, biz_id = _active_business_from_request(request)
    if not biz_id:
        return JsonResponse({"ok": False, "error": "No active business"}, status=200)

    item = _get_item_for_probe_or_update(InventoryItem, biz_id, code_in)
    if not item:
        return JsonResponse(
            {
                "ok": True,
                "found": False,
                "exists": False,
                "in_stock": False,
                "mismatch": False,
                "code": _normalize_code(code_in),
            },
            status=200,
        )

    sold_key = _sold_status_key(InventoryItem)
    status_val = getattr(item, "status", None)
    is_sold = str(status_val) == str(sold_key)

    loc_id, loc_name = _stored_location_meta(item)
    mismatch = bool(probe_loc_id and loc_id and int(probe_loc_id) != int(loc_id))

    data = {
        "ok": True,
        "found": True,
        "exists": True,
        "code": _normalize_code(code_in),
        "status": str(status_val) if status_val is not None else None,
        "is_sold": is_sold,
        "sold_at": getattr(item, "sold_at", None).isoformat() if getattr(item, "sold_at", None) else None,
        "selling_price": getattr(item, "selling_price", None),
        "location_id": loc_id,
        "location_name": loc_name,
        # UI flags:
        "in_stock": not is_sold,
        "is_active": bool(getattr(item, "is_active", True)),
        "mismatch": mismatch,
    }
    return JsonResponse(data, status=200)


# ---------------------------
# SELL: mark item as SOLD
# ---------------------------


@never_cache
@require_POST
@transaction.atomic
def api_mark_sold(request):
    """
    Atomically mark one item as SOLD (tenant-scoped) using a single UPDATE where possible.
    Returns a normalized snapshot your probe understands.
    """
    # ---- Parse body (JSON or form) ----
    try:
        ctype = (request.headers.get("Content-Type") or request.content_type or "").lower()
        payload = json.loads(request.body or "{}") if "application/json" in ctype else request.POST
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    code_in = (payload.get("imei") or payload.get("serial") or payload.get("code") or "").strip()
    if not code_in:
        return JsonResponse({"ok": False, "error": "Missing IMEI/serial."}, status=400)
    code = _normalize_code(code_in)

    raw_price = payload.get("price", None)
    raw_loc = payload.get("location_id") or payload.get("location") or payload.get("current_location")
    sold_date_in = payload.get("sold_date") or payload.get("soldAt")

    # ---- Validate price if provided ----
    price_val = None
    if raw_price not in (None, ""):
        try:
            price_val = float(raw_price)
            if price_val < 0:
                return JsonResponse({"ok": False, "error": "Price must be non-negative."}, status=400)
        except Exception:
            return JsonResponse({"ok": False, "error": "Invalid price format."}, status=400)

    sold_date = _parse_date(sold_date_in)

    # ---- Business context ----
    try:
        from inventory.models import InventoryItem
    except Exception:
        return JsonResponse({"ok": False, "error": "Inventory model missing."}, status=500)

    try:
        from inventory.models import Location
    except Exception:
        Location = None  # type: ignore

    biz, biz_id = _active_business_from_request(request)
    if biz_id is None:
        return JsonResponse({"ok": False, "error": "No active business."}, status=403)

    # ---- Resolve SOLD key and location FK name ----
    sold_key = _sold_status_key(InventoryItem)

    loc_fk = None
    if _model_has_field(InventoryItem, "current_location"):
        loc_fk = "current_location_id"
    elif _model_has_field(InventoryItem, "location"):
        loc_fk = "location_id"

    # Optional: validate provided location belongs to this business
    loc_id = None
    if raw_loc not in (None, "", 0, "0"):
        try:
            loc_id = int(raw_loc)
        except Exception:
            return JsonResponse({"ok": False, "error": "Invalid location id."}, status=400)
        if Location is not None and loc_fk:
            try:
                names = {f.name for f in Location._meta.get_fields()}
            except Exception:
                names = set()
            lqs = getattr(Location, "_base_manager", Location.objects).all()
            if "business_id" in names:
                lqs = lqs.filter(business_id=biz_id)
            elif "tenant_id" in names:
                lqs = lqs.filter(tenant_id=biz_id)
            elif "store_id" in names:
                lqs = lqs.filter(store_id=biz_id)
            if not lqs.filter(id=loc_id).exists():
                return JsonResponse({"ok": False, "error": "That location is not in your store."}, status=403)

    # ---- Build a tenant-scoped queryset via _base_manager ----
    scoped = InventoryItem._base_manager.filter(**_biz_filter_kwargs(InventoryItem, biz_id))

    # Find by IMEI first, otherwise by serial if present in the model
    if _model_has_field(InventoryItem, "imei"):
        find_q = {"imei": code}
    elif _model_has_field(InventoryItem, "serial"):
        find_q = {"serial": code}
    else:
        return JsonResponse({"ok": False, "error": "Inventory model lacks imei/serial fields."}, status=500)

    # ---- Idempotency check: is it already SOLD? ----
    try:
        existing = scoped.only("id", "status", "sold_at", "selling_price", loc_fk or "id").get(**find_q)
        if str(getattr(existing, "status", "")) == str(sold_key):
            loc_id_now, _loc_name = _stored_location_meta(existing)
            return JsonResponse(
                {
                    "ok": True,
                    "already_sold": True,
                    "code": code,
                    "status": str(existing.status),
                    "is_sold": True,
                    "sold_at": existing.sold_at.isoformat() if getattr(existing, "sold_at", None) else None,
                    "selling_price": getattr(existing, "selling_price", None),
                    "location_id": loc_id_now,
                    "in_stock": False,
                    "is_active": bool(getattr(existing, "is_active", True)),
                }
            )
    except InventoryItem.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Item not found in your store."}, status=404)

    # ---- Compose UPDATE fields (only those that exist on the model) ----
    update_fields = {}
    if _model_has_field(InventoryItem, "status"):
        update_fields["status"] = sold_key
    if _model_has_field(InventoryItem, "sold_at"):
        # Convert date to datetime at local midnight for consistency
        update_fields["sold_at"] = timezone.make_aware(datetime(sold_date.year, sold_date.month, sold_date.day))
    if _model_has_field(InventoryItem, "selling_price") and (price_val is not None):
        update_fields["selling_price"] = price_val
    if _bool_field_present(InventoryItem, "in_stock"):
        update_fields["in_stock"] = False
    # CRITICAL: DO NOT set is_active=False when selling!
    # is_active=False is ONLY for voided/deleted items (Data Correction feature)
    # Sold items must remain is_active=True to be counted in KPIs
    # REMOVED: update_fields["is_active"] = False  # This was a bug!
    if loc_fk and (loc_id is not None):
        update_fields[loc_fk] = loc_id

    if not update_fields:
        return JsonResponse({"ok": False, "error": "No updatable fields found on model."}, status=500)

    # ---- Perform the UPDATE atomically and check the rowcount ----
    rows_changed = scoped.filter(**find_q).update(**update_fields)
    if rows_changed == 0:
        return JsonResponse({"ok": False, "error": "Item not found or not in your store."}, status=404)

    # ---- Reload the row (via _base_manager) for the response snapshot ----
    item = scoped.get(**find_q)

    # Best-effort Sale row
    try:
        from sales.models import Sale

        sale_kwargs = {
            "item": item if "item" in {f.name for f in Sale._meta.get_fields()} else None,
            "agent": request.user if "agent" in {f.name for f in Sale._meta.get_fields()} else None,
            "price": getattr(item, "selling_price", None) or (price_val or 0)
            if "price" in {f.name for f in Sale._meta.get_fields()}
            else None,
            "sold_at": getattr(item, "sold_at", None) or timezone.now()
            if "sold_at" in {f.name for f in Sale._meta.get_fields()}
            else None,
        }
        sale_names = {f.name for f in Sale._meta.get_fields()}
        if "business_id" in sale_names:
            sale_kwargs["business_id"] = biz_id
        if "location_id" in sale_names:
            # Use the item’s current stored location for the Sale row if available
            cur_loc_id, _ = _stored_location_meta(item)
            if cur_loc_id:
                sale_kwargs["location_id"] = cur_loc_id
        Sale.objects.create(**{k: v for k, v in sale_kwargs.items() if v is not None})
    except Exception:
        pass

    loc_id_now, _loc_name = _stored_location_meta(item)
    resp = {
        "ok": True,
        "result": "sold",
        "code": code,
        "status": str(getattr(item, "status", "")),
        "is_sold": True,
        "sold_at": item.sold_at.isoformat() if getattr(item, "sold_at", None) else None,
        "selling_price": getattr(item, "selling_price", None),
        "location_id": loc_id_now,
        "in_stock": False if _bool_field_present(InventoryItem, "in_stock") else False,
        "is_active": bool(getattr(item, "is_active", True)),
        # temporary debug to verify persistence paths; remove when satisfied:
        "debug": {"rows_changed": rows_changed, "loc_fk": loc_fk, "biz_id": biz_id},
    }
    return JsonResponse(resp, status=200)


# ---------------------------------------------------------------------------
# SAFE DEFAULT LOCATION PICKER + UTILITIES
# ---------------------------------------------------------------------------
# --- Safe renderer used by inventory_dashboard -----------------------------
import json

from django.http import HttpResponse
from django.shortcuts import render
from django.template.exceptions import TemplateDoesNotExist


def _render_dashboard_safe(request, context, today=None, mtd_count=0, all_time_count=0):
    """
    Render the dashboard template. If it's missing, return a minimal HTML fallback
    so the view never crashes.
    """
    # make sure key KPIs exist even if caller forgot to set them
    context = dict(context or {})
    context.setdefault("today_count", context.get("today_count", 0))
    context.setdefault("mtd_count", context.get("mtd_count", mtd_count))
    context.setdefault("all_time_count", context.get("all_time_count", all_time_count))
    context.setdefault("active_tab", "inventory_dashboard")  # ✅ For sidebar nav highlighting

    # ✅ PHONES DASHBOARD FIX: Provide safe defaults for template variables
    # Map from existing metrics where possible, otherwise default to 0
    context.setdefault("items_in_stock", context.get("jug_count", 0))
    context.setdefault("active_stock_count", context.get("jug_count", 0))
    context.setdefault("units_sold", context.get("window_count", 0) or context.get("today_count", 0))
    context.setdefault("total_units", context.get("window_count", 0) or context.get("today_count", 0))
    context.setdefault("revenue_total", context.get("window_revenue", 0.0) or context.get("today_total", 0.0))
    context.setdefault("total_revenue", context.get("window_revenue", 0.0) or context.get("today_total", 0.0))
    context.setdefault("costs_total", 0)  # for now, business costs; we'll wire it from Costs later
    context.setdefault("profit_total", 0)  # for now, can later be revenue_total - costs_total
    context.setdefault("low_items", 0)  # low/out of stock items count

    # Profit panel variables (used by partials/profit_panel.html)
    context.setdefault("revenue", context.get("window_revenue", 0.0) or context.get("today_total", 0.0))
    context.setdefault("costs", 0)
    context.setdefault("profit", 0)

    try:
        return render(request, "inventory/dashboard.html", context)
    except TemplateDoesNotExist:
        # Fallback so you still see something while wiring templates
        kpis = {
            "today_count": context.get("today_count"),
            "mtd_count": context.get("mtd_count"),
            "all_time_count": context.get("all_time_count"),
            "period": context.get("period"),
            "range": context.get("range"),
        }
        html = f"""
        <html><head><title>Inventory Â· Dashboard (fallback)</title></head>
        <body style="font-family:system-ui,Segoe UI,Arial;margin:24px">
          <h2>Inventory Dashboard</h2>
          <p><em>Template <code>inventory/dashboard.html</code> not found. Showing fallback.</em></p>
          <pre>{json.dumps(kpis, indent=2)}</pre>
        </body></html>
        """
        return HttpResponse(html)


from django.apps import apps
from django.db.models import QuerySet


def _inv_base(qs: QuerySet, start_dt=None, end_dt=None, time_fields=("created_at",)):
    """
    Apply a standard inventory filter base:
      - optional date range across given time_fields
    Returns the filtered queryset.
    """
    if start_dt and end_dt:
        q = Q()
        for f in time_fields:
            q |= Q(**{f"{f}__gte": start_dt, f"{f}__lte": end_dt})
        qs = qs.filter(q)
    return qs


def _pick_manager(*models):
    """Return the first available .objects manager from the given model classes."""
    for m in models:
        if m is not None:
            mgr = getattr(m, "objects", None)
            if mgr is not None:
                return mgr
    return None


def _maybe_model(*model_paths):
    """
    Return the first existing model from the provided candidates.
    Accepts either 'app_label.Model' or just 'Model' (assumes 'inventory').
    """
    for m in model_paths:
        try:
            if "." in m:
                app_label, model_name = m.split(".", 1)
            else:
                app_label, model_name = "inventory", m
            Model = apps.get_model(app_label, model_name)
            if Model is not None:
                return Model
        except LookupError:
            continue
    return None


def _has_field(model, name: str) -> bool:
    return any(getattr(f, "name", None) == name for f in model._meta.get_fields())


def default_location_for_request(request):
    """
    Try hard to fetch a sensible default stock location for this tenant/user.
    Returns an instance or None. NEVER raises if the model doesn't exist.
    """
    LocationModel = _maybe_model(
        "inventory.Location",  # common
        "inventory.StockLocation",  # alt naming
        "inventory.Branch",  # some projects
        "core.Location",  # fallback if kept in core app
    )
    if not LocationModel:
        return None

    qs = _scoped(LocationModel.objects.all(), request)

    # Prefer explicit default flags if present
    for flag in ("is_default", "default", "is_primary"):
        if _has_field(LocationModel, flag):
            obj = qs.filter(**{flag: True}).first()
            if obj:
                return obj

    # If there's a user relation, try that
    user = getattr(request, "user", None)
    if user and _has_field(LocationModel, "user"):
        obj = qs.filter(user=user).first()
        if obj:
            return obj

    # Otherwise, just take the first visible location for this tenant
    return qs.first()


# ---------------------------------------------------------------------------
# ROLE HELPERS (light wrappers)
# ---------------------------------------------------------------------------


def _truthy(obj, *names, default=False):
    """Safely read any of the provided attribute names as a boolean."""
    for n in names:
        try:
            v = getattr(obj, n)
            if isinstance(v, bool):
                return v
            if isinstance(v, (int, str)):
                s = str(v).strip().lower()
                if s in ("1", "true", "yes", "y", "on"):
                    return True
                if s in ("0", "false", "no", "n", "off"):
                    return False
        except Exception:
            pass
    return default


def _user_roles(user):
    """
    Returns: (is_manager, is_auditor, can_stock_in)
    """
    if not user or not getattr(user, "is_authenticated", False):
        return (False, False, False)

    prof = getattr(user, "profile", None)

    # Manager heuristics
    is_manager = any(
        [
            user.is_superuser,
            user.is_staff,
            user.groups.filter(name__in=["Manager", "Managers"]).exists(),
            _truthy(prof, "is_manager", "manager"),
            getattr(prof, "role", "").lower() == "manager",
        ]
    )

    # Auditor heuristics (only matters when *not* manager)
    is_auditor = (
        any(
            [
                user.groups.filter(name__in=["Auditor", "Auditors"]).exists(),
                _truthy(prof, "is_auditor", "auditor"),
                getattr(prof, "role", "").lower() == "auditor",
            ]
        )
        and not is_manager
    )

    # Explicit Django permissions also grant stock-in
    can_stock_in = any(
        [
            is_manager,
            user.has_perm("inventory.add_inventoryitem"),
            user.has_perm("inventory.change_inventoryitem"),
        ]
    )

    return (is_manager, is_auditor, can_stock_in)


def _is_admin(user):
    """Return True if the user is considered an admin in this system."""
    if not user or not user.is_authenticated:
        return False
    return bool(getattr(user, "is_superuser", False) or getattr(user, "is_staff", False))


def _can_edit_inventory(user):
    """
    Who can edit inventory?
    - superuser / staff
    - anyone with inventory edit perms (change/add/delete on InventoryItem or Stock)
    - optional: members of common manager groups
    """
    if not user or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True

    candidate_perms = [
        "inventory.change_inventoryitem",
        "inventory.add_inventoryitem",
        "inventory.delete_inventoryitem",
        "inventory.change_stock",
        "inventory.add_stock",
        "inventory.delete_stock",
    ]
    for codename in candidate_perms:
        try:
            if user.has_perm(codename):
                return True
        except Exception:
            pass

    try:
        if user.groups.filter(name__in=["Managers", "Inventory Managers", "Admin", "Auditors"]).exists():
            return True
    except Exception:
        pass

    return False


def _is_agent_user(user):
    """
    Check if a user can hold stock (is an agent or manager).

    CRITICAL: Managers are operational supervisors and CAN hold stock.
    They do NOT need AgentProfile.

    Returns True if:
    - User has AgentProfile (field agent)
    - User is a Manager (operational supervisor)
    - User is HQ Admin/Staff (for testing/emergency)

    Returns False for regular users without agent or manager status.
    """
    if not user or not user.is_authenticated:
        return False

    # HQ Admins can do anything (for testing/emergency)
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True

    # Check if user is a manager (managers can hold stock without AgentProfile)
    try:
        from tenants.utils import get_active_business
        from tenants.utils_roles import is_manager

        # Try to get business context
        business = None
        try:
            from django.contrib.auth.models import AnonymousUser

            if hasattr(user, "_request"):
                business = get_active_business(user._request)
        except Exception:
            pass

        if business and is_manager(user, business):
            return True
    except Exception:
        pass

    # Check if user has AgentProfile (field agent)
    if hasattr(user, "agent_profile"):
        return True

    return False


# ---------------------------------------------------------------------------
# STOCK LIST (HTML + CSV + JSON)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# SIMPLE HTML PAGE (separate from API list)
# ---------------------------------------------------------------------------


@never_cache
@login_required
@require_http_methods(["GET"])
def export_csv(request):
    # Same filters/permissions as stock_list, but always returns CSV
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    q = (request.GET.get("q") or "").strip()
    show_archived = request.GET.get("archived") == "1"
    status = (request.GET.get("status") or "").lower()  # "sold" | "all" | "in" | "in_stock" | ""

    has_sales_subq = Sale.objects.filter(item=OuterRef("pk"))
    if biz_id:
        has_sales_subq = has_sales_subq.filter(**_biz_filter_kwargs(Sale, biz_id))

    base_mgr = _inv_base(show_archived)
    qs = _scoped(
        base_mgr.all()
        .select_related("product", "current_location", "assigned_agent")
        .annotate(has_sales=Exists(has_sales_subq)),
        request,
    )

    # Permission scope
    if not _can_view_all(request.user):
        qs = qs.filter(assigned_agent=request.user)

    # Search (mirror stock_list)
    if q:
        qs = qs.filter(
            Q(imei__icontains=q)
            | Q(product__name__icontains=q)
            | Q(product__brand__icontains=q)
            | Q(product__model__icontains=q)
            | Q(product__code__icontains=q)  # keep same field used in stock_list
        )

    # Status filter (mirror stock_list)
    is_sold = Q(status="SOLD")
    if status == "sold":
        qs = qs.filter(is_sold)
    elif status in ("all",):
        pass
    else:  # default: in-stock
        qs = qs.exclude(is_sold)

    qs = qs.order_by("-received_at", "product__model")

    # Always return CSV
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="stock.csv"'
    writer = csv.writer(response)
    writer.writerow(["IMEI", "Product", "Status", "Order Price", "Selling Price", "Location", "Agent"])

    for it in qs:
        imei = it.imei or ""
        product = str(it.product) if it.product else ""
        status_text = "SOLD" if getattr(it, "status", "") == "SOLD" else "In stock"
        order_price = f"{(it.order_price or 0):,.0f}"
        selling_price = "-" if it.selling_price is None else f"{float(it.selling_price):,.0f}"
        location = it.current_location.name if getattr(it, "current_location_id", None) else "-"
        agent = it.assigned_agent.get_username() if getattr(it, "assigned_agent_id", None) else "-"
        writer.writerow([imei, product, status_text, order_price, selling_price, location, agent])

    return response


# -----------------------
# Time logging & Wallet
# -----------------------
@never_cache
@login_required
@require_http_methods(["GET"])
def time_checkin_page(request):
    # Prefer a home location only if it belongs to the active business
    pref_loc = _user_home_location(request.user)
    if pref_loc and not _obj_belongs_to_active_business(pref_loc, request):
        pref_loc = None
    return render(
        request,
        "inventory/time_checkin.html",
        {"pref_loc_id": pref_loc.id if pref_loc else "", "pref_loc_name": pref_loc.name if pref_loc else ""},
    )


def _gravatar(email: str, size: int = 160) -> str:
    if not email:
        email = "user@example.com"
    h = md5(email.strip().lower().encode("utf-8")).hexdigest()  # nosec B324 - MD5 required by Gravatar API
    return f"https://www.gravatar.com/avatar/{h}?s={size}&d=identicon"


def _two_factor_status(user) -> dict:
    """
    Try to detect common 2FA setups gracefully.
    - django-two-factor-auth (user.phonenumber or default device)
    - django-otp devices
    Fallback: disabled.
    """
    enabled = False
    provider = None
    try:
        # django-otp
        from django_otp import devices_for_user

        devs = list(devices_for_user(user))
        if devs:
            enabled = True
            provider = devs[0].device_id if hasattr(devs[0], "device_id") else devs[0].__class__.__name__
    except Exception:
        pass

    try:
        # two_factor default device API
        if hasattr(user, "staticdevice_set") or hasattr(user, "defaultdevice"):
            # If any static tokens or default device exists, assume enabled
            if getattr(user, "defaultdevice", None) or (
                hasattr(user, "staticdevice_set") and user.staticdevice_set.exists()
            ):
                enabled = True
                provider = provider or "TOTP"
    except Exception:
        pass

    return {
        "enabled": enabled,
        "provider": provider or ("TOTP" if enabled else None),
        # Where to send user to manage 2FA if you have the app mounted; otherwise leave "#"
        "manage_url": getattr(settings, "TWO_FACTOR_MANAGE_URL", "/account/two-factor/"),
    }


# NOTE: This function is OVERRIDDEN by a later definition at line ~5759.
# Kept here for reference but not used. See the active version below.
# @login_required
# def settings_home(request):
#     user = request.user
#     profile = getattr(user, "profile", None)
#     avatar_url = getattr(profile, "avatar_url", None) or _gravatar(user.email, 160)
#     twofa = _two_factor_status(user)
#     context = {
#         "title": "Settings",
#         "avatar_url": avatar_url,
#         "user_full_name": (user.get_full_name() or user.username),
#         "user_username": user.username,
#         "user_email": user.email,
#         "last_login": user.last_login,
#         "twofa": twofa,
#     }
#     return render(request, "inventory/settings.html", context)


@login_required
def settings_redirect(request):
    return redirect("accounts:settings_unified")


@never_cache
@login_required
@require_POST
def api_time_checkin(request):
    """
    Create a TimeLog from device/location data.
    Expects JSON (preferred) or form body with:
      - checkin_type: ARRIVAL | DEPARTURE (optional, defaults to ARRIVAL)
      - latitude / longitude (or lat / lon)
      - accuracy_m (or accuracy)
      - location_id (optional)
      - note (optional)
    """
    # Ensure there is an active business; the helper returns either an HttpResponse or (biz, biz_id)
    gate = _require_active_business(request)
    if hasattr(gate, "status_code"):  # redirect / error response
        return gate
    biz, biz_id = gate

    # ---- Parse payload (JSON or form) ----
    try:
        if (request.content_type or "").lower().find("application/json") != -1:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        else:
            # QueryDict -> plain dict-like access is OK
            payload = request.POST
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    # ---- Inputs ----
    checkin_type = (payload.get("checkin_type") or payload.get("type") or "ARRIVAL").upper()
    if checkin_type not in (TimeLog.ARRIVAL, TimeLog.DEPARTURE):
        checkin_type = TimeLog.ARRIVAL

    lat_raw = payload.get("latitude", payload.get("lat"))
    lon_raw = payload.get("longitude", payload.get("lon"))
    acc_raw = payload.get("accuracy_m", payload.get("accuracy"))

    try:
        lat = float(lat_raw) if lat_raw not in (None, "") else None
        lon = float(lon_raw) if lon_raw not in (None, "") else None
        acc = int(acc_raw) if acc_raw not in (None, "") else None
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid lat/lon/accuracy."}, status=400)

    # Optional sanity on ranges (only if provided)
    if lat is not None and not (-90.0 <= lat <= 90.0):
        return JsonResponse({"ok": False, "error": "Latitude out of range."}, status=400)
    if lon is not None and not (-180.0 <= lon <= 180.0):
        return JsonResponse({"ok": False, "error": "Longitude out of range."}, status=400)

    # ---- Resolve location ----
    loc = None
    loc_id = payload.get("location_id")
    if loc_id:
        try:
            loc = _scoped(Location.objects.all(), request).get(pk=int(loc_id))
        except Exception:
            return JsonResponse({"ok": False, "error": "Invalid location_id."}, status=400)
    if not loc:
        loc = _user_home_location(request.user)
        # Ignore locations not in the active business
        if loc and not _obj_belongs_to_active_business(loc, request):
            loc = None

    # ---- Distance / geofence ----
    dist = None
    within = False
    if loc and (loc.latitude is not None) and (loc.longitude is not None) and (lat is not None) and (lon is not None):
        try:
            dist = _haversine_m(lat, lon, float(loc.latitude), float(loc.longitude))
        except Exception:
            dist = None
        if dist is not None:
            # geofence radius + reported GPS accuracy (be generous)
            radius = (getattr(loc, "geofence_radius_m", None) or 150) + (acc or 0)
            within = dist <= radius

    # ---- Create log ----
    tl = TimeLog.objects.create(
        user=request.user,
        location=loc,
        checkin_type=checkin_type,
        latitude=lat,
        longitude=lon,
        accuracy_m=acc,
        distance_m=dist,
        within_geofence=within,
        note=(payload.get("note") or "").strip()[:200],
        **_attach_business_kwargs(TimeLog, biz_id),
    )

    return JsonResponse(
        {
            "ok": True,
            "id": tl.id,
            "logged_at": tl.logged_at.isoformat(),
            "location": (loc.name if loc else None),
            "distance_m": dist,
            "within_geofence": within,
            "checkin_type": checkin_type,
        },
        status=201,
    )


# --- ADD (or keep) these imports at the top of inventory/views.py ---


from typing import Any, Iterable, Optional

from django.contrib.auth.decorators import login_required
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods


# Defensive, tenant-scoped helpers (use your project's if present)
def _try_import(modpath: str, attr: str | None = None):
    import importlib

    try:
        mod = importlib.import_module(modpath)
        return getattr(mod, attr) if attr else mod
    except Exception:
        return None


scoped = (
    _try_import("circuitcity.tenants.utils", "scoped")
    or _try_import("tenants.utils", "scoped")
    or (lambda qs, _request: qs)
)

get_active_business = (
    _try_import("circuitcity.tenants.utils", "get_active_business")
    or _try_import("tenants.utils", "get_active_business")
    or (lambda _r: None)
)

# Models (import defensively)
TimeLog = _try_import("inventory.models", "TimeLog") or _try_import("circuitcity.inventory.models", "TimeLog")
Location = _try_import("inventory.models", "Location") or _try_import("circuitcity.inventory.models", "Location")

# inventory/views.py

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.cache import never_cache

try:
    from .models import TimeLog  # type: ignore
except Exception:
    TimeLog = None  # type: ignore

# tenant scoping (safe no-op fallback)
try:
    from tenants.utils import scoped as _scoped  # type: ignore
except Exception:
    _scoped = lambda qs, _req: qs


def _can_view_all(user) -> bool:
    try:
        return bool(
            getattr(user, "is_superuser", False)
            or getattr(user, "is_staff", False)
            or getattr(getattr(user, "profile", None), "is_manager", False)
        )
    except Exception:
        return False


@never_cache
@login_required
def time_logs(request):
    """
    Show recent time logs.
    - Managers/staff/superusers: see all logs (scoped to business when possible).
    - Agents: only their own logs.
    - If scoping hides rows (e.g., logs lack business_id), fall back to unscoped.
    """
    if TimeLog is None:
        return render(
            request,
            "inventory/time_logs.html",
            {"logs": [], "page_obj": None, "url_for": (lambda *_a, **_k: "#")},
        )

    # Count all rows to detect over-strict scoping later
    try:
        total_rows = TimeLog.objects.count()
    except Exception:
        total_rows = 0

    base = _scoped(TimeLog.objects.select_related("user", "location"), request)

    # Role-based view
    if _can_view_all(request.user):
        qs = base.order_by("-logged_at")
    else:
        qs = base.filter(user=request.user).order_by("-logged_at")

    # If scoped QS is empty but there ARE rows, try a graceful fallback
    try:
        needs_fallback = (not qs.exists()) and (total_rows > 0)
    except Exception:
        needs_fallback = False

    if needs_fallback:
        unscoped = TimeLog.objects.select_related("user", "location")
        qs = (
            unscoped.order_by("-logged_at")
            if _can_view_all(request.user)
            else unscoped.filter(user=request.user).order_by("-logged_at")
        )

    paginator = Paginator(qs, 50)
    page_obj = paginator.get_page(request.GET.get("page"))

    def url_for(page_number: int):
        params = request.GET.copy()
        params["page"] = str(page_number)
        return f"{request.path}?{params.urlencode()}"

    return render(
        request,
        "inventory/time_logs.html",
        {"logs": page_obj.object_list, "page_obj": page_obj, "url_for": url_for},
    )


# ------------- small helpers -------------
def _can_view_all(user) -> bool:
    """
    Managers / staff / superusers can see all logs; agents only see their own.
    """
    try:
        if not user.is_authenticated:
            return False
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return True
        # common "manager" flag on profile (safe)
        prof = getattr(user, "profile", None)
        if prof and getattr(prof, "is_manager", False):
            return True
    except Exception:
        pass
    return False


def _paginate_qs(request, qs, per_page: int = 50):
    page_no = request.GET.get("page") or 1
    try:
        per_page = max(1, min(200, int(request.GET.get("per_page", per_page))))
    except Exception:
        pass
    paginator = Paginator(qs, per_page)
    try:
        page = paginator.page(page_no)
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = paginator.page(paginator.num_pages)
    return page


# ------------- PAGE VIEW: Time Logs -------------
@never_cache
@login_required
@require_http_methods(["GET"])
def time_logs(request):
    """
    Render the time logs table. Scopes to active business automatically (if your
    'scoped' helper applies it). Managers see all; agents see their own only.
    """
    # If the project doesn't have a TimeLog model yet, render the template with no rows.
    if TimeLog is None:
        return render(request, "inventory/time_logs.html", {"logs": [], "page_obj": None})

    # Base queryset (join common FKs for performance)
    try:
        qs = TimeLog.objects.all()
        try:
            qs = qs.select_related("user", "location")
        except Exception:
            pass
    except Exception:
        # Something odd with the model; fail open with empty list
        return render(request, "inventory/time_logs.html", {"logs": [], "page_obj": None})

    # Apply tenant/business scoping (your scoped() helper will do the right thing)
    qs = scoped(qs, request)

    # Agent vs Manager visibility
    if not _can_view_all(request.user):
        try:
            qs = qs.filter(user=request.user)
        except Exception:
            pass

    # Order newest first
    try:
        qs = qs.order_by("-logged_at")
    except Exception:
        try:
            qs = qs.order_by("-id")
        except Exception:
            pass

    # Paginate
    page_obj = _paginate_qs(request, qs, per_page=50)

    ctx = {
        "active_tab": "time_logs",  # For navigation highlighting
        "logs": list(page_obj.object_list),
        "page_obj": page_obj,
    }
    return render(request, "inventory/time_logs.html", ctx)


# ------------- (optional) PAGE VIEW: Time Check-in -------------
# If you donâ€™t already have a page view for the check-in screen, this renders
# templates/inventory/time_checkin.html and passes a default store/home location.
@never_cache
@login_required
@require_http_methods(["GET"])
def time_checkin_page(request):
    home_loc = None
    locations = []

    # Provide a few locations if your project has them
    if Location is not None:
        try:
            loc_qs = scoped(Location.objects.all().order_by("name"), request)
            locations = list(loc_qs[:50])
            # heuristic: pick the first as "home_loc"
            home_loc = locations[0] if locations else None
        except Exception:
            pass

    return render(
        request,
        "inventory/time_checkin.html",
        {
            "home_loc": home_loc,
            "locations": locations,
        },
    )


@never_cache
@login_required
@require_http_methods(["GET"])
def time_logs(request):
    # Scope TimeLog to business if model supports it
    base = _scoped(TimeLog.objects.select_related("user", "location"), request)
    if _can_view_all(request.user):
        qs = base.order_by("-logged_at")
    else:
        qs = base.filter(user=request.user).order_by("-logged_at")

    page_obj, url_for = _paginate_qs(request, qs, default_per_page=50, max_per_page=200)
    return render(
        request, "inventory/time_logs.html", {"logs": page_obj.object_list, "page_obj": page_obj, "url_for": url_for}
    )


@never_cache
@login_required
@require_GET
def api_wallet_summary(request):
    # Scoped wallet summary (WalletTransaction schema)
    target = request.user
    user_id = request.GET.get("user_id")
    if user_id:
        if not _is_manager_or_admin(request.user):
            return JsonResponse({"ok": False, "error": "Permission denied."}, status=403)
        try:
            target = User.objects.get(pk=int(user_id))
        except Exception:
            return JsonResponse({"ok": False, "error": "Unknown user_id."}, status=400)

    if WalletTransaction is not None:
        balance = (
            _scoped(WalletTransaction.objects.filter(ledger="agent", agent=target), request).aggregate(
                s=Coalesce(Sum("amount"), Value(0))
            )["s"]
            or 0
        )
    else:
        balance = 0

    year = request.GET.get("year")
    month = request.GET.get("month")
    data = {"ok": True, "user_id": target.id, "balance": float(balance or 0)}
    if year and month and WalletTransaction is not None:
        try:
            y, m = int(year), int(month)
            data["month_sum"] = (
                _scoped(
                    WalletTransaction.objects.filter(
                        ledger="agent", agent=target, created_at__year=y, created_at__month=m
                    ),
                    request,
                ).aggregate(s=Coalesce(Sum("amount"), Value(0)))["s"]
                or 0
            )
            data["year"] = y
            data["month"] = m
        except Exception:
            data["month_sum"] = None
    return JsonResponse(data)


api_wallet_balance = api_wallet_summary


@never_cache
@login_required
@otp_required
@require_POST
def api_wallet_add_txn(request):
    if WalletTransaction is None:
        return JsonResponse({"ok": False, "error": "Wallet models not installed."}, status=500)

    if not _is_admin(request.user):
        return JsonResponse({"ok": False, "error": "Admin only."}, status=403)

    # Ensure business to attach on create
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    try:
        if request.content_type and "application/json" in request.content_type.lower():
            payload = json.loads(request.body or "{}")
        else:
            payload = request.POST
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    # Target agent
    try:
        target = User.objects.get(pk=int(payload.get("user_id") or payload.get("agent_id")))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid or missing user_id/agent_id."}, status=400)

    # Amount
    try:
        amount = Decimal(str(payload.get("amount")))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid amount."}, status=400)

    # Type (accept 'type' or legacy 'reason'); map to TxnType.* (lowercase)
    raw_type = (payload.get("type") or payload.get("reason") or "adjustment").strip().lower()
    allowed_types = {c[0] for c in (getattr(TxnType, "choices", []) or [])} or {
        "commission",
        "bonus",
        "deduction",
        "advance",
        "penalty",
        "payslip",
        "adjustment",
        "budget",
    }
    if raw_type not in allowed_types:
        return JsonResponse({"ok": False, "error": f"Invalid type. Allowed: {sorted(list(allowed_types))}"}, status=400)

    memo = (payload.get("memo") or payload.get("note") or "").strip()[:200]
    effective_date = (payload.get("effective_date") or "").strip() or None

    txn = WalletTransaction.objects.create(
        ledger="agent",
        agent=target,
        type=raw_type,
        amount=amount,
        note=memo,
        effective_date=effective_date or timezone.localdate(),
        created_by=request.user,
        **_attach_business_kwargs(WalletTransaction, biz_id),
    )

    # Return business-scoped balance
    new_balance = (
        _scoped(WalletTransaction.objects.filter(ledger="agent", agent=target), request).aggregate(
            s=Coalesce(Sum("amount"), Value(0))
        )["s"]
        or 0
    )
    return JsonResponse({"ok": True, "txn_id": txn.id, "balance": float(new_balance or 0)})


api_wallet_txn = api_wallet_add_txn


@never_cache
@login_required
@require_http_methods(["GET"])
def wallet_page(request):
    # Business gate
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    target = request.user
    user_id = request.GET.get("user_id")
    if user_id and _is_manager_or_admin(request.user):
        try:
            target = User.objects.get(pk=int(user_id))
        except Exception:
            target = request.user

    today = timezone.localdate()

    if WalletTransaction is not None:
        life_qs = _scoped(WalletTransaction.objects.filter(ledger="agent", agent=target), request)
        balance = life_qs.aggregate(s=Coalesce(Sum("amount"), Value(0)))["s"] or 0
        month_sum = (
            _scoped(
                WalletTransaction.objects.filter(
                    ledger="agent", agent=target, created_at__year=today.year, created_at__month=today.month
                ),
                request,
            ).aggregate(s=Coalesce(Sum("amount"), Value(0)))["s"]
            or 0
        )
        recent_txns = _scoped(
            WalletTransaction.objects.select_related("agent", "created_by")
            .filter(ledger="agent", agent=target)
            .order_by("-created_at")[:50],
            request,
        )
        type_choices = list(getattr(WalletTransaction._meta.get_field("type"), "choices", []))
    else:
        balance = 0
        month_sum = 0
        recent_txns = []
        type_choices = []

    # Restrict agent list to current business if possible
    agents = []
    if _is_manager_or_admin(request.user):
        if biz_id:
            agents_qs = (  # heuristic: agents who hold items in this business
                InventoryItem.objects.filter(**_biz_filter_kwargs(InventoryItem, biz_id))
                .exclude(assigned_agent__isnull=True)
                .values("assigned_agent_id", "assigned_agent__username")
                .order_by("assigned_agent__username")
                .distinct()
            )
            agents = [{"id": r["assigned_agent_id"], "username": r["assigned_agent__username"]} for r in agents_qs]
        else:
            agents = list(User.objects.order_by("username").values("id", "username"))

    context = {
        "target": target,
        "balance": float(balance or 0),
        "month_sum": float(month_sum or 0),
        "recent_txns": recent_txns,
        "reasons": type_choices,  # template may still call this "reasons"
        "is_admin": _is_admin(request.user),
        "is_manager_or_admin": _is_manager_or_admin(request.user),
        "agents": agents,
        "today_year": today.year,
        "today_month": today.month,
    }
    return render(request, "inventory/wallet.html", context)


# -----------------------
# Stock management
# -----------------------
@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def update_stock(request, pk):
    # Only load items from the active business
    item = get_object_or_404(_scoped(InventoryItem.objects, request), pk=pk)

    if not _can_edit_inventory(request.user):
        msg = (
            f"EDIT attempt BLOCKED: user '{request.user.username}' tried to edit "
            f"item {item.imei or item.pk} at {timezone.now():%Y-%m-%d %H:%M}."
        )
        _audit(item, request.user, "EDIT_DENIED", "Insufficient permissions")
        mail_admins(subject="Edit attempt blocked", message=msg, fail_silently=True)
        messages.error(request, "Only managers/admins can edit inventory items.")
        return redirect("inventory:stock_list")

    if request.method == "POST":
        form = InventoryItemForm(request.POST, instance=item, user=request.user)
        if form.is_valid():
            # Enforce: only agents or managers can hold stock
            # Managers are operational supervisors and do NOT need AgentProfile
            new_holder = form.cleaned_data.get("assigned_agent")
            if new_holder and not _is_agent_user(new_holder):
                messages.error(request, "Only agents or managers can hold stock.")
                return render(request, "inventory/edit_stock.html", {"form": form, "item": item})

            changed_fields = list(form.changed_data)
            price_fields = {"order_price", "selling_price"}
            if (price_fields & set(changed_fields)) and not _is_admin(request.user):
                messages.error(request, "Only admins can edit order/selling prices.")
                return render(request, "inventory/edit_stock.html", {"form": form, "item": item})

            old_vals = {name: getattr(item, name) for name in changed_fields}
            saved_item = form.save()

            if _is_admin(request.user):
                bulk_updates = {}
                if "order_price" in changed_fields:
                    bulk_updates["order_price"] = form.cleaned_data.get("order_price")
                if "selling_price" in changed_fields:
                    bulk_updates["selling_price"] = form.cleaned_data.get("selling_price")

                if bulk_updates:
                    base_mgr = (
                        InventoryItem.active
                        if hasattr(InventoryItem, "active")
                        else InventoryItem.objects.filter(is_active=True)
                    )
                    # Apply bulk updates only within the same business
                    qs = _scoped(base_mgr, request).filter(product=saved_item.product).exclude(pk=saved_item.pk)
                    updated = qs.update(**bulk_updates)
                    if updated:
                        _audit(
                            saved_item,
                            request.user,
                            "BULK_PRICE_UPDATE",
                            f"Updated {updated} items for product '{saved_item.product}'. Fields: {bulk_updates}",
                        )
                        messages.info(
                            request,
                            f"Applied {', '.join(bulk_updates.keys())} to {updated} other '{saved_item.product}' item(s).",
                        )

            details = "Changed fields:\n" + (
                "\n".join([f"{k}: {old_vals.get(k)} \u2192 {getattr(saved_item, k)}" for k in changed_fields])
                if changed_fields
                else "No field changes"
            )
            _audit(saved_item, request.user, "EDIT", details)

            messages.success(request, "Item updated.")
            return redirect("inventory:stock_list")
    else:
        form = InventoryItemForm(instance=item, user=request.user)

    return render(request, "inventory/edit_stock.html", {"form": form, "item": item})


@require_POST
@never_cache
@login_required
def delete_stock(request, pk):
    # Only delete within the active business
    item = get_object_or_404(_scoped(InventoryItem.objects, request), pk=pk)

    if not _is_admin(request.user):
        msg = (
            f"Deletion attempt BLOCKED: user '{request.user.username}' tried to delete "
            f"item {item.imei or item.pk} at {timezone.now():%Y-%m-%d %H:%M}."
        )
        _audit(item, request.user, "DELETE_DENIED", msg)
        mail_admins(subject="Deletion attempt blocked", message=msg, fail_silently=True)
        messages.error(request, "Only admins can delete items. Admin has been notified.")
        return redirect("inventory:stock_list")

    item_repr = f"{item.imei or item.pk} ({item.product})"
    try:
        _audit(
            item,
            request.user,
            "DELETE",
            f"Attempt by {request.user.username} at {timezone.now():%Y-%m-%d %H:%M}. Item: {item_repr}",
        )
        item.delete()
        messages.success(request, "Item deleted.")
    except ProtectedError:
        # Archive fallback
        if hasattr(item, "is_active"):
            item.is_active = False
            item.save(update_fields=["is_active"])
            _audit(item, request.user, "ARCHIVE_FALLBACK", "ProtectedError: related sales exist; archived instead.")
            messages.info(request, "This item has sales, so it was archived instead of deleted.")
        else:
            messages.error(request, "This item has related sales and cannot be deleted.")
    return redirect("inventory:stock_list")


# -----------------------
# (continueâ€¦)
# -----------------------

import importlib

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


def _try_call(module_path: str, attr: str, request):
    """Import module.attr and call it if callable; return response or None."""
    try:
        mod = importlib.import_module(module_path)
        fn = getattr(mod, attr, None)
        if callable(fn):
            return fn(request)
    except Exception:
        pass
    return None


@never_cache
@login_required
@require_GET
def restock_heatmap_api(request):
    """
    Delegates to any available implementation; otherwise returns a safe stub.
    Tries (in order):
      - inventory.api.restock_heatmap_api
      - inventory.api.api_stock_health
      - inventory.views_api.restock_heatmap_api
      - inventory.views_dashboard.restock_heatmap_api
    Always responds 200 on fallback so UI never 501s.
    """
    for module, attr in [
        ("inventory.api", "restock_heatmap_api"),
        ("inventory.api", "api_stock_health"),
        ("inventory.views_api", "restock_heatmap_api"),
        ("inventory.views_dashboard", "restock_heatmap_api"),
    ]:
        resp = _try_call(module, attr, request)
        if resp is not None:
            return resp

    # Safe fallback payload (UI-ready)
    return JsonResponse({"points": [], "generated_at": "ok"}, status=200)


# --- PART 2/3 end ---
# --- PART 3/3 BEGINS ---


# stdlib

from datetime import date, datetime
from datetime import time as dtime
from datetime import timedelta
from decimal import Decimal
from hashlib import md5

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.mail import mail_admins
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, Count, DecimalField, Exists, ExpressionWrapper, F, OuterRef, Q, Sum, Value, When
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Cast, Coalesce, TruncMonth
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

# optional OTP decorator (be forgiving if package is absent)
try:
    from two_factor.decorators import otp_required  # django-two-factor-auth
except Exception:
    try:
        from django_otp.decorators import otp_required  # django-otp
    except Exception:

        def otp_required(view):
            return view


User = get_user_model()

# --- Defensive model + form imports (ok if missing) -------------------------
try:
    from .models import InventoryItem as InventoryItem
except Exception:
    InventoryItem = None  # type: ignore

try:
    from .models import Location as Location
except Exception:
    Location = None  # type: ignore

try:
    from .models import Product as Product
except Exception:
    Product = None  # type: ignore

try:
    from sales.models import Sale as Sale
except Exception:
    Sale = None  # type: ignore

try:
    from .models import TimeLog as TimeLog
except Exception:
    TimeLog = None  # type: ignore

try:
    from .models import WalletTransaction as WalletTransaction
except Exception:
    WalletTransaction = None  # type: ignore

try:
    from .models import TxnType as TxnType
except Exception:
    TxnType = None  # type: ignore

try:
    from .forms import InventoryItemForm
except Exception:
    InventoryItemForm = None  # type: ignore

# --- Helpers expected from other parts (we just call them) -------------------
# _require_active_business, _attach_business_kwargs, _biz_filter_kwargs,
# _model_has_field, _obj_belongs_to_active_business, _limit_form_querysets,
# _audit, _user_home_location, _can_view_all, _is_manager_or_admin,
# _is_admin, _scoped, _haversine_m, get_dashboard_cache_version,
# get_preset_window, _time_q_for


# -----------------------
# CSV Export
# -----------------------
@never_cache
@login_required
@require_http_methods(["GET"])
def export_csv(request):
    """
    Same filters/permissions as stock_list, but always returns CSV.
    Mirrors the robust logic used in PART 2 stock_list.
    """
    # Business gate (tuple-safe)
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    if InventoryItem is None:
        # Nothing to export
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="stock.csv"'
        writer = csv.writer(response)
        writer.writerow(["IMEI", "Product", "Status", "Order Price", "Selling Price", "Location", "Agent"])
        return response

    # --- tiny locals that mirror stock_list ---
    def _has_field(model, name: str) -> bool:
        try:
            return any(getattr(f, "name", None) == name for f in model._meta.get_fields())
        except Exception:
            return False

    def _owner_q(model, user):
        names = [
            "assigned_agent",
            "assigned_to",
            "assignee",
            "owner",
            "user",
            "agent",
            "created_by",
            "received_by",
        ]
        q = Q(pk__in=[])  # false starter
        uid = getattr(user, "id", None)
        uname = getattr(user, "username", None)
        for nm in names:
            if _has_field(model, nm):
                q |= Q(**{nm: user})
                if uid is not None:
                    q |= Q(**{f"{nm}_id": uid})
                if uname:
                    q |= Q(**{f"{nm}__username": uname})
        return q

    # --- inputs (mirror stock_list) ---
    qtext = (request.GET.get("q") or "").strip()
    show_archived = request.GET.get("archived") == "1"
    raw_status = (request.GET.get("status") or "").lower()
    status = raw_status if raw_status in {"sold", "all", "in", "in_stock"} else "in"

    # --- base queryset (like stock_list) ---
    mdl = InventoryItem
    qs = mdl._base_manager.all()  # avoid hidden default manager filters

    # Business filter (if model has it)
    fields = {f.name for f in mdl._meta.get_fields()}
    if biz_id and (("business" in fields) or ("business_id" in fields)):
        request.session["active_business_id"] = biz_id
        qs = qs.filter(business_id=biz_id)

    # Location scoping via session/querystring handled by _scoped already,
    # but we keep parity with stock_list by calling _scoped on the select_related queryset.
    qs = qs.select_related("product", "current_location", "location", "assigned_agent")
    if _has_field(mdl, "is_archived") and not show_archived:
        qs = qs.filter(is_archived=False)
    qs = _scoped(qs, request)

    # --- annotate has_sales like stock_list (best-effort) ---
    annotated_has_sales = False
    if Sale:
        sale_fk_options = ("item", "inventory_item", "stock")
        fk_name = next((fk for fk in sale_fk_options if hasattr(Sale, "_meta") and _has_field(Sale, fk)), None)
        if fk_name:
            subq = Sale.objects.filter(**{fk_name: OuterRef("pk")})
            if biz_id:
                subq = subq.filter(**_biz_filter_kwargs(Sale, biz_id))
            qs = qs.annotate(has_sales=Exists(subq))
            annotated_has_sales = True

    # --- permission scope (mirror stock_list's 'self' scope) ---
    if not _can_view_all(request.user):
        owner_q = _owner_q(mdl, request.user)
        qs = qs.filter(owner_q) if owner_q.children else qs.none()

    # --- sold detection (same set as PART 2) ---
    sold_like = {
        "SOLD",
        "Sold",
        "sold",
        "DISPATCHED",
        "Dispatched",
        "dispatched",
        "CHECKED_OUT",
        "CHECKED-OUT",
        "Checked_out",
        "checked_out",
        "checked-out",
        "OUT",
        "Out",
        "out",
        "DELIVERED",
        "Delivered",
        "delivered",
        "ISSUED",
        "Issued",
        "issued",
        "PAID",
        "Paid",
        "paid",
    }
    is_sold_q = Q(pk__in=[])
    if _has_field(mdl, "status"):
        is_sold_q |= Q(status__in=sold_like)
    if annotated_has_sales:
        is_sold_q |= Q(has_sales=True)

    # --- search (mirror stock_list) ---
    if qtext:
        search_q = Q()
        for fld in ("imei", "sku"):
            if _has_field(mdl, fld):
                search_q |= Q(**{f"{fld}__icontains": qtext})
        if _has_field(mdl, "product"):
            for pf in ("brand", "model", "name", "code"):
                search_q |= Q(**{f"product__{pf}__icontains": qtext})
        qs = qs.filter(search_q)

    # --- status filter (mirror stock_list) ---
    if status == "sold":
        qs = qs.filter(is_sold_q)
    elif status == "all":
        pass
    else:
        qs = qs.exclude(is_sold_q)

    # --- ordering (mirror stock_list) ---
    order_fields = []
    if _has_field(mdl, "received_at"):
        order_fields.append("-received_at")
    if _has_field(mdl, "product"):
        order_fields.append("product__model")
    if not order_fields:
        order_fields = ["-id"]
    qs = qs.order_by(*order_fields)

    # --- Always return CSV ---
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="stock.csv"'
    writer = csv.writer(response)
    writer.writerow(["IMEI", "Product", "Status", "Order Price", "Selling Price", "Location", "Agent"])

    for it in qs.iterator(chunk_size=1000):
        # compute sold flag like stock_list row builder
        sold_flag = ((_has_field(mdl, "status") and getattr(it, "status", None) in sold_like)) or (
            annotated_has_sales and getattr(it, "has_sales", False)
        )
        imei = getattr(it, "imei", "") or ""
        product = str(getattr(it, "product")) if getattr(it, "product_id", None) else ""
        status_text = "SOLD" if sold_flag else "In stock"
        order_price_val = getattr(it, "order_price", None)
        selling_price_val = getattr(it, "selling_price", None)
        order_price = "-" if order_price_val is None else f"{(order_price_val or Decimal('0')):,.0f}"
        selling_price = "-" if selling_price_val is None else f"{Decimal(selling_price_val):,.0f}"
        location = (
            getattr(getattr(it, "current_location", None), "name", "-")
            if getattr(it, "current_location_id", None)
            else getattr(getattr(it, "location", None), "name", "-")
            if getattr(it, "location_id", None)
            else "-"
        )
        agent = (
            getattr(getattr(it, "assigned_agent", None), "username", "-")
            if getattr(it, "assigned_agent_id", None)
            else "-"
        )
        writer.writerow([imei, product, status_text, order_price, selling_price, location, agent])

    return response


# -----------------------
# Time logging & Wallet
# -----------------------
@never_cache
@login_required
@require_http_methods(["GET"])
def time_checkin_page(request):
    # Prefer a home location only if it belongs to the active business
    pref_loc = _user_home_location(request.user)
    if pref_loc and not _obj_belongs_to_active_business(pref_loc, request):
        pref_loc = None
    return render(
        request,
        "inventory/time_checkin.html",
        {"pref_loc_id": pref_loc.id if pref_loc else "", "pref_loc_name": pref_loc.name if pref_loc else ""},
    )


def _gravatar(email: str, size: int = 160) -> str:
    if not email:
        email = "user@example.com"
    h = md5(email.strip().lower().encode("utf-8")).hexdigest()  # nosec B324 - MD5 required by Gravatar API
    return f"https://www.gravatar.com/avatar/{h}?s={size}&d=identicon"


def _two_factor_status(user) -> dict:
    """
    Try to detect common 2FA setups gracefully.
    - django-two-factor-auth (user.phonenumber or default device)
    - django-otp devices
    Fallback: disabled.
    """
    enabled = False
    provider = None
    try:
        # django-otp
        from django_otp import devices_for_user

        devs = list(devices_for_user(user))
        if devs:
            enabled = True
            provider = devs[0].device_id if hasattr(devs[0], "device_id") else devs[0].__class__.__name__
    except Exception:
        pass

    try:
        # two_factor default device API
        if hasattr(user, "staticdevice_set") or hasattr(user, "defaultdevice"):
            if getattr(user, "defaultdevice", None) or (
                hasattr(user, "staticdevice_set") and user.staticdevice_set.exists()
            ):
                enabled = True
                provider = provider or "TOTP"
    except Exception:
        pass

    return {
        "enabled": enabled,
        "provider": provider or ("TOTP" if enabled else None),
        "manage_url": getattr(settings, "TWO_FACTOR_MANAGE_URL", "/account/two-factor/"),
    }


@login_required
def settings_home(request):
    user = request.user
    profile = getattr(user, "profile", None)  # ok if you don't have a Profile model
    avatar_url = getattr(profile, "avatar_url", None) or _gravatar(user.email, 160)

    # SMS 2FA context (replaces old TOTP-based twofa dict)
    from circuitcity.accounts.models import UserTwoFactor, mask_phone

    twofa_available = bool(getattr(settings, "TWILIO_VERIFY_ENABLED", False))
    tf, _ = UserTwoFactor.objects.get_or_create(user=user)
    twofa_sms_enabled = bool(tf.sms_enabled)
    twofa_phone_masked = mask_phone(tf.phone_e164) if tf.phone_e164 else ""

    # Notification preferences with defaults (SSOT)
    from notifications.models import NotificationPreference
    from circuitcity.accounts.services.settings_defaults import ensure_notification_defaults
    
    ensure_notification_defaults(user)
    
    try:
        notif_pref = NotificationPreference.objects.get(user=user)
    except NotificationPreference.DoesNotExist:
        # Safety fallback with defaults ON
        notif_pref = NotificationPreference(
            instant_sale_email=True,
            daily_summary_email=True,
            weekly_digest_enabled=True,
            high_sales_alerts=True,
            important_alerts_email=True,
        )
    
    # Handle save notification settings POST
    if request.method == "POST" and request.POST.get("save_notifications") == "1":
        notif_pref.instant_sale_email = request.POST.get("instant_sale_email") == "on"
        notif_pref.daily_summary_email = request.POST.get("daily_summary_email") == "on"
        notif_pref.weekly_digest_enabled = request.POST.get("weekly_digest_enabled") == "on"
        notif_pref.high_sales_alerts = request.POST.get("high_sales_alerts") == "on"
        notif_pref.important_alerts_email = request.POST.get("important_alerts_email") == "on"
        notif_pref.save()
        messages.success(request, "Notification settings saved.")
        return redirect("inventory:settings")

    context = {
        "title": "Settings",
        "avatar_img_url": avatar_url,  # Template uses avatar_img_url
        "upload_avatar_url": reverse("accounts:upload_my_avatar") if user.is_authenticated else None,
        "change_password_url": reverse("accounts:settings_security") if user.is_authenticated else None,
        "user_full_name": (user.get_full_name() or user.username),
        "user_username": user.username,
        "user_email": user.email,
        "last_login": user.last_login,
        # SMS 2FA context for the new partial
        "twofa_available": twofa_available,
        "twofa_sms_enabled": twofa_sms_enabled,
        "twofa_phone_masked": twofa_phone_masked,
        # Notification preferences with defaults
        "notif_pref": notif_pref,
    }
    return render(request, "inventory/settings.html", context)


@login_required
def settings_redirect(request):
    return redirect("accounts:settings_unified")


@never_cache
@login_required
@require_POST
def api_time_checkin(request):
    if TimeLog is None:
        return JsonResponse({"ok": False, "error": "Time logging is not available."}, status=500)

    # Ensure an active business and attach it to TimeLog when possible
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    try:
        if request.content_type and "application/json" in request.content_type.lower():
            payload = json.loads(request.body or "{}")
        else:
            payload = request.POST
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    checkin_type = (payload.get("checkin_type") or payload.get("type") or "ARRIVAL").upper()
    if hasattr(TimeLog, "ARRIVAL") and hasattr(TimeLog, "DEPARTURE"):
        if checkin_type not in (TimeLog.ARRIVAL, TimeLog.DEPARTURE):
            checkin_type = TimeLog.ARRIVAL

    lat_raw = payload.get("latitude", payload.get("lat"))
    lon_raw = payload.get("longitude", payload.get("lon"))
    acc_raw = payload.get("accuracy_m", payload.get("accuracy"))

    try:
        lat = float(lat_raw) if lat_raw not in (None, "") else None
        lon = float(lon_raw) if lon_raw not in (None, "") else None
        acc = int(acc_raw) if acc_raw not in (None, "") else None
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid lat/lon/accuracy."}, status=400)

    loc = None
    loc_id = payload.get("location_id")
    if loc_id and Location is not None:
        try:
            loc = _scoped(Location.objects.all(), request).get(pk=int(loc_id))
        except Exception:
            return JsonResponse({"ok": False, "error": "Invalid location_id."}, status=400)
    if not loc and Location is not None:
        loc = _user_home_location(request.user)
        if loc and not _obj_belongs_to_active_business(loc, request):
            loc = None  # ignore foreign-business locations

    dist = None
    within = False
    if (
        loc
        and hasattr(loc, "latitude")
        and hasattr(loc, "longitude")
        and loc.latitude is not None
        and loc.longitude is not None
        and lat is not None
        and lon is not None
    ):
        dist = _haversine_m(lat, lon, float(loc.latitude), float(loc.longitude))
        radius = (getattr(loc, "geofence_radius_m", None) or 150) + (acc or 0)
        within = dist <= radius

    tl_kwargs = dict(
        user=request.user,
        location=loc,
        checkin_type=checkin_type,
        latitude=lat,
        longitude=lon,
        accuracy_m=acc,
        distance_m=dist,
        within_geofence=within,
        note=(payload.get("note") or "").strip()[:200],
    )
    tl_kwargs.update(_attach_business_kwargs(TimeLog, biz_id))
    tl = TimeLog.objects.create(**tl_kwargs)

    return JsonResponse(
        {
            "ok": True,
            "id": tl.id,
            "logged_at": tl.logged_at.isoformat() if hasattr(tl, "logged_at") else timezone.now().isoformat(),
            "location": (getattr(loc, "name", None) if loc else None),
            "distance_m": dist,
            "within_geofence": within,
            "checkin_type": checkin_type,
        }
    )


# inventory/views.py (add/replace this section)


from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.cache import never_cache

# --- Optional imports (fail-safe) ---
try:
    from .models import Location, TimeLog  # type: ignore
except Exception:
    TimeLog = None  # type: ignore
    Location = None  # type: ignore

try:
    # tenant-aware scoping
    from tenants.utils import scoped as _scoped  # type: ignore
except Exception:
    _scoped = lambda qs, _request: qs  # no-op fallback


def _can_view_all(user) -> bool:
    """Allow managers/staff/superusers to see all logs; agents see their own."""
    try:
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return True
        profile = getattr(user, "profile", None)
        return bool(getattr(profile, "is_manager", False))
    except Exception:
        return False


@never_cache
@login_required
def time_logs(request):
    """
    Render the Time Logs page.
    - Managers/staff/superusers: all logs in scope
    - Agents: only their own logs
    - Paginates 50 per page
    """
    if TimeLog is None:
        # Safe fallback: render empty page if model doesn't exist
        return render(
            request,
            "inventory/time_logs.html",
            {"logs": [], "page_obj": None, "url_for": (lambda *_a, **_k: "#")},
        )

    # Scope logs to active business (if your project uses tenant scoping)
    base_qs = _scoped(TimeLog.objects.select_related("user", "location"), request)

    if _can_view_all(request.user):
        qs = base_qs.order_by("-logged_at")
    else:
        qs = base_qs.filter(user=request.user).order_by("-logged_at")

    # Pagination
    paginator = Paginator(qs, 50)
    page_obj = paginator.get_page(request.GET.get("page"))

    # Minimal url_for callable (used by template for pager links)
    def url_for(page_number: int):
        params = request.GET.copy()
        params["page"] = str(page_number)
        return f"{request.path}?{params.urlencode()}"

    return render(
        request,
        "inventory/time_logs.html",
        {
            "logs": page_obj.object_list,
            "page_obj": page_obj,
            "url_for": url_for,
        },
    )


@never_cache
@login_required
@require_GET
def api_wallet_summary(request):
    # Scoped wallet summary (WalletTransaction schema)
    target = request.user
    user_id = request.GET.get("user_id")
    if user_id:
        if not _is_manager_or_admin(request.user):
            return JsonResponse({"ok": False, "error": "Permission denied."}, status=403)
        try:
            target = User.objects.get(pk=int(user_id))
        except Exception:
            return JsonResponse({"ok": False, "error": "Unknown user_id."}, status=400)

    if WalletTransaction is not None:
        balance = (
            _scoped(WalletTransaction.objects.filter(ledger="agent", agent=target), request).aggregate(
                s=Coalesce(Sum("amount"), Value(0))
            )["s"]
            or 0
        )
    else:
        balance = 0

    year = request.GET.get("year")
    month = request.GET.get("month")
    data = {"ok": True, "user_id": target.id, "balance": float(balance or 0)}
    if year and month and WalletTransaction is not None:
        try:
            y, m = int(year), int(month)
            data["month_sum"] = (
                _scoped(
                    WalletTransaction.objects.filter(
                        ledger="agent", agent=target, created_at__year=y, created_at__month=m
                    ),
                    request,
                ).aggregate(s=Coalesce(Sum("amount"), Value(0)))["s"]
                or 0
            )
            data["year"] = y
            data["month"] = m
        except Exception:
            data["month_sum"] = None
    return JsonResponse(data)


api_wallet_balance = api_wallet_summary


@never_cache
@login_required
@otp_required
@require_POST
def api_wallet_add_txn(request):
    if WalletTransaction is None:
        return JsonResponse({"ok": False, "error": "Wallet models not installed."}, status=500)

    if not _is_admin(request.user):
        return JsonResponse({"ok": False, "error": "Admin only."}, status=403)

    # Ensure business to attach on create
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    try:
        if request.content_type and "application/json" in request.content_type.lower():
            payload = json.loads(request.body or "{}")
        else:
            payload = request.POST
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)

    # Target agent
    try:
        target = User.objects.get(pk=int(payload.get("user_id") or payload.get("agent_id")))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid or missing user_id/agent_id."}, status=400)

    # Amount
    try:
        amount = Decimal(str(payload.get("amount")))
    except Exception:
        return JsonResponse({"ok": False, "error": "Invalid amount."}, status=400)

    # Type (accept 'type' or legacy 'reason'); map to TxnType.* (lowercase)
    raw_type = (payload.get("type") or payload.get("reason") or "adjustment").strip().lower()
    allowed_types = {c[0] for c in (getattr(TxnType, "choices", []) or [])} or {
        "commission",
        "bonus",
        "deduction",
        "advance",
        "penalty",
        "payslip",
        "adjustment",
        "budget",
    }
    if raw_type not in allowed_types:
        return JsonResponse({"ok": False, "error": f"Invalid type. Allowed: {sorted(list(allowed_types))}"}, status=400)

    memo = (payload.get("memo") or payload.get("note") or "").strip()[:200]
    effective_date = (payload.get("effective_date") or "").strip() or None

    txn_kwargs = dict(
        ledger="agent",
        agent=target,
        type=raw_type,
        amount=amount,
        note=memo,
        effective_date=effective_date or timezone.localdate(),
        created_by=request.user,
    )
    txn_kwargs.update(_attach_business_kwargs(WalletTransaction, biz_id))
    txn = WalletTransaction.objects.create(**txn_kwargs)

    # Return business-scoped balance
    new_balance = (
        _scoped(WalletTransaction.objects.filter(ledger="agent", agent=target), request).aggregate(
            s=Coalesce(Sum("amount"), Value(0))
        )["s"]
        or 0
    )
    return JsonResponse({"ok": True, "txn_id": txn.id, "balance": float(new_balance or 0)})


api_wallet_txn = api_wallet_add_txn


@never_cache
@login_required
@require_http_methods(["GET"])
def wallet_page(request):
    # Business gate
    gate = _require_active_business(request)
    if gate:
        return gate
    biz, biz_id = _require_active_business(request)

    target = request.user
    user_id = request.GET.get("user_id")
    if user_id and _is_manager_or_admin(request.user):
        try:
            target = User.objects.get(pk=int(user_id))
        except Exception:
            target = request.user

    today = timezone.localdate()

    if WalletTransaction is not None:
        life_qs = _scoped(WalletTransaction.objects.filter(ledger="agent", agent=target), request)
        balance = life_qs.aggregate(s=Coalesce(Sum("amount"), Value(0)))["s"] or 0
        month_sum = (
            _scoped(
                WalletTransaction.objects.filter(
                    ledger="agent", agent=target, created_at__year=today.year, created_at__month=today.month
                ),
                request,
            ).aggregate(s=Coalesce(Sum("amount"), Value(0)))["s"]
            or 0
        )
        recent_txns = _scoped(
            WalletTransaction.objects.select_related("agent", "created_by")
            .filter(ledger="agent", agent=target)
            .order_by("-created_at")[:50],
            request,
        )
        try:
            type_choices = list(getattr(WalletTransaction._meta.get_field("type"), "choices", []))
        except Exception:
            type_choices = []
    else:
        balance = 0
        month_sum = 0
        recent_txns = []
        type_choices = []

    # Restrict agent list to current business if possible
    agents = []
    if _is_manager_or_admin(request.user) and InventoryItem is not None:
        if biz_id:
            agents_qs = (
                InventoryItem.objects.filter(**_biz_filter_kwargs(InventoryItem, biz_id))
                .exclude(assigned_agent__isnull=True)
                .values("assigned_agent_id", "assigned_agent__username")
                .order_by("assigned_agent__username")
                .distinct()
            )
            agents = [{"id": r["assigned_agent_id"], "username": r["assigned_agent__username"]} for r in agents_qs]
        else:
            agents = list(User.objects.order_by("username").values("id", "username"))

    context = {
        "target": target,
        "balance": float(balance or 0),
        "month_sum": float(month_sum or 0),
        "recent_txns": recent_txns,
        "reasons": type_choices,
        "is_admin": _is_admin(request.user),
        "is_manager_or_admin": _is_manager_or_admin(request.user),
        "agents": agents,
        "today_year": today.year,
        "today_month": today.month,
    }
    return render(request, "inventory/wallet.html", context)


# -----------------------
# Stock management
# -----------------------
# --- add this tiny helper once near the top of views.py (outside any view) ---
# ----------------------------------------------------------------------------


from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

# Reuse the single source of truth helpers
from inventory.utils import _normalize_code, get_instock_item_for_business


# --------------------------------------------------------------------
# Small local helpers (kept here to avoid coupling to other modules)
# --------------------------------------------------------------------
def _ok(data, status=200):
    return JsonResponse({"ok": True, **data}, status=status)


def _err(msg, status=400):
    return JsonResponse({"ok": False, "error": msg}, status=status)


def _current_business_from_request(request: HttpRequest):
    """
    Heuristics to locate the active business on the request/user.
    Adjust if you have a canonical accessor.
    """
    return (
        getattr(getattr(request.user, "agent_profile", None), "business", None)
        or getattr(getattr(request.user, "profile", None), "business", None)
        or getattr(request, "business", None)
        or getattr(getattr(request, "tenant", None), "business", None)
    )


import json
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone

# ====================================================================
# 2) Sell endpoint: auto-move (if needed) + mark SOLD atomically
# ====================================================================
# ====================================================================
# 1) Business-wide status check for Scan SOLD (location never blocks)
# ====================================================================
from django.views.decorators.http import require_GET, require_http_methods

# Uses your existing helpers if present:
#   _ok, _err, _normalize_code, _current_business_from_request, get_instock_item_for_business
# ------------------------------------------------------------------


@login_required
@require_http_methods(["POST"])
def scan_sold_submit(request: HttpRequest):
    """
    Accepts form-POST or JSON.
    Inputs (any alias per group):
      - code | imei | serial
      - price | selling_price | final_price | amount
      - sale_location_id | location_id | location | current_location (optional; falls back to active scope)
      - commission | commission_percent | commission_pct (optional)
      - sold_date | sold_at | date (YYYY-MM-DD or ISO, optional)

    Behavior:
      - Finds unsold item within the active business (row-locked).
      - If a sale location is provided (or detected), moves item there (best-effort) and logs StockMovement when model exists.
      - Marks SOLD across common schemas: sold_at / status='sold' / is_sold / in_stock / available / qty→0 / sold_price / sold_by.
      - Creates a Sale row when available (best-effort).
    """

    # ----------------------------- helpers -----------------------------
    def _json_body() -> dict:
        if not request.body:
            return {}
        try:
            return json.loads(request.body.decode("utf-8"))
        except Exception:
            return {}

    def _get(payload: dict, *names: str, default=None):
        """Pull first non-empty value from payload or POST for any of the given names."""
        for n in names:
            if n in payload:
                v = payload.get(n)
                if v not in (None, ""):
                    return v
            if n in request.POST:
                v = request.POST.get(n)
                if v not in (None, ""):
                    return v
        return default

    def _parse_price(val):
        try:
            p = float(val)
            return p if p >= 0 else None
        except Exception:
            return None

    def _parse_date_maybe(val):
        """Return aware datetime if provided, else None. Accepts 'YYYY-MM-DD' or ISO strings."""
        if not val:
            return None
        try:
            if isinstance(val, str) and len(val) == 10 and val[4] == "-" and val[7] == "-":
                d = datetime.strptime(val, "%Y-%m-%d")
                dt = datetime(d.year, d.month, d.day, 0, 0, 0)
            else:
                dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            return dt
        except Exception:
            return None

    def _normalize_imei_or_serial(raw: str) -> str:
        """If it looks like an IMEI/long digits, keep the last 15 digits. Else, return trimmed as-is."""
        s = (raw or "").strip()
        digits = "".join(ch for ch in s if ch.isdigit())
        if len(digits) >= 15:  # classic IMEI case
            return digits[-15:]
        return s

    # ----------------------------- gather inputs -----------------------------
    payload = _json_body()

    raw_code = (_get(payload, "code", "imei", "serial", default="") or "").strip()
    if not raw_code:
        return _err("Missing code", status=400)

    # Use project helper if present, otherwise fallback
    try:
        code = _normalize_code(raw_code)  # project helper (preferred)
    except Exception:
        code = _normalize_imei_or_serial(raw_code)

    price_val = _get(payload, "price", "selling_price", "final_price", "amount", default=None)
    price = _parse_price(price_val)
    if price is None:
        return _err("Price must be a non-negative number", status=400)

    # Commission (optional)
    commission_percent = _get(payload, "commission", "commission_percent", "commission_pct", default=None)
    try:
        commission_percent = float(commission_percent) if commission_percent not in (None, "") else None
    except Exception:
        commission_percent = None

    # Desired sale location: explicit first, else try active scope
    sale_loc_id = _get(payload, "sale_location_id", "location_id", "location", "current_location", default=None)
    if sale_loc_id in ("", None):
        try:
            # If your project exposes an active scope helper, use it
            _biz_id, _loc_id = _active_scope(request)  # type: ignore  # (biz_id, loc_id)
            sale_loc_id = _loc_id
        except Exception:
            sale_loc_id = None
    if sale_loc_id is not None:
        try:
            sale_loc_id = int(str(sale_loc_id).strip())
        except Exception:
            return _err("Invalid sale location", status=400)

    sold_dt = _parse_date_maybe(_get(payload, "sold_date", "sold_at", "date", default=None))

    # Active business (required)
    try:
        business = _current_business_from_request(request)  # project helper (preferred)
    except Exception:
        business = None
    if business is None:
        return _err("No active business on session/user.", status=400)
    biz_id = getattr(business, "id", None)

    # ----------------------------- models (defensive) -----------------------------
    # Location
    Location = None
    for dotted in ("tenants.models", "inventory.models"):
        if Location:
            break
        try:
            Location = __import__(dotted, fromlist=["Location"]).Location  # type: ignore
        except Exception:
            Location = None  # type: ignore

    # Movement & Inventory
    try:
        from inventory.models import StockMovement  # type: ignore
    except Exception:
        StockMovement = None  # type: ignore
    try:
        from inventory.models import InventoryItem  # type: ignore
    except Exception:
        InventoryItem = None  # type: ignore

    # Sale model
    Sale = None
    for dotted in ("sales.models", "inventory.models"):
        if Sale:
            break
        try:
            Sale = __import__(dotted, fromlist=["Sale"]).Sale  # type: ignore
        except Exception:
            Sale = None  # type: ignore

    # Validate sale location (if provided)
    sale_loc = None
    if sale_loc_id is not None and Location is not None:
        try:
            q = Location.objects.all()
            # Handle either business_id or business FK
            if hasattr(Location, "business_id"):
                q = q.filter(business_id=biz_id)
            elif hasattr(Location, "business"):
                q = q.filter(business=biz_id)
            sale_loc = q.only("id").get(id=sale_loc_id)
        except Exception:
            return _err("Invalid sale location", status=400)

    # ----------------------------- transactional work -----------------------------
    with transaction.atomic():
        # Preferred tolerant finder (locks row)
        item = None
        try:
            item = get_instock_item_for_business(business, code, for_update=True)  # project helper
        except Exception:
            item = None

        # Fallback direct lookup, still business-scoped
        if not item and InventoryItem is not None:
            from django.db.models import Q

            q = InventoryItem.objects.all()
            if hasattr(InventoryItem, "business_id"):
                q = q.filter(business_id=biz_id)
            elif hasattr(InventoryItem, "business"):
                q = q.filter(business=biz_id)

            code_q = Q()
            if hasattr(InventoryItem, "imei"):
                code_q |= Q(imei__iexact=code)
            if hasattr(InventoryItem, "code"):
                code_q |= Q(code__iexact=code)
            if hasattr(InventoryItem, "serial"):
                code_q |= Q(serial__iexact=code)
            q = q.filter(code_q)

            # Exclude "sold-ish"
            not_sold = Q()
            if hasattr(InventoryItem, "status"):
                not_sold &= ~Q(status="sold")
            if hasattr(InventoryItem, "sold_at"):
                not_sold &= Q(sold_at__isnull=True)
            q = q.filter(not_sold)

            item = q.select_for_update(skip_locked=True).order_by("-id").first()

        if not item:
            return _err("Item not found in your business or already sold.", status=404)

        # Ensure location object if not provided and item already has one
        item_loc_field = None
        if hasattr(item, "current_location_id"):
            item_loc_field = "current_location"
        elif hasattr(item, "location_id"):
            item_loc_field = "location"

        # If no explicit sale_loc, keep item's current location as sale_loc (so Sale row can record it)
        if sale_loc is None and item_loc_field and Location is not None:
            try:
                existing = getattr(item, item_loc_field, None)
                if existing and getattr(existing, "id", None):
                    sale_loc = existing
            except Exception:
                pass

        # Auto-move + log movement (best-effort)
        if sale_loc is not None and item_loc_field:
            try:
                current_loc = getattr(item, item_loc_field, None)
                cur_id = getattr(current_loc, "id", None)
                if str(cur_id) != str(getattr(sale_loc, "id", None)):
                    # log stock movement if model is available
                    if StockMovement is not None:
                        try:
                            kwargs = {}
                            if hasattr(StockMovement, "business"):
                                kwargs["business"] = business
                            if hasattr(StockMovement, "item"):
                                kwargs["item"] = item
                            if hasattr(StockMovement, "from_location"):
                                kwargs["from_location"] = current_loc
                            if hasattr(StockMovement, "to_location"):
                                kwargs["to_location"] = sale_loc
                            if hasattr(StockMovement, "reason"):
                                kwargs["reason"] = "auto-move-on-sale"
                            if hasattr(StockMovement, "moved_by"):
                                kwargs["moved_by"] = request.user
                            if hasattr(StockMovement, "moved_at"):
                                kwargs["moved_at"] = timezone.now()
                            StockMovement.objects.create(**kwargs)
                        except Exception:
                            pass  # never block

                    setattr(item, item_loc_field, sale_loc)
                    item.save(update_fields=[item_loc_field])
            except Exception:
                pass  # never block

        # Mark SOLD across common schemas
        updates = set()
        when = sold_dt or timezone.now()

        if hasattr(item, "sold_at"):
            item.sold_at = when
            updates.add("sold_at")
        if hasattr(item, "sold_price"):
            item.sold_price = price
            updates.add("sold_price")
        if hasattr(item, "sold_by"):
            try:
                item.sold_by = request.user
                updates.add("sold_by")
            except Exception:
                pass

        if hasattr(item, "status"):
            try:
                item.status = "sold"
            except Exception:
                item.status = "SOLD"
            updates.add("status")

        for f, v in (("in_stock", False), ("available", False), ("availability", False), ("is_sold", True)):
            if hasattr(item, f):
                try:
                    setattr(item, f, v)
                    updates.add(f)
                except Exception:
                    pass

        for f in ("quantity", "qty"):
            if hasattr(item, f):
                try:
                    setattr(item, f, 0)
                    updates.add(f)
                except Exception:
                    pass

        # Persist changes
        try:
            item.save(update_fields=list(updates) if updates else None)
        except Exception:
            item.save()  # last resort

        # Create Sale row (best-effort)
        if Sale is not None:
            try:
                sale_kwargs = {}

                # relationships
                if hasattr(Sale, "business"):
                    sale_kwargs["business"] = business
                if hasattr(Sale, "item"):
                    sale_kwargs["item"] = item
                if hasattr(Sale, "location") and sale_loc is not None:
                    sale_kwargs["location"] = sale_loc

                # responsible user (whichever field exists)
                for ufield in ("sold_by", "agent", "cashier"):
                    if hasattr(Sale, ufield):
                        sale_kwargs[ufield] = request.user
                        break

                # identifier (code/imei/serial)
                ident = (
                    getattr(item, "imei", None) or getattr(item, "serial", None) or getattr(item, "code", None) or code
                )
                for f in ("imei", "serial", "code"):
                    if hasattr(Sale, f):
                        sale_kwargs[f] = ident
                        break

                # price
                for f in ("price", "selling_price", "final_price", "amount", "total"):
                    if hasattr(Sale, f):
                        sale_kwargs[f] = price
                        break

                # datetime
                for f in ("sold_at", "sale_date", "date", "created_at"):
                    if hasattr(Sale, f):
                        sale_kwargs[f] = when
                        break

                # commission
                if commission_percent is not None:
                    for f in ("commission_percent", "commission_pct", "commission"):
                        if hasattr(Sale, f):
                            sale_kwargs[f] = commission_percent
                            break

                Sale.objects.create(**sale_kwargs)
            except Exception:
                # never block the sale
                pass

    return _ok(
        {
            "sold": True,
            "code": code,
            "price": price,
            "sold_at": (sold_dt or timezone.now()).isoformat(),
            "location_id": getattr(sale_loc, "id", None) if sale_loc is not None else None,
        }
    )


# ====================================================================
# Your existing views (kept; minor safety imports added where needed)
# ====================================================================


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def update_stock(request, pk):
    """
    Inventory Â· Update Stock
    - Scopes the item to the active business.
    - Only managers/admins can edit inventory (your existing _can_edit_inventory).
    - Admins can optionally bulk-propagate price fields across same product in the same business.
    - HTML by default; JSON only when explicitly requested.
    """
    from django.contrib import messages
    from django.core.mail import mail_admins
    from django.http import JsonResponse
    from django.shortcuts import get_object_or_404, redirect, render
    from django.utils import timezone

    # Guards for missing models/forms (assumes these references exist elsewhere)
    try:
        from inventory.models import InventoryItem
    except Exception:
        InventoryItem = None
    try:
        from inventory.forms import InventoryItemForm
    except Exception:
        InventoryItemForm = None

    # External helpers expected in your codebase
    from .views_helpers import (  # adjust path if needed
        _audit,
        _can_edit_inventory,
        _is_admin,
        _is_agent_user,
        _scoped,
        _wants_json,
    )

    # Guards for missing models/forms
    if InventoryItem is None or InventoryItemForm is None:
        msg = "Inventory editing is not available."
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": msg}, status=500)
        messages.error(request, msg)
        return redirect("inventory:stock_list")

    # Only load items from the active business
    item = get_object_or_404(_scoped(InventoryItem.objects, request), pk=pk)

    # Permission check
    if not _can_edit_inventory(request.user):
        msg = (
            f"EDIT attempt BLOCKED: user '{request.user.username}' tried to edit "
            f"item {item.imei or item.pk} at {timezone.now():%Y-%m-%d %H:%M}."
        )
        _audit(item, request.user, "EDIT_DENIED", "Insufficient permissions")
        try:
            mail_admins(subject="Edit attempt blocked", message=msg, fail_silently=True)
        except Exception:
            pass
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": "Only managers/admins can edit inventory items."}, status=403)
        messages.error(request, "Only managers/admins can edit inventory items.")
        return redirect("inventory:stock_list")

    # -------------------- POST --------------------
    if request.method == "POST":
        form = InventoryItemForm(request.POST, instance=item, user=request.user)

        if not form.is_valid():
            if _wants_json(request):
                return JsonResponse({"ok": False, "errors": form.errors}, status=400)
            messages.error(request, "Please correct the errors below.")
            return render(request, "inventory/edit_stock.html", {"form": form, "item": item})

        # Enforce: only agents or managers can hold stock
        # Managers are operational supervisors and do NOT need AgentProfile
        new_holder = form.cleaned_data.get("assigned_agent")
        if new_holder and not _is_agent_user(new_holder):
            msg = "Only agents or managers can hold stock."
            if _wants_json(request):
                return JsonResponse({"ok": False, "error": msg}, status=400)
            messages.error(request, msg)
            return render(request, "inventory/edit_stock.html", {"form": form, "item": item})

        changed_fields = list(form.changed_data)

        # Non-admins cannot change prices
        price_fields = {"order_price", "selling_price"}
        if (price_fields & set(changed_fields)) and not _is_admin(request.user):
            msg = "Only admins can edit order/selling prices."
            if _wants_json(request):
                return JsonResponse({"ok": False, "error": msg}, status=403)
            messages.error(request, msg)
            return render(request, "inventory/edit_stock.html", {"form": form, "item": item})

        # Keep old values for audit
        old_vals = {name: getattr(item, name) for name in changed_fields}

        saved_item = form.save()

        # Optional bulk price propagation (admins only)
        bulk_result = {"updated": 0, "fields": {}}
        if _is_admin(request.user):
            bulk_updates = {}
            if "order_price" in changed_fields:
                bulk_updates["order_price"] = form.cleaned_data.get("order_price")
            if "selling_price" in changed_fields:
                bulk_updates["selling_price"] = form.cleaned_data.get("selling_price")

            if bulk_updates:
                base_mgr = (
                    InventoryItem.active
                    if hasattr(InventoryItem, "active")
                    else InventoryItem.objects.filter(is_active=True)
                )
                qs = _scoped(base_mgr, request).filter(product=saved_item.product).exclude(pk=saved_item.pk)
                updated = qs.update(**bulk_updates)
                bulk_result = {"updated": int(updated), "fields": list(bulk_updates.keys())}

                if updated:
                    _audit(
                        saved_item,
                        request.user,
                        "BULK_PRICE_UPDATE",
                        f"Updated {updated} items for product '{saved_item.product}'. Fields: {bulk_updates}",
                    )
                    if not _wants_json(request):
                        messages.info(
                            request,
                            f"Applied {', '.join(bulk_updates.keys())} to {updated} other '{saved_item.product}' item(s).",
                        )

        # Audit the single edit
        details = "Changed fields:\n" + (
            "\n".join([f"{k}: {old_vals.get(k)} \u2192 {getattr(saved_item, k)}" for k in changed_fields])
            if changed_fields
            else "No field changes"
        )
        _audit(saved_item, request.user, "EDIT", details)

        if _wants_json(request):
            payload_item = {
                "id": saved_item.pk,
                "imei": getattr(saved_item, "imei", None),
                "product": str(getattr(saved_item, "product", "")) if getattr(saved_item, "product", None) else None,
                "order_price": getattr(saved_item, "order_price", None),
                "selling_price": getattr(saved_item, "selling_price", None),
                "assigned_agent": getattr(getattr(saved_item, "assigned_agent", None), "id", None),
            }
            return JsonResponse(
                {
                    "ok": True,
                    "message": "Item updated.",
                    "changed_fields": changed_fields,
                    "bulk": bulk_result,
                    "item": payload_item,
                }
            )

        messages.success(request, "Item updated.")
        return redirect("inventory:stock_list")

    # -------------------- GET (render form) --------------------
    form = InventoryItemForm(instance=item, user=request.user)

    if _wants_json(request):
        payload_item = {
            "id": item.pk,
            "imei": getattr(item, "imei", None),
            "product": str(getattr(item, "product", "")) if getattr(item, "product", None) else None,
            "order_price": getattr(item, "order_price", None),
            "selling_price": getattr(item, "selling_price", None),
            "assigned_agent": getattr(getattr(item, "assigned_agent", None), "id", None),
        }
        return JsonResponse(
            {
                "ok": True,
                "data": {
                    "note": "update_stock ready",
                    "item": payload_item,
                    "can_edit_prices": bool(_is_admin(request.user)),
                },
            }
        )

    return render(request, "inventory/edit_stock.html", {"form": form, "item": item})


@require_POST
@never_cache
@login_required
def delete_stock(request, pk):
    # Local imports to make this function self-contained
    from django.contrib import messages
    from django.core.mail import mail_admins
    from django.db.models.deletion import ProtectedError
    from django.shortcuts import get_object_or_404, redirect
    from django.utils import timezone

    # Expected helpers/models in your codebase
    try:
        from inventory.models import InventoryItem
    except Exception:
        InventoryItem = None
    from .views_helpers import _audit, _is_admin, _scoped  # adjust path if needed

    if InventoryItem is None:
        messages.error(request, "Inventory model not available.")
        return redirect("inventory:stock_list")

    # Only delete within the active business
    item = get_object_or_404(_scoped(InventoryItem.objects, request), pk=pk)

    if not _is_admin(request.user):
        msg = (
            f"Deletion attempt BLOCKED: user '{request.user.username}' tried to delete "
            f"item {item.imei or item.pk} at {timezone.now():%Y-%m-%d %H:%M}."
        )
        _audit(item, request.user, "DELETE_DENIED", msg)
        mail_admins(subject="Deletion attempt blocked", message=msg, fail_silently=True)
        messages.error(request, "Only admins can delete items. Admin has been notified.")
        return redirect("inventory:stock_list")

    item_repr = f"{item.imei or item.pk} ({item.product})"
    try:
        _audit(
            item,
            request.user,
            "DELETE",
            f"Attempt by {request.user.username} at {timezone.now():%Y-%m-%d %H:%M}. Item: {item_repr}",
        )
        item.delete()
        messages.success(request, "Item deleted.")
    except ProtectedError:
        # Archive fallback
        if hasattr(item, "is_active"):
            item.is_active = False
            item.save(update_fields=["is_active"])
            _audit(item, request.user, "ARCHIVE_FALLBACK", "ProtectedError: related sales exist; archived instead.")
            messages.info(request, "This item has sales, so it was archived instead of deleted.")
        else:
            messages.error(request, "This item has related sales and cannot be deleted.")
    return redirect("inventory:stock_list")


@never_cache
@login_required
def restock_heatmap_api(request):
    """
    Fallback for cc/urls.py when inventory.api.api_stock_health is missing.
    Delegates to inventory.api.restock_heatmap_api if available,
    otherwise returns an empty payload.
    """
    try:
        from . import api as api_mod  # type: ignore

        if hasattr(api_mod, "restock_heatmap_api"):
            return api_mod.restock_heatmap_api(request)  # type: ignore[attr-defined]
        if hasattr(api_mod, "api_stock_health"):
            return api_mod.api_stock_health(request)  # type: ignore[attr-defined]
    except Exception:
        pass
    return JsonResponse({"ok": True, "heatmap": []})


# (INTENTIONALLY no duplicate api_mark_sold / stock_list / export_csv definitions here;
# keep the versions you already pasted from PART 1 and PART 2.)


# -----------------------
# Dashboard & list
# -----------------------
# inventory/views.py (add near other small helpers)
from django.db.models import Q


def _time_q_for(model, start_dt, end_dt, fields=("created_at",)):
    """
    Build a Q() that matches records in [start_dt, end_dt) over any of the given datetime fields,
    skipping fields that don't exist on the model. Falls back to an always-false Q if none match.
    """
    q = Q()
    meta = getattr(model, "_meta", None)
    for f in fields:
        if meta and f in {fld.name for fld in meta.get_fields()}:
            q |= Q(**{f + "__gte": start_dt, f + "__lt": end_dt})
    return q if q.children else Q(pk__isnull=True)  # always-false fallback


from django.http import HttpResponseBase  # make sure this import exists


@login_required
def generic_dashboard(request):
    """
    Generic/fallback dashboard for any business type.
    
    This is a REAL 200 page (no redirects) for:
    - Unrecognized business_kind
    - Legacy verticals  
    - Misconfigured registries
    
    CRITICAL: This view MUST NOT redirect or call vertical routing.
    It is the safe landing page to prevent infinite redirect loops.
    
    This is a MINIMAL, ROBUST implementation that cannot fail.
    """
    from django.contrib import messages
    
    # Require/resolve active business exactly once
    gate = _require_active_business(request)
    if isinstance(gate, HttpResponseBase):  # redirect/message case
        return gate
    try:
        biz, biz_id = gate  # expected tuple
    except Exception:
        # Fallback: no active business tuple; be defensive
        biz, biz_id = (None, None)
    
    # Get business_kind for display
    business_kind = getattr(biz, "business_kind", None) if biz else None
    
    # Minimal context - just enough to render the template
    ctx = {
        "business": biz,
        "business_kind": business_kind,
        "active_tab": "inventory_dashboard",
        # Safe defaults for template variables
        "sales_count": 0,
        "in_stock": 0,
        "sold": 0,
        "all_time_count": 0,
        "daily_labels": [],
        "daily_data": [],
        "cumulative": {},
        "top_stock": [],
        "products": [],
        "selected_model": None,
        "scope_label": "All",
        "period": "month",
        "range_preset": "month",
        "day_str": None,
        "start_dt": None,
        "end_dt": None,
        # Additional safe defaults
        "items_in_stock": 0,
        "active_stock_count": 0,
        "units_sold": 0,
        "total_units": 0,
        "revenue_total": 0,
        "total_revenue": 0,
        "costs_total": 0,
        "profit_total": 0,
        "low_items": 0,
        "revenue": 0,
        "costs": 0,
        "profit": 0,
    }
    
    # Try to render the dashboard template, but provide a safe fallback
    try:
        return render(request, "inventory/dashboard.html", ctx)
    except Exception as e:
        # Last resort fallback - show a simple page
        import logging
        logging.getLogger(__name__).error(f"Generic dashboard template error: {e}")
        
        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Dashboard · {biz.name if biz else 'Emajinet'}</title>
            <style>
                body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; padding: 24px; background: #f8fafc; }}
                .container {{ max-width: 800px; margin: 0 auto; background: white; padding: 32px; border-radius: 12px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
                h1 {{ margin: 0 0 16px; color: #0f172a; }}
                p {{ color: #64748b; line-height: 1.6; }}
                .btn {{ display: inline-block; padding: 12px 24px; background: #2563eb; color: white; text-decoration: none; border-radius: 8px; margin: 16px 8px 0 0; }}
                .btn:hover {{ background: #1d4ed8; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>Dashboard</h1>
                <p>Welcome to your dashboard. Your business is set up and ready to use.</p>
                <p><strong>Business:</strong> {biz.name if biz else 'N/A'}</p>
                <p><strong>Type:</strong> {business_kind or 'Not set'}</p>
                <a href="/inventory/" class="btn">View Inventory</a>
                <a href="/accounts/settings/" class="btn">Settings</a>
            </div>
        </body>
        </html>
        """
        return HttpResponse(html)


@login_required
def inventory_dashboard(request):
    """
    Main inventory dashboard dispatcher.
    
    ROUTING LOGIC (Best Practice SaaS):
    1. Recognized vertical -> redirect to vertical dashboard
    2. business_kind NULL/blank -> redirect to settings
    3. business_kind unknown/legacy -> redirect ONCE to generic_dashboard
    4. Already on dispatcher or phones business -> show phones dashboard
    
    LOOP PREVENTION:
    - Never redirect to self
    - Never redirect from generic_dashboard back here
    - Always provide a 200 landing page
    """
    # Require/resolve active business exactly once
    gate = _require_active_business(request)
    if isinstance(gate, HttpResponseBase):  # redirect/message case
        return gate
    try:
        biz, biz_id = gate  # expected tuple
    except Exception:
        # Fallback: no active business tuple; be defensive
        biz, biz_id = (None, None)

    # ============================================================================
    # VERTICAL ROUTING: Redirect non-phone businesses to their vertical dashboards
    # ============================================================================
    # This is the PHONES inventory dashboard - only phone businesses should see it
    import logging
    log = logging.getLogger(__name__)
    
    try:
        from inventory.utils_verticals import get_vertical_dashboard_url, get_vertical_kind
        from django.urls import NoReverseMatch, reverse

        # Try request.business first (set by middleware), then fall back to biz from gate
        active_business = getattr(request, "business", None) or biz
        business_kind = getattr(active_business, "business_kind", None) if active_business else None
        
        # Case 1: business_kind is NULL/blank -> redirect to settings
        if not business_kind:
            log.warning(f"Business {biz.name if biz else 'Unknown'} has no business_kind, redirecting to settings")
            try:
                return redirect(reverse("accounts:settings_unified"))
            except NoReverseMatch:
                try:
                    return redirect(reverse("accounts:settings_profile"))
                except NoReverseMatch:
                    # Last resort: continue to phones dashboard
                    pass
        
        # Case 2: Get vertical kind and route accordingly
        vertical_kind = get_vertical_kind(active_business)
        
        # If vertical is "generic" (unrecognized), redirect to generic dashboard
        if vertical_kind == "generic":
            log.info(f"Business {biz.name if biz else 'Unknown'} has unrecognized kind '{business_kind}', routing to generic dashboard")
            try:
                generic_url = reverse("inventory:generic_dashboard")
                # CRITICAL: Prevent loop - don't redirect if already on target
                if generic_url != request.path:
                    return redirect(generic_url)
            except NoReverseMatch:
                # If generic dashboard doesn't exist, show phones dashboard as fallback
                pass
        
        # If not a phones business and vertical is recognized, redirect to vertical dashboard
        if vertical_kind and vertical_kind != "phones" and vertical_kind != "generic":
            vertical_url_name = get_vertical_dashboard_url(vertical_kind)
            if vertical_url_name:
                try:
                    target_url = reverse(vertical_url_name)
                    # CRITICAL: Prevent redirect loop - if target is same as current path, don't redirect
                    if target_url != request.path:
                        return redirect(target_url)
                except NoReverseMatch:
                    # If vertical dashboard doesn't exist, redirect to generic dashboard
                    log.error(f"Vertical dashboard '{vertical_url_name}' not found for kind '{vertical_kind}', routing to generic")
                    try:
                        generic_url = reverse("inventory:generic_dashboard")
                        if generic_url != request.path:
                            return redirect(generic_url)
                    except NoReverseMatch:
                        pass
                        
    except Exception as e:
        # If vertical utilities aren't available, continue to default dashboard
        log.debug(f"Vertical routing failed: {e}")
        pass

    # NEW: calendar filter (range: all | 7d | month | day; day: YYYY-MM-DD)
    range_preset, day_str, start_dt, end_dt = get_preset_window(request, default_preset="month")

    # Back-compat: keep old ?period=month behavior if no new range supplied
    period = request.GET.get("period", "month")
    if request.GET.get("range"):
        period = {"7d": "7d", "all": "all", "day": "day"}.get(range_preset, "month")

    model_id = request.GET.get("model") or None
    today = timezone.localdate()
    tomorrow = today + timedelta(days=1)
    month_start = today.replace(day=1)

    # agent home location (for widening visibility)
    user_loc = _user_home_location(request.user)

    ver = get_dashboard_cache_version()
    cache_key = (
        f"dash:v{ver}:biz:{biz_id or 'none'}:u{request.user.id}"
        f":p:{period}:m:{model_id or 'all'}:r:{range_preset}:d:{day_str or '*'}"
    )
    cached = cache.get(cache_key)
    if cached:
        return _render_dashboard_safe(
            request, cached, today, cached.get("mtd_count", 0), cached.get("all_time_count", 0)
        )

    # Scope for KPIs and stock widgets (respect permissions AND business)
    if _can_view_all(request.user):
        sales_qs_all = _scoped(Sale.objects.select_related("item", "agent", "item__product"), request)
        items_qs = _scoped(
            InventoryItem.objects.select_related("product", "assigned_agent", "current_location"),
            request,
        )
        scope_label = "All agents"
    else:
        sales_qs_all = _scoped(
            Sale.objects.filter(agent=request.user).select_related("item", "agent", "item__product"),
            request,
        )
        # WIDEN agent visibility: own items OR unassigned OR at agent's home location
        items_qs = _scoped(
            InventoryItem.objects.select_related("product", "assigned_agent", "current_location"),
            request,
        ).filter(
            Q(assigned_agent=request.user)
            | Q(assigned_agent__isnull=True)
            | (Q(current_location=user_loc) if user_loc else Q(pk__isnull=False) & Q(assigned_agent=request.user))
        )
        scope_label = "My stock (incl. unassigned & location)"

    if model_id:
        sales_qs_all = sales_qs_all.filter(item__product_id=model_id)
        items_qs = items_qs.filter(product_id=model_id)

    # Period/window filter for charts + KPIs (sold_at range)
    time_q = _time_q_for(Sale, start_dt, end_dt, ("sold_at",))
    if time_q:
        sales_qs_period = sales_qs_all.filter(time_q)
    else:
        sales_qs_period = sales_qs_all
        if period == "month":
            sales_qs_period = sales_qs_all.filter(sold_at__gte=month_start)
        elif period == "7d":
            sales_qs_period = sales_qs_all.filter(sold_at__gte=timezone.now() - timedelta(days=7))

    # KPI: today + month + all-time (legacy)
    today_count = sales_qs_all.filter(sold_at__gte=today, sold_at__lt=tomorrow).count()
    dec2 = DecimalField(max_digits=14, decimal_places=2)
    today_total = (
        sales_qs_all.filter(sold_at__gte=today, sold_at__lt=tomorrow).aggregate(
            s=Coalesce(Sum("price"), Value(0), output_field=dec2)
        )["s"]
        or 0
    )
    mtd_count = sales_qs_all.filter(sold_at__gte=month_start, sold_at__lt=tomorrow).count()
    all_time_count = sales_qs_all.count()

    # NEW: window KPIs (respecting calendar range)
    window_totals = sales_qs_period.aggregate(window_revenue=Coalesce(Sum("price"), Value(0), output_field=dec2))
    window_count = sales_qs_period.count()
    window_revenue = float(window_totals.get("window_revenue") or 0)

    # ---- Agent ranking (ALL agents within this business) ----
    pct_dec = DecimalField(max_digits=5, decimal_places=2)
    rank_base = _scoped(Sale.objects.select_related("agent"), request)
    if model_id:
        rank_base = rank_base.filter(item__product_id=model_id)
    if time_q:
        rank_base = rank_base.filter(time_q)
    elif period == "month":
        rank_base = rank_base.filter(sold_at__gte=month_start)
    elif period == "7d":
        rank_base = rank_base.filter(sold_at__gte=timezone.now() - timedelta(days=7))

    commission_pct_dec = Cast(F("commission_pct"), pct_dec)
    commission_expr = ExpressionWrapper(
        Coalesce(F("price"), Value(0), output_field=dec2)
        * (Coalesce(commission_pct_dec, Value(0), output_field=pct_dec) / Value(100, output_field=pct_dec)),
        output_field=dec2,
    )
    agent_rank_qs = (
        rank_base.values("agent_id", "agent__username")
        .annotate(
            total_sales=Count("id"),
            earnings=Coalesce(Sum(commission_expr), Value(0), output_field=dec2),
            revenue=Coalesce(Sum("price"), Value(0), output_field=dec2),
        )
        .order_by("-earnings", "-total_sales", "agent__username")
    )
    agent_rank = list(agent_rank_qs)

    # Wallet summaries (decimal-safe)
    agent_wallet_summaries = {}
    agent_ids = [row["agent_id"] for row in agent_rank if row.get("agent_id")]
    if agent_ids and WalletTransaction is not None:
        w = _scoped(WalletTransaction.objects, request).filter(ledger="agent", agent_id__in=agent_ids)
        month_start_dt = timezone.make_aware(datetime.combine(month_start, dtime.min))
        today_dt = timezone.make_aware(datetime.combine(today, dtime.max))
        agent_wallet_rows = w.values("agent_id").annotate(
            balance=Coalesce(Sum("amount"), Value(0), output_field=dec2),
            lifetime_commission=Coalesce(
                Sum(Case(When(type="commission", then="amount"), default=Value(0), output_field=dec2)),
                Value(0),
                output_field=dec2,
            ),
            lifetime_advance=Coalesce(
                Sum(Case(When(type="advance", then="amount"), default=Value(0), output_field=dec2)),
                Value(0),
                output_field=dec2,
            ),
            lifetime_adjustment=Coalesce(
                Sum(Case(When(type="adjustment", then="amount"), default=Value(0), output_field=dec2)),
                Value(0),
                output_field=dec2,
            ),
            month_commission=Coalesce(
                Sum(
                    Case(
                        When(
                            type="commission", created_at__gte=month_start_dt, created_at__lte=today_dt, then="amount"
                        ),
                        default=Value(0),
                        output_field=dec2,
                    )
                ),
                Value(0),
                output_field=dec2,
            ),
            month_advance=Coalesce(
                Sum(
                    Case(
                        When(type="advance", created_at__gte=month_start_dt, created_at__lte=today_dt, then="amount"),
                        default=Value(0),
                        output_field=dec2,
                    )
                ),
                Value(0),
                output_field=dec2,
            ),
            month_adjustment=Coalesce(
                Sum(
                    Case(
                        When(
                            type="adjustment", created_at__gte=month_start_dt, created_at__lte=today_dt, then="amount"
                        ),
                        default=Value(0),
                        output_field=dec2,
                    )
                ),
                Value(0),
                output_field=dec2,
            ),
        )
        for r in agent_wallet_rows:
            uid = r["agent_id"]
            m_total = (r["month_commission"] or 0) + (r["month_advance"] or 0) + (r["month_adjustment"] or 0)
            lt_total = (r["lifetime_commission"] or 0) + (r["lifetime_advance"] or 0) + (r["lifetime_adjustment"] or 0)
            agent_wallet_summaries[uid] = {
                "balance": float(r["balance"] or 0),
                "month": {
                    "commission": float(r["month_commission"] or 0),
                    "advance": float(r["month_advance"] or 0),
                    "adjustment": float(r["month_adjustment"] or 0),
                    "total": float(m_total or 0),
                },
                "lifetime": {
                    "commission": float(r["lifetime_commission"] or 0),
                    "advance": float(r["lifetime_advance"] or 0),
                    "adjustment": float(r["lifetime_adjustment"] or 0),
                    "total": float(lt_total or 0),
                },
            }

    # Rank by wallet balance (desc), then earnings, then total sales
    for row in agent_rank:
        uid = row.get("agent_id")
        row["wallet_balance"] = float(agent_wallet_summaries.get(uid, {}).get("balance", 0.0))
    agent_rank.sort(
        key=lambda r: (
            r.get("wallet_balance", 0.0),
            float(r.get("earnings") or 0.0),
            int(r.get("total_sales") or 0),
        ),
        reverse=True,
    )

    # ===== Revenue / Profit last 12 months (scoped to business) =====
    def back_n_months(d: date, n: int) -> date:
        y = d.year
        m = d.month - n
        while m <= 0:
            m += 12
            y -= 1
        return date(y, m, 1)

    month_start_base = month_start
    last_12_labels = [back_n_months(month_start_base, n).strftime("%Y-%m") for n in range(11, -1, -1)]

    rev_qs = _scoped(Sale.objects.select_related("item"), request).filter(
        sold_at__gte=back_n_months(month_start_base, 11)
    )
    if not _can_view_all(request.user):
        rev_qs = rev_qs.filter(agent=request.user)
    if model_id:
        rev_qs = rev_qs.filter(item__product_id=model_id)

    rev_by_month = (
        rev_qs.annotate(m=TruncMonth("sold_at"))
        .values("m")
        .annotate(total=Coalesce(Sum("price"), Value(0), output_field=dec2))
        .order_by("m")
    )
    totals_map = {r["m"].strftime("%Y-%m"): float(r["total"] or 0) for r in rev_by_month if r["m"]}

    profit_expr_month = ExpressionWrapper(
        Coalesce(F("price"), Value(0), output_field=dec2)
        - Coalesce(F("item__order_price"), Value(0), output_field=dec2),
        output_field=dec2,
    )
    prof_by_month = (
        rev_qs.annotate(m=TruncMonth("sold_at"))
        .values("m")
        .annotate(total=Coalesce(Sum(profit_expr_month), Value(0), output_field=dec2))
        .order_by("m")
    )
    prof_map = {r["m"].strftime("%Y-%m"): float(r["total"] or 0) for r in prof_by_month if r["m"]}

    revenue_points = [totals_map.get(lbl, 0.0) for lbl in last_12_labels]
    profit_points = [prof_map.get(lbl, 0.0) for lbl in last_12_labels]

    # ===== Agents: total stock vs sold units (period filter applied, scoped) =====
    if _can_view_all(request.user):
        items_scope = _scoped(
            InventoryItem.objects.select_related("product", "assigned_agent", "current_location"),
            request,
        )
    else:
        base_items = _scoped(
            InventoryItem.objects.select_related("product", "assigned_agent", "current_location"),
            request,
        )
        items_scope = base_items.filter(
            Q(assigned_agent=request.user)
            | Q(assigned_agent__isnull=True)
            | (Q(current_location=user_loc) if user_loc else Q(pk__isnull=False) & Q(assigned_agent=request.user))
        )
    if model_id:
        items_scope = items_scope.filter(product_id=model_id)
    total_assigned = (
        items_scope.values("assigned_agent_id", "assigned_agent__username")
        .annotate(total_stock=Count("id"))
        .order_by("assigned_agent__username")
    )
    sold_units = sales_qs_period.values("agent_id").annotate(sold=Count("id"))
    sold_map = {r["agent_id"]: r["sold"] for r in sold_units}
    agent_rows = [
        {
            "agent_id": row["assigned_agent_id"],
            "agent": row["assigned_agent__username"] or "â€”",
            "total_stock": row["total_stock"],
            "sold_units": sold_map.get(row["assigned_agent_id"], 0),
        }
        for row in total_assigned
    ]

    # ===== NEW: Use centralized KPI service (includes COGS + Admin Costs) =====
    from inventory.services.dashboard_metrics import get_inventory_kpis

    # Determine period start/end for admin costs
    if start_dt and end_dt:
        period_start = start_dt
        period_end = end_dt
    elif period == "month":
        period_start = month_start
        period_end = tomorrow
    elif period == "7d":
        period_start = timezone.localdate() - timedelta(days=7)
        period_end = tomorrow
    else:
        # "all" or unknown
        period_start = None
        period_end = None

    # Get unified KPIs (revenue, costs including admin, profit, ratios, payment mix)
    kpis = get_inventory_kpis(
        business=biz,
        location=user_loc,
        sales_qs=sales_qs_period,
        start_date=period_start,
        end_date=period_end,
        model_filter=model_id,
    )

    # Extract values for backward compatibility with existing template variables
    pie_revenue = float(kpis["total_revenue"])
    pie_cost = float(kpis["total_costs"])  # Now includes COGS + admin costs!
    pie_profit = float(kpis["total_profit"])

    # Profit = revenue - total costs (cost of goods + business costs)
    # Defensive check: Ensure profit is ALWAYS revenue - costs, never just -costs
    pie_profit = pie_revenue - pie_cost

    cash_total = float(kpis["payment_mix_cash_amount"])
    bank_total = float(kpis["payment_mix_bank_amount"])
    mobile_total = float(kpis["payment_mix_mobile_amount"])
    total_payment_revenue = float(kpis["payment_mix_total"])

    cash_pct = kpis["payment_mix_cash_pct"]
    bank_pct = kpis["payment_mix_bank_pct"]
    mobile_pct = kpis["payment_mix_mobile_pct"]

    revenue_pct = kpis["rev_vs_costs_pct_revenue"]
    costs_pct_of_total = kpis["rev_vs_costs_pct_costs"]

    profit_pct = kpis["profit_vs_costs_pct_profit"]
    costs_pct_of_profit = kpis["profit_vs_costs_pct_costs"]
    low_margin_warning = kpis["profit_vs_costs_warning"]

    # ===== Battery / Stock health =====
    in_stock_qs = items_scope.filter(status="IN_STOCK")
    jug_count = in_stock_qs.count()
    jug_fill_pct = min(100, int(round((jug_count / 100.0) * 100))) if jug_count > 0 else 0
    if jug_count <= 20:
        jug_color = "red"
    elif 21 <= jug_count <= 50:
        jug_color = "yellow"
    elif 51 <= jug_count <= 69:
        jug_color = "mildgreen"
    else:
        jug_color = "lightgreen"

    if jug_count <= 10:
        stock_health = "Critical"
    elif jug_count <= 30:
        stock_health = "Low"
    else:
        stock_health = "Good"

    # Products dropdown (scoped)
    products = []
    if Product is not None:
        products_qs = _scoped(Product.objects.order_by("brand", "model", "variant"), request)
        products = products_qs.values("id", "brand", "model", "variant")

    # ===== Wallet (current user)
    def _sum(qs):
        return qs.aggregate(s=Coalesce(Sum("amount"), Value(0), output_field=dec2))["s"] or 0

    if WalletTransaction is not None:
        month_qs = _scoped(
            WalletTransaction.objects.filter(
                ledger="agent", agent=request.user, created_at__date__gte=month_start, created_at__date__lte=today
            ),
            request,
        )
        my_month_commission = _sum(month_qs.filter(type="commission"))
        my_month_advance = _sum(month_qs.filter(type="advance"))
        my_month_adjustment = _sum(month_qs.filter(type="adjustment"))
        life_qs = _scoped(WalletTransaction.objects.filter(ledger="agent", agent=request.user), request)
        my_life_commission = _sum(life_qs.filter(type="commission"))
        my_life_advance = _sum(life_qs.filter(type="advance"))
        my_life_adjustment = _sum(life_qs.filter(type="adjustment"))
        my_life_total = _sum(life_qs)
        my_balance = _sum(life_qs)
    else:
        my_month_commission = my_month_advance = my_month_adjustment = 0
        my_life_commission = my_life_advance = my_life_adjustment = my_life_total = 0
        my_balance = 0

    # NEW for UI: Profit Margin (% of selected period)
    profit_margin = int(round((pie_profit / pie_revenue) * 100)) if pie_revenue > 0 else 0

    # ===== Low / Out of Stock Items (by product, aggregated across all items) =====
    # Group by product and count items in stock
    from django.db.models import OuterRef, Subquery

    stock_by_product = in_stock_qs.values("product_id").annotate(stock_count=Count("id"))

    # Convert to dict for easy lookup
    stock_counts = {item["product_id"]: item["stock_count"] for item in stock_by_product}

    # Get all products and check their stock levels against thresholds
    if Product is not None:
        all_products = _scoped(Product.objects.all(), request).values("id", "low_stock_threshold")
        low_items_list = []
        out_of_stock_list = []

        for prod in all_products:
            prod_id = prod["id"]
            threshold = prod.get("low_stock_threshold", 5) or 5
            current_stock = stock_counts.get(prod_id, 0)

            if current_stock == 0:
                out_of_stock_list.append(prod_id)
            elif current_stock <= threshold:
                low_items_list.append(prod_id)

        low_items_count = len(low_items_list)
        out_of_stock_count = len(out_of_stock_list)
        total_low_out = low_items_count + out_of_stock_count
    else:
        low_items_count = 0
        out_of_stock_count = 0
        total_low_out = 0

    context = {
        "range": range_preset,
        "filter_day": day_str or "",
        "filter_start": start_dt.isoformat() if start_dt else None,
        "filter_end": end_dt.isoformat() if end_dt else None,
        "period": period,
        "model_id": int(model_id) if model_id else None,
        "products": list(products),
        "agent_rank": agent_rank,
        "agent_wallet_summaries": agent_wallet_summaries,
        "labels_json": json.dumps(last_12_labels),
        "revenue_points_json": json.dumps(revenue_points),
        "profit_points_json": json.dumps(profit_points),
        "pie_data_json": json.dumps([pie_cost, pie_revenue, pie_profit]),
        "agent_rows": agent_rows,
        "jug_count": jug_count,
        "jug_fill_pct": jug_fill_pct,
        "jug_color": jug_color,
        "stock_health": stock_health,
        "is_manager_or_admin": _is_manager_or_admin(request.user),
        "today_count": today_count,
        "mtd_count": mtd_count,
        "all_time_count": all_time_count,
        "today_total": float(today_total or 0),
        "profit_margin": profit_margin,
        "window_count": window_count,
        "window_revenue": window_revenue,
        # Stock alerts (low/out of stock)
        "low_items": total_low_out,
        "low_items_count": low_items_count,
        "out_of_stock_count": out_of_stock_count,
        # Active stock count (for dashboard KPIs)
        "active_stock_count": jug_count,
        "items_in_stock": jug_count,
        # Revenue, costs, profit for dashboard (from sales in selected period)
        # NOW INCLUDES ADMIN COSTS from wallet!
        "total_revenue": pie_revenue,
        "total_units": window_count,
        "costs_total": pie_cost,
        "profit_total": pie_profit,
        # Split costs for detailed display
        "cost_of_goods": float(kpis["total_cogs"]),
        "business_costs": float(kpis["total_admin_costs"]),
        # Payment Mix Battery
        "payment_mix": {
            "total": total_payment_revenue,
            "cash": {"amount": cash_total, "pct": cash_pct},
            "bank": {"amount": bank_total, "pct": bank_pct},
            "mobile": {"amount": mobile_total, "pct": mobile_pct},
        },
        # Revenue vs Costs Battery
        "rev_cost_mix": {
            "revenue": {"amount": pie_revenue, "pct": revenue_pct},
            "costs": {"amount": pie_cost, "pct": costs_pct_of_total},
        },
        # Profit vs Costs Battery
        "profit_cost_mix": {
            "profit": {"amount": pie_profit, "pct": profit_pct},
            "costs": {"amount": pie_cost, "pct": costs_pct_of_profit},
            "low_margin_warning": low_margin_warning,
        },
        # NEW: Full KPIs dict (for templates that want more detail)
        "kpis_detail": kpis,
        "kpis": {
            "scope": scope_label,
            "today_count": today_count,
            "month_count": mtd_count,
            "all_count": all_time_count,
        },
        "wallet": {
            "balance": float(my_balance or 0),
            "month": {
                "commission": float(my_month_commission or 0),
                "advance": float(my_month_advance or 0),
                "adjustment": float(my_month_adjustment or 0),
                "total": float((my_month_commission or 0) + (my_month_advance or 0) + (my_month_adjustment or 0)),
                "month_label": month_start.strftime("%b %Y"),
            },
            "lifetime": {
                "commission": float(my_life_commission or 0),
                "advance": float(my_life_advance or 0),
                "adjustment": float(my_life_adjustment or 0),
                "total": float(my_life_total or 0),
            },
        },
    }

    # --- Feature flags & slide config
    context["PREDICTIVE_ENABLED"] = bool(getattr(settings, "PREDICTIVE_ENABLED", True))
    context["THEME_ROTATE_ENABLED"] = False
    context["THEME_ROTATE_MS"] = int(getattr(settings, "THEME_ROTATE_MS", 10000))
    context["THEME_DEFAULT"] = str(getattr(settings, "THEME_DEFAULT", "style-1"))
    context["ROTATOR_MODE"] = "off"
    context["DASHBOARD_SLIDES"] = [
        {
            "key": "trends",
            "title": "Sales Trends",
            "apis": [
                "/inventory/api_sales_trend/?period=7d&metric=count",
                "/inventory/api_profit_bar/",
                "/inventory/api_top_models/?period=today",
            ],
        },
        {"key": "cash", "title": "Cash Overview", "apis": ["/inventory/api_cash_overview/"]},
        {"key": "agents", "title": "Agent Performance", "apis": ["/inventory/api_agent_trend/?months=6&metric=sales"]},
    ]

    cache.set(cache_key, context, 60)
    return _render_dashboard_safe(request, context, today, mtd_count, all_time_count)


# --- Wallet page (agent) ------------------------------------------------------
def wallet_page(request):
    """
    Simple read-only wallet page for a specific agent.
    Route: /inventory/wallet/?user=<id>
    """
    User = get_user_model()

    uid = request.GET.get("user") or request.GET.get("agent")
    if not uid:
        return redirect("/inventory/list/")

    target = get_object_or_404(User, pk=uid)

    # Lifetime balance
    balance = WalletTxn.objects.filter(user=target).aggregate(s=Sum("amount"))["s"] or 0

    # Monthly stats
    today = timezone.localdate()
    month_start = today.replace(day=1)
    next_month = (month_start.replace(day=28) + timezone.timedelta(days=4)).replace(day=1)

    monthly_total = (
        WalletTxn.objects.filter(user=target, created_at__gte=month_start, created_at__lt=next_month).aggregate(
            s=Sum("amount")
        )["s"]
        or 0
    )
    monthly_adv = (
        WalletTxn.objects.filter(
            user=target,
            created_at__gte=month_start,
            created_at__lt=next_month,
            reason="ADVANCE",
        ).aggregate(s=Sum("amount"))["s"]
        or 0
    )
    lifetime_total = balance

    # Paginated transactions
    txns_qs = WalletTxn.objects.filter(user=target).order_by("-created_at")
    paginator = Paginator(txns_qs, 25)
    page_obj = paginator.get_page(request.GET.get("page") or 1)

    def url_for(n):
        q = request.GET.copy()
        q["page"] = n
        return f"{request.path}?{q.urlencode()}"

    ctx = {
        "target": target,
        "balance": balance,
        "monthly_total": monthly_total,
        "monthly_adv": monthly_adv,
        "lifetime_total": lifetime_total,
        "txns": page_obj.object_list,
        "page_obj": page_obj,
        "url_for": url_for,
    }
    return render(request, "agents/wallet.html", ctx)


@with_active_location
def wallet_page(request):
    """
    Simple agent wallet ledger:
    - /inventory/wallet/?user=<id>  (defaults to current user)
    - shows monthly totals + paginated transactions
    """
    User = get_user_model()
    user_id = request.GET.get("user") or getattr(request.user, "id", None)
    target = get_object_or_404(User, id=user_id)

    # Totals
    now = timezone.localtime()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    txns_qs = WalletTxn.objects.filter(user=target).order_by("-created_at")

    def _sum(qs):
        from django.db.models import Sum

        return float(qs.aggregate(s=Sum("amount"))["s"] or 0)

    balance = _sum(txns_qs)
    monthly_total = _sum(txns_qs.filter(created_at__gte=month_start))
    monthly_adv = _sum(txns_qs.filter(created_at__gte=month_start, reason="ADVANCE"))
    lifetime_total = _sum(txns_qs)

    # Pagination
    page = int(request.GET.get("page", 1) or 1)
    pager = Paginator(txns_qs, 25)
    page_obj = pager.get_page(page)

    def url_for(n):
        q = request.GET.copy()
        q["page"] = n
        return f"{request.path}?{q.urlencode()}"

    ctx = {
        "target": target,
        "balance": balance,
        "monthly_total": monthly_total,
        "monthly_adv": monthly_adv,
        "lifetime_total": lifetime_total,
        "txns": page_obj.object_list,
        "page_obj": page_obj,
        "url_for": url_for,
    }
    return render(request, "agents/wallet.html", ctx)


# --- END PART 3/3 ---
