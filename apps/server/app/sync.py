from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import event, select, tuple_
from sqlalchemy.inspection import inspect as sa_inspect
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import (
    AnesthesiaObservation, AnesthesiaRecord, Attachment, CashbookEntry,
    Diagnosis, DiagnosticTest, Expense, FollowUp, Hospitalization,
    InventoryAdjustment, InventoryBatch, InventoryDispense, InventoryItem,
    InventoryReceipt, InventoryUnitConversion, Invoice, InvoiceItem, Owner,
    Payment, Pet, Prescription, ProcedureRecord, ProfilePhoto, StockMovement,
    SupplierCreditSettlement, SupplierReturn, SupplierReturnLine, Vaccination,
    InvoiceStockReturn, InvoiceStockReturnLine,
    Visit, VitalSign, SyncConflict, SyncCursor, SyncIdentity, SyncInbox,
    SyncNode, SyncOutbox, SyncTombstone, utcnow,
)

# Authentication, employee permissions, sessions, clinic settings and the
# append-only audit hash chain are intentionally excluded. User references
# remain explicitly marked as source-local references in event payloads.
SYNC_ENTITY_CLASSES = (
    Owner, Pet, Visit, VitalSign, Diagnosis, Prescription, Vaccination,
    Invoice, InvoiceItem, Payment, Expense, CashbookEntry, InventoryItem,
    InventoryUnitConversion, InventoryReceipt, InventoryBatch,
    InventoryAdjustment, SupplierReturn, SupplierReturnLine,
    SupplierCreditSettlement, StockMovement, InventoryDispense, FollowUp,
    DiagnosticTest, ProcedureRecord, AnesthesiaRecord, AnesthesiaObservation,
    Hospitalization, Attachment, ProfilePhoto, InvoiceStockReturn, InvoiceStockReturnLine,
)
SYNC_ENTITY_TABLES = frozenset(model.__tablename__ for model in SYNC_ENTITY_CLASSES)
_REGISTERED = False


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return str(value)


def _node_for_session(session: Session) -> SyncNode:
    node = session.get(SyncNode, 1)
    configured_name = os.getenv("VETMED_SYNC_NODE_NAME", "Vet med node").strip() or "Vet med node"
    if node is None:
        values = {
            "id": 1,
            "node_uid": str(uuid.uuid4()),
            "node_name": configured_name,
            "created_at": utcnow(),
            "last_seen_at": utcnow(),
        }
        dialect_name = session.get_bind().dialect.name
        if dialect_name == "postgresql":
            statement = pg_insert(SyncNode).values(**values).on_conflict_do_nothing(
                index_elements=[SyncNode.id]
            )
            session.execute(statement)
            node = session.get(SyncNode, 1, populate_existing=True)
        elif dialect_name == "sqlite":
            statement = sqlite_insert(SyncNode).values(**values).on_conflict_do_nothing(
                index_elements=[SyncNode.id]
            )
            session.execute(statement)
            node = session.get(SyncNode, 1, populate_existing=True)
        else:
            node = SyncNode(**values)
            session.add(node)
    elif configured_name != "Vet med node":
        node.node_name = configured_name
    if node is None:
        raise RuntimeError("Could not initialize the Vet med sync-node identity")
    return node


def _capture_before_flush(session: Session, flush_context, instances) -> None:
    if session.info.get("vetmed_sync_capture_disabled"):
        return
    pending = session.info.setdefault("vetmed_sync_pending", {})
    for instance in tuple(session.new) + tuple(session.dirty) + tuple(session.deleted):
        table_name = getattr(type(instance), "__tablename__", None)
        if table_name not in SYNC_ENTITY_TABLES:
            continue
        if instance in session.deleted:
            operation = "delete"
        elif instance in session.new:
            operation = "upsert"
        elif instance in session.dirty and session.is_modified(instance, include_collections=False):
            operation = "upsert"
        else:
            continue
        pending[id(instance)] = (instance, operation)


def _identities_for_pending(
    session: Session,
    pending: dict,
) -> tuple[dict[tuple[str, int], SyncIdentity], list[SyncIdentity]]:
    required: set[tuple[str, int]] = set()
    for instance, _operation in pending.values():
        local_id = getattr(instance, "id", None)
        if local_id is None:
            continue
        entity_type = type(instance).__tablename__
        required.add((entity_type, int(local_id)))
        mapper = sa_inspect(instance).mapper
        for column in mapper.columns:
            value = getattr(instance, column.key, None)
            if value is None:
                continue
            for foreign_key in column.foreign_keys:
                target_table = foreign_key.column.table.name
                if target_table in SYNC_ENTITY_TABLES:
                    required.add((target_table, int(value)))

    # A previous flush in this same transaction may already have queued
    # identities in session.new. Reuse them rather than generating duplicate
    # rows that would collide with uq_sync_identity_local.
    existing: dict[tuple[str, int], SyncIdentity] = {
        (row.entity_type, int(row.local_id)): row
        for row in session.new
        if isinstance(row, SyncIdentity)
    }
    missing = required - existing.keys()
    if missing:
        # PostgreSQL locks existing identity rows in a deterministic order.
        # This serializes concurrent writes to one business entity so revision
        # numbers and the unique outbox entity/revision key cannot race.
        rows = session.scalars(
            select(SyncIdentity)
            .where(tuple_(SyncIdentity.entity_type, SyncIdentity.local_id).in_(sorted(missing)))
            .order_by(SyncIdentity.entity_type, SyncIdentity.local_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        existing.update({
            (row.entity_type, int(row.local_id)): row
            for row in rows
        })

    new_rows: list[SyncIdentity] = []
    for entity_type, local_id in required:
        if (entity_type, local_id) in existing:
            continue
        identity = SyncIdentity(
            entity_type=entity_type,
            local_id=local_id,
            sync_uid=str(uuid.uuid4()),
            revision=0,
        )
        existing[(entity_type, local_id)] = identity
        new_rows.append(identity)
    return existing, new_rows


def _snapshot_entity(
    instance,
    identities: dict[tuple[str, int], SyncIdentity],
) -> dict:
    mapper = sa_inspect(instance).mapper
    fields = {}
    for column in mapper.columns:
        if column.primary_key:
            continue
        value = getattr(instance, column.key, None)
        foreign_key = next(iter(column.foreign_keys), None)
        if foreign_key is not None and value is not None:
            target_table = foreign_key.column.table.name
            if target_table in SYNC_ENTITY_TABLES:
                target = identities[(target_table, int(value))]
                fields[column.key] = {
                    "$ref": target.sync_uid,
                    "entity_type": target_table,
                }
            else:
                fields[column.key] = {
                    "$local_ref": target_table,
                    "local_id": int(value),
                }
        else:
            fields[column.key] = _json_value(value)
    return {
        "source_local_id": int(instance.id),
        "fields": fields,
    }


def _enqueue_after_flush(session: Session, flush_context) -> None:
    if session.info.get("vetmed_sync_capture_disabled"):
        session.info.pop("vetmed_sync_pending", None)
        return
    pending = session.info.pop("vetmed_sync_pending", {})
    if not pending:
        return

    node = _node_for_session(session)
    identities, new_identities = _identities_for_pending(session, pending)
    session.add_all(new_identities)
    now = datetime.now(timezone.utc)

    for instance, operation in pending.values():
        local_id = getattr(instance, "id", None)
        if local_id is None:
            continue
        entity_type = type(instance).__tablename__
        identity = identities[(entity_type, int(local_id))]
        identity.revision = int(identity.revision or 0) + 1
        identity.updated_at = now
        if operation == "delete":
            identity.deleted_at = now
            payload = {"source_local_id": int(local_id)}
            session.add(
                SyncTombstone(
                    entity_type=entity_type,
                    sync_uid=identity.sync_uid,
                    source_node_uid=node.node_uid,
                    revision=identity.revision,
                    deleted_at=now,
                )
            )
        else:
            identity.deleted_at = None
            payload = _snapshot_entity(instance, identities)

        session.add(
            SyncOutbox(
                event_uid=str(uuid.uuid4()),
                source_node_uid=node.node_uid,
                entity_type=entity_type,
                sync_uid=identity.sync_uid,
                revision=identity.revision,
                operation=operation,
                payload=payload,
                occurred_at=now,
            )
        )


def _clear_sync_pending_after_rollback(session: Session, previous_transaction) -> None:
    # before_flush runs even when the underlying SQL flush later fails.
    # Never let those uncommitted objects leak into a subsequent transaction.
    session.info.pop("vetmed_sync_pending", None)


def get_sync_node_for_session(session: Session) -> SyncNode:
    """Return the local sync identity, creating it safely when absent."""
    return _node_for_session(session)


def register_sync_capture() -> None:
    """Enable transactional outbox capture once per process."""
    global _REGISTERED
    if _REGISTERED:
        return
    event.listen(Session, "before_flush", _capture_before_flush)
    event.listen(Session, "after_flush_postexec", _enqueue_after_flush)
    event.listen(Session, "after_soft_rollback", _clear_sync_pending_after_rollback)
    _REGISTERED = True


def rotate_sync_node_identity(session: Session, *, confirmed: bool) -> str:
    """Give a cloned database a distinct node ID before it starts syncing."""
    if not confirmed:
        raise RuntimeError("Node identity rotation requires explicit confirmation")
    node = _node_for_session(session)
    pending_count = session.scalar(
        select(SyncOutbox.id).where(
            SyncOutbox.source_node_uid == node.node_uid,
            SyncOutbox.published_at.is_(None),
        ).limit(1)
    )
    unacked_tombstone = session.scalar(
        select(SyncTombstone.id).where(
            SyncTombstone.source_node_uid == node.node_uid,
            SyncTombstone.acknowledged_at.is_(None),
        ).limit(1)
    )
    if pending_count is not None or unacked_tombstone is not None:
        raise RuntimeError(
            "Cannot rotate this node while unpublished events or unacknowledged deletions remain"
        )
    node.node_uid = str(uuid.uuid4())
    node.created_at = utcnow()
    session.flush()
    return node.node_uid
