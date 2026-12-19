"""Welding job money: status steps, payments, materials used, job costs and job profit.

Honest accounting (CLAUDE.md 14, 35, 36):
- An accepted job is money expected (the customer owes it); it is not money in.
- A payment (deposit, progress, balance) is money in on the day it is received.
- Materials used on the job and the job's own costs reduce that job's profit. A material
  with no known cost is reported as uncosted, never as free.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

ZERO = Decimal("0")
CENT = Decimal("0.01")
_MONEY = DecimalField(max_digits=18, decimal_places=2)


def _money(raw, label: str) -> Decimal:
    text = str(raw if raw is not None else "").replace(",", "").strip()
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        raise ValidationError(f"Enter a valid {label}.")
    if not value.is_finite() or value <= 0:
        raise ValidationError(f"Enter a {label} above zero.")
    return value.quantize(CENT)


# --------------------------------------------------------------------- status
def next_steps(status: str) -> list[str]:
    """Moves offered from a stage. Small jobs can be finished in one step."""
    from inventory.models_welding import WeldingJobStatus as S

    return {
        S.PENDING: [S.IN_PROGRESS, S.READY, S.DELIVERED, S.CANCELLED],
        S.IN_PROGRESS: [S.READY, S.DELIVERED, S.CANCELLED],
        S.READY: [S.DELIVERED, S.IN_PROGRESS, S.CANCELLED],
    }.get(status, [])


@transaction.atomic
def set_status(job, new_status: str):
    from inventory.models_welding import WeldingJob, WeldingJobStatus as S

    job = WeldingJob.objects.select_for_update().get(pk=job.pk)
    if new_status == job.status:
        return job
    if new_status not in next_steps(job.status):
        raise ValidationError(f"A {job.get_status_display().lower()} job can't be moved to that stage.")
    now = timezone.now()
    job.status = new_status
    if new_status in (S.IN_PROGRESS, S.READY, S.DELIVERED) and not job.started_at:
        job.started_at = now
    if new_status in (S.READY, S.DELIVERED) and not job.completed_at:
        job.completed_at = now
    if new_status == S.DELIVERED:
        job.delivered_at = job.delivered_at or now
        if not job.final_price:
            job.final_price = job.quoted_price
    job.save()
    return job


# --------------------------------------------------------------------- invoice + payments
def job_invoices(job):
    from django.db.models import Q

    from inventory.models_welding import WeldingInvoice, WeldingInvoiceStatus

    q = Q(job=job)
    if job.quote_id:
        q |= Q(quote_id=job.quote_id)
    return WeldingInvoice.objects.filter(q, business_id=job.business_id).exclude(
        status=WeldingInvoiceStatus.CANCELLED)


@transaction.atomic
def invoice_for_job(job, user=None):
    """The job's invoice, created once from its quote (or from the job price)."""
    from inventory.models_welding import WeldingInvoice, WeldingInvoiceStatus, WeldingJob
    from inventory.services.welding_finance import build_invoice_line_items_from_quote, sync_quote_totals

    job = WeldingJob.objects.select_for_update().get(pk=job.pk)
    existing = job_invoices(job).order_by("created_at").first()
    if existing:
        if existing.job_id is None:
            WeldingInvoice.objects.filter(pk=existing.pk).update(job=job)
            existing.job = job
        return existing
    price = job.final_price or job.quoted_price or ZERO
    if price <= 0:
        raise ValidationError("This job has no price yet. Set the price before taking payments.")
    quote = job.quote
    if quote is not None:
        sync_quote_totals(quote)
        lines = build_invoice_line_items_from_quote(quote)
        subtotal, total = quote.subtotal, quote.total
        if job.final_price and job.final_price != quote.total:
            subtotal = total = job.final_price
            lines = [{"description": job.product_description or f"Job {job.job_number}", "quantity": "1",
                      "unit_price": str(job.final_price), "total": str(job.final_price)}]
    else:
        lines = [{"description": job.product_description or f"Job {job.job_number}", "quantity": "1",
                  "unit_price": str(price), "total": str(price)}]
        subtotal = total = price
    return WeldingInvoice.objects.create(
        business_id=job.business_id, quote=quote, job=job, customer_name=job.customer_name,
        customer_phone=job.customer_phone, line_items=lines, subtotal=subtotal, total=total,
        status=WeldingInvoiceStatus.SENT, issue_date=timezone.localdate(),
        terms=getattr(quote, "terms", "") or "", created_by=user if getattr(user, "pk", None) else None,
    )


@transaction.atomic
def record_payment(invoice, amount, *, paid_on: date | None = None, method: str = "cash", note: str = "",
                   user=None, job=None):
    """Add one payment to an invoice. Locked; refuses more than the balance (was silently capped)."""
    from inventory.models_welding import WeldingInvoice, WeldingInvoiceStatus, WeldingPayment

    invoice = WeldingInvoice.objects.select_for_update().get(pk=invoice.pk)
    if invoice.status == WeldingInvoiceStatus.CANCELLED:
        raise ValidationError("This invoice is cancelled.")
    value = _money(amount, "payment amount")
    balance = (invoice.total or ZERO) - (invoice.amount_paid or ZERO)
    if balance <= 0:
        raise ValidationError("This invoice is already fully paid.")
    if value > balance:
        raise ValidationError(f"The balance is MWK {balance:,.0f}; you entered MWK {value:,.0f}.")
    paid_on = paid_on or timezone.localdate()
    if paid_on > timezone.localdate():
        raise ValidationError("The payment date can't be in the future.")
    if method not in dict(WeldingPayment.METHODS):
        method = "other"
    payment = WeldingPayment.objects.create(
        business_id=invoice.business_id, invoice=invoice, job=job or invoice.job, amount=value, paid_on=paid_on,
        method=method, note=(note or "")[:255], created_by=user if getattr(user, "pk", None) else None)
    invoice.amount_paid = (invoice.amount_paid or ZERO) + value
    invoice.paid_date = max(invoice.paid_date, paid_on) if invoice.paid_date else paid_on
    invoice.status = WeldingInvoiceStatus.PAID if invoice.amount_paid >= invoice.total else WeldingInvoiceStatus.PARTIAL
    invoice.save(update_fields=["amount_paid", "paid_date", "status", "updated_at"])
    return payment


# --------------------------------------------------------------------- materials + costs
def material_unit_cost(material) -> Decimal | None:
    """Average purchase cost from stock-ins with a cost; else a price the workshop confirmed; else unknown."""
    from inventory.models_welding import WeldingMaterialStockMove as M

    ins = M.objects.filter(material=material, move_type=M.MoveType.IN, unit_cost_mwk__isnull=False)
    agg = ins.aggregate(
        q=Coalesce(Sum("quantity"), ZERO, output_field=_MONEY),
        v=Coalesce(Sum(ExpressionWrapper(F("quantity") * F("unit_cost_mwk"), output_field=_MONEY)), ZERO,
                   output_field=_MONEY))
    if agg["q"] and agg["q"] > 0:
        return (agg["v"] / agg["q"]).quantize(CENT)
    if material.price_confirmed and material.price_mwk and material.price_mwk > 0:
        return Decimal(material.price_mwk).quantize(CENT)
    return None


@transaction.atomic
def use_material(job, material_id, quantity, *, user=None, note: str = ""):
    from inventory.models_welding import WeldingMaterial, WeldingMaterialStockMove as M

    material = WeldingMaterial.objects.select_for_update().filter(
        pk=material_id, business_id=job.business_id, is_active=True).first() if str(material_id).isdigit() else None
    if material is None:
        raise ValidationError("Choose a material from your list.")
    try:
        qty = Decimal(str(quantity or "").replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValidationError("Enter a valid quantity.")
    if not qty.is_finite() or qty <= 0:
        raise ValidationError("Enter a quantity above zero.")
    qty = qty.quantize(CENT)
    on_hand = material.quantity_in_stock or ZERO
    if qty > on_hand:
        raise ValidationError(f"Only {on_hand.normalize():f} {material.get_unit_display().lower()} of "
                              f"{material.name} in stock. Stock in first, then record the use.")
    cost = material_unit_cost(material)
    move = M.objects.create(material=material, move_type=M.MoveType.OUT, quantity=qty, unit_cost_mwk=cost, job=job,
                            notes=(note or f"Used on job {job.job_number}")[:500],
                            created_by=user if getattr(user, "pk", None) else None)
    material.quantity_in_stock = on_hand - qty
    material.save(update_fields=["quantity_in_stock", "updated_at"])
    return move


def add_job_cost(job, *, category: str, amount, description: str, user=None):
    from inventory.models_welding import WeldingCost

    choices = dict(WeldingCost._meta.get_field("category").choices)
    if category not in choices:
        category = "other"
    description = " ".join((description or "").split())[:255] or choices[category]
    return WeldingCost.objects.create(
        business_id=job.business_id, job=job, amount=_money(amount, "amount"), category=category,
        description=description, incurred_on=timezone.localdate(),
        created_by=user if getattr(user, "pk", None) else None)


# --------------------------------------------------------------------- the job's money
def job_money(job) -> dict:
    from inventory.models_welding import WeldingMaterialStockMove as M, WeldingPayment

    price = job.final_price or job.quoted_price or ZERO
    invoices = list(job_invoices(job))
    invoiced = sum((i.total or ZERO for i in invoices), ZERO)
    paid = sum((i.amount_paid or ZERO for i in invoices), ZERO)
    payments = list(WeldingPayment.objects.filter(invoice__in=invoices).order_by("paid_on", "created_at"))
    used = list(M.objects.filter(job=job, move_type=M.MoveType.OUT).select_related("material").order_by("date", "id"))
    for m in used:
        m.line_cost = (m.quantity * m.unit_cost_mwk).quantize(CENT) if m.unit_cost_mwk is not None else None
    materials_cost = sum((m.line_cost for m in used if m.line_cost is not None), ZERO)
    uncosted = [m for m in used if m.unit_cost_mwk is None]
    costs = list(job.job_costs.all().order_by("incurred_on", "id"))
    other_costs = sum((c.amount for c in costs), ZERO)
    total_costs = materials_cost + other_costs
    return {
        "price": price,
        "invoice": invoices[0] if invoices else None,
        "invoiced": invoiced,
        "paid": paid,
        "owed": max(price - paid, ZERO) if job.status != "cancelled" else ZERO,
        "paid_pct": int(min(paid / price * 100, 100)) if price > 0 else 0,
        "payments": payments,
        "materials_used": used,
        "materials_cost": materials_cost.quantize(CENT),
        "uncosted_materials": uncosted,
        "costs": costs,
        "other_costs": other_costs,
        "total_costs": total_costs.quantize(CENT),
        "profit": (price - total_costs).quantize(CENT) if price > 0 else None,
        "profit_complete": bool(used or costs) and not uncosted,
        "margin_pct": round(float((price - total_costs) / price * 100), 1) if price > 0 else None,
    }


@transaction.atomic
def receive_material(business, user, *, material_id, quantity, unit_cost=None, received_on=None, notes: str = ""):
    """Stock in a material bought for the workshop: the stock move and the level change together on a
    locked row. A cost typed here is what the workshop actually paid (confirms the price); blank stays
    unknown on the move."""
    from inventory.models_welding import WeldingMaterial, WeldingMaterialStockMove

    material = WeldingMaterial.objects.select_for_update().filter(pk=material_id, business=business).first()
    if material is None:
        raise ValidationError("That material was not found.")
    try:
        qty = Decimal(str(quantity).replace(",", "").strip())
    except Exception:
        raise ValidationError("Enter a valid quantity.")
    if not qty.is_finite() or qty <= 0:
        raise ValidationError("Quantity must be more than zero.")
    cost = None
    if unit_cost not in (None, ""):
        try:
            cost = Decimal(str(unit_cost).replace(",", "").strip())
        except Exception:
            raise ValidationError("Enter a valid unit cost.")
        if not cost.is_finite() or cost < 0:
            raise ValidationError("Unit cost can't be negative.")
    move = WeldingMaterialStockMove.objects.create(
        material=material, move_type="in", quantity=qty, unit_cost_mwk=cost,
        date=received_on or timezone.localdate(), notes=str(notes or "")[:500], created_by=user)
    material.quantity_in_stock += qty
    if cost is not None:
        material.price_mwk = cost
        material.price_confirmed = True  # the price the workshop actually paid
    material.save()
    return {"material": material, "move": move, "quantity": qty, "unit_cost": cost}
