"""Operation handlers for the shared sync engine.

Each vertical registers the operation types it supports. A handler applies one
operation for one business inside the caller's transaction and returns
(server_ref, result). It raises:
  * ConflictError  - the business state no longer allows it (stock gone, IMEI already
                     sold, product deactivated). The operation is preserved for a
                     manager to reconcile; never discarded.
  * RejectError    - the payload itself is invalid or not permitted.
Handlers must re-check permissions and tenancy on the server; nothing the device
says is trusted beyond being a request.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Callable, Dict, Tuple

from django.core.exceptions import ValidationError


class ConflictError(Exception):
    def __init__(self, message, code="conflict"):
        super().__init__(message)
        self.code = code


class RejectError(Exception):
    def __init__(self, message, code="rejected"):
        super().__init__(message)
        self.code = code


Handler = Callable[..., Tuple[str, dict]]
REGISTRY: Dict[str, Handler] = {}
# Mobile money / bank confirmations need the internet; offline records may only
# claim cash received or credit owed (see docs/offline/README.md).
OFFLINE_PAYMENT_METHODS = {"cash", "credit"}


def register(op_type: str):
    def deco(fn):
        REGISTRY[op_type] = fn
        return fn
    return deco


def _conflict_code(msg: str) -> str:
    m = msg.lower()
    if "not in stock" in m:
        return "serial_unavailable"
    if "insufficient stock" in m:
        return "insufficient_stock"
    if "inactive" in m:
        return "product_inactive"
    if "not found" in m:
        return "product_missing"
    return "conflict"


# --------------------------------------------------------------------- General Store
@register("retail.sale")
def retail_sale(*, business, user, payload: dict, op_id: str, offline: bool) -> Tuple[str, dict]:
    from inventory.services import mixed_retail as svc

    lines = payload.get("lines")
    if not isinstance(lines, list) or not lines or len(lines) > 200:
        raise RejectError("A sale needs between 1 and 200 lines.", "bad_lines")
    clean = []
    for ln in lines:
        if not isinstance(ln, dict):
            raise RejectError("Bad sale line.", "bad_lines")
        clean.append({"product_id": ln.get("product_id"), "quantity": ln.get("quantity"),
                      "unit_price": ln.get("unit_price"), "serials": ln.get("serials") or []})
    method = str(payload.get("payment_method") or "cash")
    payments = payload.get("payments") if isinstance(payload.get("payments"), dict) else None
    if offline:
        used = {method} if not payments else {k for k, v in payments.items() if str(v or "").strip() not in ("", "0")}
        if used - OFFLINE_PAYMENT_METHODS:
            raise RejectError("Mobile money and bank payments recorded offline cannot be confirmed. "
                              "Record them online.", "payment_needs_internet")
    due = None
    if payload.get("credit_due_date"):
        from datetime import date

        try:
            due = date.fromisoformat(str(payload["credit_due_date"])[:10])
        except ValueError:
            due = None
    if payments and str(payments.get("credit", "")).strip() and not str(payload.get("customer_name") or "").strip():
        raise RejectError("A credit sale needs the customer's name.", "credit_needs_name")
    try:
        res = svc.sell(business=business, user=user, lines=clean, payments=payments, payment_method=method,
                       customer_name=str(payload.get("customer_name") or "")[:255],
                       customer_phone=str(payload.get("customer_phone") or "")[:20],
                       receipt_ref=op_id[:50], notes=str(payload.get("notes") or "")[:1000], credit_due_date=due)
    except ValidationError as exc:
        msg = "; ".join(exc.messages)
        code = _conflict_code(msg)
        if code == "conflict" and ("valid" in msg.lower() or "price" in msg.lower() or "quantity" in msg.lower()):
            raise RejectError(msg, "invalid")
        raise ConflictError(msg, code)
    return res["receipt_ref"], {"total": str(res["total"]), "duplicate": bool(res.get("duplicate"))}


@register("retail.expense")
def retail_expense(*, business, user, payload: dict, op_id: str, offline: bool) -> Tuple[str, dict]:
    from datetime import date

    from inventory.models_mixed_retail import RetailExpense

    try:
        amount = Decimal(str(payload.get("amount", "")).replace(",", ""))
    except (InvalidOperation, ValueError):
        raise RejectError("Enter a valid amount.", "invalid")
    if amount.is_nan() or amount <= 0 or amount > Decimal("1000000000"):
        raise RejectError("Enter an amount greater than zero.", "invalid")
    desc = str(payload.get("description") or "").strip()[:255]
    if not desc:
        raise RejectError("Describe the expense.", "invalid")
    cats = {c for c, _ in RetailExpense.CATEGORY_CHOICES}
    cat = payload.get("category") if payload.get("category") in cats else "other"
    try:
        when = date.fromisoformat(str(payload.get("expense_date") or "")[:10])
    except ValueError:
        from django.utils import timezone

        when = timezone.localdate()
    e = RetailExpense.objects.create(business=business, amount=amount.quantize(Decimal("0.01")), category=cat,
                                     description=desc, expense_date=when,
                                     notes=(str(payload.get("notes") or "")[:1000] + f"\n[offline {op_id}]").strip(),
                                     created_by=user)
    return f"expense:{e.pk}", {"amount": str(e.amount)}
