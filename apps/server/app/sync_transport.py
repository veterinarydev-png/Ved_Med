from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from sqlalchemy import and_, select, update

from .models import SyncCursor, SyncOutbox, SyncPeer, SyncTombstone, utcnow
from .sync import get_sync_node_for_session
from .sync_credentials import (
    SyncCredentialInvalid,
    SyncCredentialKeyUnavailable,
    decrypt_outbound_token,
    normalize_remote_base_url,
)

logger = logging.getLogger("vetmed.sync.transport")

MAX_EVENTS_PER_BATCH = 100
MAX_BATCH_BYTES = 6 * 1024 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
HTTP_TIMEOUT_SECONDS = 10
POLL_INTERVAL_SECONDS = 15


class TransportError(RuntimeError):
    """A safe, non-secret transport failure suitable for manager-visible status."""


@dataclass(frozen=True)
class Delivery:
    peer_node_uid: str
    node_uid: str
    remote_base_url: str
    encrypted_token: str
    token: str
    events: list[dict]
    last_event_id: int


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward a peer bearer token to a redirected origin.
        return None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _retry_delay_seconds(failure_count: int) -> int:
    return min(300, 5 * (2 ** min(max(failure_count - 1, 0), 6)))


def _event_wire(row: SyncOutbox) -> dict:
    occurred_at = _aware(row.occurred_at)
    return {
        "source_event_id": int(row.id),
        "event_uid": row.event_uid,
        "source_node_uid": row.source_node_uid,
        "entity_type": row.entity_type,
        "sync_uid": row.sync_uid,
        "revision": int(row.revision),
        "operation": row.operation,
        "payload": row.payload,
        "occurred_at": occurred_at.isoformat(),
    }


def _payload_body(events: list[dict]) -> bytes:
    return json.dumps(
        {"events": events},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _prepare_delivery(session_factory, peer_node_uid: str, app_env: str):
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        peer = db.scalar(
            select(SyncPeer)
            .where(SyncPeer.peer_node_uid == peer_node_uid)
            .with_for_update()
        )
        if not peer or not peer.is_active or not peer.transport_enabled or not peer.allow_pull:
            return "skipped", None
        if not peer.remote_base_url or not peer.outbound_token_ciphertext:
            raise TransportError("outbound connection settings are incomplete")

        last_attempt = _aware(peer.transport_last_attempt_at)
        failures = int(peer.transport_failure_count or 0)
        if failures and last_attempt is not None:
            due_at = last_attempt + timedelta(seconds=_retry_delay_seconds(failures))
            if now < due_at:
                return "backoff", None

        try:
            remote_base_url = normalize_remote_base_url(peer.remote_base_url, app_env=app_env)
            token = decrypt_outbound_token(peer.outbound_token_ciphertext)
        except (SyncCredentialKeyUnavailable, SyncCredentialInvalid) as exc:
            raise TransportError("outbound credential configuration is unavailable or invalid") from exc

        node = get_sync_node_for_session(db)
        cursor = db.scalar(
            select(SyncCursor)
            .where(
                SyncCursor.peer_node_uid == peer_node_uid,
                SyncCursor.direction == "push",
            )
            .with_for_update()
        )
        if cursor is None:
            cursor = SyncCursor(
                peer_node_uid=peer_node_uid,
                direction="push",
                last_event_id=0,
                last_offered_event_id=0,
                updated_at=utcnow(),
            )
            db.add(cursor)
            db.flush()

        rows = db.scalars(
            select(SyncOutbox)
            .where(
                SyncOutbox.source_node_uid == node.node_uid,
                SyncOutbox.id > cursor.last_event_id,
            )
            .order_by(SyncOutbox.id)
            .limit(MAX_EVENTS_PER_BATCH)
        ).all()
        if not rows:
            db.commit()
            return "no_pending", None

        events: list[dict] = []
        for row in rows:
            candidate = events + [_event_wire(row)]
            if len(_payload_body(candidate)) > MAX_BATCH_BYTES:
                if not events:
                    raise TransportError("a single queued event exceeds the safe transport batch limit")
                break
            events = candidate

        last_event_id = int(events[-1]["source_event_id"])
        cursor.last_offered_event_id = max(int(cursor.last_offered_event_id or 0), last_event_id)
        cursor.updated_at = now
        peer.transport_last_attempt_at = now
        db.commit()

        return "ready", Delivery(
            peer_node_uid=peer_node_uid,
            node_uid=node.node_uid,
            remote_base_url=remote_base_url,
            encrypted_token=peer.outbound_token_ciphertext,
            token=token,
            events=events,
            last_event_id=last_event_id,
        )


def _post_events(delivery: Delivery) -> dict:
    body = _payload_body(delivery.events)
    if len(body) > MAX_BATCH_BYTES:
        raise TransportError("outbound sync batch exceeded the safe size limit")

    request = Request(
        delivery.remote_base_url + "/api/sync/v1/inbox",
        data=body,
        headers={
            "Authorization": "Bearer " + delivery.token,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-VetMed-Sync-Node": delivery.node_uid,
            "User-Agent": "VetMed-Sync/1.0",
        },
        method="POST",
    )
    # Bypass system proxies and redirects. Keep the bearer token on the
    # explicitly configured peer origin. Default TLS validation stays enabled.
    opener = build_opener(_NoRedirect(), ProxyHandler({}))
    try:
        response = opener.open(request, timeout=HTTP_TIMEOUT_SECONDS)
        with response:
            if not 200 <= response.status < 300:
                raise TransportError(f"remote API returned HTTP {response.status}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise TransportError("remote redirect was blocked to protect the peer credential") from None
        raise TransportError(f"remote API returned HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError):
        raise TransportError("remote server could not be reached; retry scheduled") from None

    if len(raw) > MAX_RESPONSE_BYTES:
        raise TransportError("remote acknowledgement exceeded the response size limit")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TransportError("remote server returned an invalid acknowledgement") from None
    if not isinstance(payload, dict):
        raise TransportError("remote server returned an invalid acknowledgement")

    accepted = payload.get("accepted")
    duplicates = payload.get("duplicates")
    conflicts = payload.get("conflicts", 0)
    if (
        not isinstance(accepted, int) or isinstance(accepted, bool)
        or not isinstance(duplicates, int) or isinstance(duplicates, bool)
        or not isinstance(conflicts, int) or isinstance(conflicts, bool)
        or accepted < 0 or duplicates < 0 or conflicts != 0
        or accepted + duplicates != len(delivery.events)
        or payload.get("status") != "staged_not_applied"
    ):
        raise TransportError("remote server did not confirm the complete batch as safely staged")
    return payload


def _refresh_delivery_markers(db, node_uid: str) -> None:
    """Mark delivery complete only after every active pull-capable peer acknowledges."""
    db.flush()
    peer_cursors = db.execute(
        select(SyncPeer.peer_node_uid, SyncCursor.last_event_id)
        .outerjoin(
            SyncCursor,
            and_(
                SyncCursor.peer_node_uid == SyncPeer.peer_node_uid,
                SyncCursor.direction == "push",
            ),
        )
        .where(
            SyncPeer.is_active.is_(True),
            SyncPeer.allow_pull.is_(True),
        )
    ).all()
    if not peer_cursors:
        return
    acknowledged_through = min(int(last_event_id or 0) for _peer_uid, last_event_id in peer_cursors)
    if acknowledged_through <= 0:
        return

    now = utcnow()
    db.execute(
        update(SyncOutbox)
        .where(
            SyncOutbox.source_node_uid == node_uid,
            SyncOutbox.id <= acknowledged_through,
            SyncOutbox.published_at.is_(None),
        )
        .values(published_at=now)
    )
    acknowledged_tombstones = (
        select(SyncTombstone.id)
        .join(
            SyncOutbox,
            and_(
                SyncOutbox.source_node_uid == SyncTombstone.source_node_uid,
                SyncOutbox.entity_type == SyncTombstone.entity_type,
                SyncOutbox.sync_uid == SyncTombstone.sync_uid,
                SyncOutbox.revision == SyncTombstone.revision,
            ),
        )
        .where(
            SyncOutbox.source_node_uid == node_uid,
            SyncOutbox.id <= acknowledged_through,
            SyncOutbox.operation == "delete",
        )
    )
    db.execute(
        update(SyncTombstone)
        .where(
            SyncTombstone.id.in_(acknowledged_tombstones),
            SyncTombstone.acknowledged_at.is_(None),
        )
        .values(acknowledged_at=now)
    )


def _record_failure(session_factory, peer_node_uid: str, message: str) -> None:
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        peer = db.scalar(
            select(SyncPeer)
            .where(SyncPeer.peer_node_uid == peer_node_uid)
            .with_for_update()
        )
        if not peer or not peer.transport_enabled:
            return
        peer.transport_failure_count = int(peer.transport_failure_count or 0) + 1
        peer.transport_last_attempt_at = now
        peer.transport_last_error = message[:300]
        db.commit()


def _record_success(session_factory, delivery: Delivery) -> str:
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        peer = db.scalar(
            select(SyncPeer)
            .where(SyncPeer.peer_node_uid == delivery.peer_node_uid)
            .with_for_update()
        )
        if (
            not peer or not peer.is_active or not peer.transport_enabled
            or peer.remote_base_url != delivery.remote_base_url
            or peer.outbound_token_ciphertext != delivery.encrypted_token
        ):
            return "superseded"

        cursor = db.scalar(
            select(SyncCursor)
            .where(
                SyncCursor.peer_node_uid == delivery.peer_node_uid,
                SyncCursor.direction == "push",
            )
            .with_for_update()
        )
        if cursor is None:
            raise TransportError("local delivery checkpoint disappeared")

        cursor.last_offered_event_id = max(int(cursor.last_offered_event_id or 0), delivery.last_event_id)
        cursor.last_event_id = max(int(cursor.last_event_id or 0), delivery.last_event_id)
        cursor.updated_at = now
        peer.transport_last_success_at = now
        peer.transport_failure_count = 0
        peer.transport_last_error = None
        _refresh_delivery_markers(db, delivery.node_uid)
        db.commit()
    return "sent"


def process_peer_once(session_factory, peer_node_uid: str, *, app_env: str = "production") -> str:
    """Send at most one bounded outbox batch to one explicitly enabled peer."""
    try:
        state, delivery = _prepare_delivery(session_factory, peer_node_uid, app_env)
        if state != "ready" or delivery is None:
            return state
        _post_events(delivery)
        return _record_success(session_factory, delivery)
    except TransportError as exc:
        _record_failure(session_factory, peer_node_uid, str(exc))
        return "failed"
    except Exception:
        logger.exception("Unexpected sync transport worker failure for peer %s", peer_node_uid)
        _record_failure(session_factory, peer_node_uid, "unexpected internal transport error")
        return "failed"


def run_transport_cycle(session_factory, *, app_env: str = "production") -> dict[str, int]:
    with session_factory() as db:
        peer_uids = db.scalars(
            select(SyncPeer.peer_node_uid).where(
                SyncPeer.is_active.is_(True),
                SyncPeer.transport_enabled.is_(True),
                SyncPeer.allow_pull.is_(True),
            )
        ).all()

    counts = {"sent": 0, "failed": 0, "backoff": 0, "no_pending": 0, "skipped": 0, "superseded": 0}
    for peer_uid in peer_uids:
        result = process_peer_once(session_factory, peer_uid, app_env=app_env)
        counts[result] = counts.get(result, 0) + 1
    return counts


async def sync_transport_loop(session_factory, stop_event: asyncio.Event, *, app_env: str = "production") -> None:
    """Run the transport worker until FastAPI asks it to stop."""
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(run_transport_cycle, session_factory, app_env=app_env)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Sync transport cycle failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=POLL_INTERVAL_SECONDS)
        except asyncio.TimeoutError:
            continue
