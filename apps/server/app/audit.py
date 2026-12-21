from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from .models import AuditEvent, User

_chain_lock = threading.RLock()

_AUDIT_LOCK_INFO_KEY = "_vetmed_audit_chain_lock_held"


@event.listens_for(Session, "after_transaction_end")
def _release_audit_chain_lock(session: Session, transaction) -> None:
    # Hold the process lock until the caller commits or rolls back. Releasing it
    # after flush allowed the next SQLite writer to read the same previous hash.
    if transaction.parent is None and session.info.pop(_AUDIT_LOCK_INFO_KEY, False):
        _chain_lock.release()


def _stable(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=lambda x: format(x, "f") if isinstance(x, Decimal) else x.isoformat() if hasattr(x, "isoformat") else str(x))


def append_audit(
    db: Session,
    *,
    actor: User | None,
    action: str,
    entity_type: str,
    entity_id: str | int | None = None,
    field_name: str | None = None,
    old_value: Any = None,
    new_value: Any = None,
    device_id: str = "unknown",
    ip_address: str = "unknown",
) -> AuditEvent:
    """Append a hash-chained event in the caller's transaction.

    A PostgreSQL advisory transaction lock serializes writers. SQLite is supported
    only for a single-process developer/test database.
    """
    if not db.info.get(_AUDIT_LOCK_INFO_KEY):
        _chain_lock.acquire()
        db.info[_AUDIT_LOCK_INFO_KEY] = True
    bind = db.get_bind()
    if bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(812734891)"))
    elif bind.dialect.name == "sqlite":
        connection = db.connection()
        proxied = connection.connection
        dbapi_connection = getattr(proxied, "driver_connection", proxied)
        # SELECT-only transactions may not yet hold SQLite's writer reservation.
        # Begin immediately so no second writer can read the old chain head.
        if not dbapi_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
    previous = db.scalar(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1))
    prev_hash = previous.event_hash if previous else "0" * 64
    occurred = datetime.now(timezone.utc)
    payload = {
        "actor_user_id": actor.id if actor else None,
        "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id is not None else None,
        "field_name": field_name,
        "old_value": _stable(old_value),
        "new_value": _stable(new_value),
        "device_id": (device_id or "unknown")[:120],
        "ip_address": (ip_address or "unknown")[:64],
        "occurred_at": occurred.isoformat(timespec="microseconds"),
        "previous_hash": prev_hash,
    }
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    row = AuditEvent(
        actor_user_id=payload["actor_user_id"], action=action, entity_type=entity_type,
        entity_id=payload["entity_id"], field_name=field_name,
        old_value=payload["old_value"], new_value=payload["new_value"],
        device_id=payload["device_id"], ip_address=payload["ip_address"],
        occurred_at=occurred, previous_hash=prev_hash, event_hash=digest,
        event_uuid=__import__("uuid").uuid4().__str__(),
    )
    db.add(row)
    db.flush()
    return row


def verify_audit_chain(db: Session) -> tuple[bool, int | None]:
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.asc())).all()
    previous = "0" * 64
    for row in rows:
        timestamp = row.occurred_at
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        payload = {
            "actor_user_id": row.actor_user_id,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "field_name": row.field_name,
            "old_value": row.old_value,
            "new_value": row.new_value,
            "device_id": row.device_id,
            "ip_address": row.ip_address,
            "occurred_at": timestamp.isoformat(timespec="microseconds"),
            "previous_hash": previous,
        }
        expected = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if row.previous_hash != previous or row.event_hash != expected:
            return False, row.id
        previous = row.event_hash
    return True, None
