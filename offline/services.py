"""The one sync engine: apply a batch of device operations exactly once each."""
from __future__ import annotations

import logging
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .handlers import REGISTRY, ConflictError, RejectError
from .models import OfflineDevice, SyncOperation

log = logging.getLogger(__name__)
MAX_BATCH = 50


def touch_device(business, user, device_id: str, *, app_version="", pending=None, failed=None, label=""):
    device_id = (device_id or "").strip()[:64]
    if not device_id:
        return None
    now = timezone.now()
    dev, _ = OfflineDevice.objects.get_or_create(business=business, user=user, device_id=device_id,
                                                 defaults={"first_seen": now, "last_seen": now})
    dev.last_seen = now
    fields = ["last_seen"]
    if app_version:
        dev.app_version = str(app_version)[:40]; fields.append("app_version")
    if label:
        dev.label = str(label)[:120]; fields.append("label")
    if pending is not None:
        dev.reported_pending = max(0, int(pending)); dev.reported_at = now; fields += ["reported_pending", "reported_at"]
    if failed is not None:
        dev.reported_failed = max(0, int(failed)); fields.append("reported_failed")
    dev.save(update_fields=fields)
    return dev


def _client_time(v):
    if not v:
        return None
    try:
        dt = parse_datetime(str(v))
    except (TypeError, ValueError):
        return None
    if dt and timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def apply_operation(*, business, user, device, op: dict, offline: bool = True) -> dict:
    """Apply one operation. Returns the acknowledgement (always the same for a given id)."""
    op_id = str(op.get("id") or "").strip()[:64]
    op_type = str(op.get("type") or "")[:40]
    payload = op.get("payload") if isinstance(op.get("payload"), dict) else {}
    if not op_id or len(op_id) < 8:
        return {"id": op_id, "status": "rejected", "code": "bad_id", "message": "Missing operation id."}

    existing = SyncOperation.objects.filter(business=business, client_op_id=op_id).first()
    if existing is not None:
        SyncOperation.objects.filter(pk=existing.pk).update(attempts=existing.attempts + 1)
        return existing.ack(duplicate=True)

    handler = REGISTRY.get(op_type)
    status, code, message, ref, result = SyncOperation.APPLIED, "", "", "", {}
    try:
        with transaction.atomic():
            if handler is None:
                raise RejectError("This kind of record cannot be synced.", "unknown_type")
            # The ledger row and the business effect commit together or not at all.
            row = SyncOperation.objects.create(
                business=business, user=user, device=device, client_op_id=op_id, op_type=op_type, payload=payload,
                client_created_at=_client_time(op.get("created_at")), status=SyncOperation.APPLIED,
                made_offline=offline)
            ref, result = handler(business=business, user=user, payload=payload, op_id=op_id, offline=offline)
            SyncOperation.objects.filter(pk=row.pk).update(server_ref=str(ref)[:80], result=result)
            return {"id": op_id, "status": "applied", "server_ref": str(ref)[:80], "message": "", "code": "",
                    "duplicate": bool(result.get("duplicate"))}
    except IntegrityError:
        # Another request with the same id won the race; return its acknowledgement.
        again = SyncOperation.objects.filter(business=business, client_op_id=op_id).first()
        if again is not None:
            return again.ack(duplicate=True)
        status, code, message = SyncOperation.CONFLICT, "integrity", "Could not save this record; it is kept for review."
    except ConflictError as exc:
        status, code, message = SyncOperation.CONFLICT, exc.code, str(exc)[:500]
    except RejectError as exc:
        status, code, message = SyncOperation.REJECTED, exc.code, str(exc)[:500]
    except Exception:  # never lose the record: keep it for a person to look at
        log.exception("offline op %s (%s) failed for business %s", op_id, op_type, business.pk)
        status, code, message = SyncOperation.CONFLICT, "server_error", "Something went wrong saving this record; it is kept for review."
    try:
        row = SyncOperation.objects.create(business=business, user=user, device=device, client_op_id=op_id,
                                           op_type=op_type, payload=payload, status=status, error_code=code,
                                           message=message, client_created_at=_client_time(op.get("created_at")),
                                           made_offline=offline)
        return row.ack()
    except IntegrityError:
        return SyncOperation.objects.get(business=business, client_op_id=op_id).ack(duplicate=True)


def apply_batch(*, business, user, device, ops: list, offline=None) -> list:
    """Apply in the order given; an op whose `after` dependency is not applied waits."""
    acks, done = [], {}
    for op in (ops or [])[:MAX_BATCH]:
        if not isinstance(op, dict):
            continue
        dep = str(op.get("after") or "")
        if dep:
            st = done.get(dep) or (SyncOperation.objects.filter(business=business, client_op_id=dep)
                                   .values_list("status", flat=True).first())
            if st != SyncOperation.APPLIED:
                acks.append({"id": op.get("id"), "status": "waiting", "code": "dependency",
                             "message": "Waiting for an earlier record to sync."})
                continue
        ack = apply_operation(business=business, user=user, device=device, op=op,
                              offline=bool(op.get("offline")) if offline is None else offline)
        done[ack.get("id")] = ack.get("status")
        acks.append(ack)
    return acks


def retry_operation(op: SyncOperation, *, user) -> dict:
    """Manager retries a conflict (e.g. after stocking in). Same id, so still exactly once."""
    handler = REGISTRY.get(op.op_type)
    if op.status != SyncOperation.CONFLICT or handler is None:
        return op.ack()
    try:
        with transaction.atomic():
            locked = SyncOperation.objects.select_for_update().get(pk=op.pk)
            if locked.status != SyncOperation.CONFLICT:
                return locked.ack()
            ref, result = handler(business=op.business, user=op.user or user, payload=op.payload,
                                  op_id=op.client_op_id, offline=op.made_offline)
            locked.status, locked.server_ref, locked.result = SyncOperation.APPLIED, str(ref)[:80], result
            locked.error_code, locked.message = "", ""
            locked.resolved_at, locked.resolved_by, locked.resolution_note = timezone.now(), user, "Retried"
            locked.attempts += 1
            locked.save()
            return locked.ack()
    except (ConflictError, RejectError) as exc:
        SyncOperation.objects.filter(pk=op.pk).update(message=str(exc)[:500], attempts=op.attempts + 1)
        op.refresh_from_db()
        return op.ack()


def dismiss_operation(op: SyncOperation, *, user, note: str) -> dict:
    if op.status in (SyncOperation.CONFLICT, SyncOperation.REJECTED):
        SyncOperation.objects.filter(pk=op.pk).update(status=SyncOperation.DISMISSED, resolved_at=timezone.now(),
                                                      resolved_by=user, resolution_note=(note or "Dismissed")[:255])
        op.refresh_from_db()
    return op.ack()
