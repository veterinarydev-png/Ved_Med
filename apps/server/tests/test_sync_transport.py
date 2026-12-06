from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import SyncCursor, SyncNode, SyncOutbox, SyncPeer
from app.sync_credentials import encrypt_outbound_token
from app.sync_transport import process_peer_once


class _Handler(BaseHTTPRequestHandler):
    calls = []
    response_status = 200
    redirect_target = None

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(size)
        self.__class__.calls.append({
            "path": self.path,
            "authorization": self.headers.get("Authorization"),
            "node": self.headers.get("X-VetMed-Sync-Node"),
            "payload": json.loads(body.decode("utf-8")),
        })
        if self.__class__.redirect_target:
            self.send_response(302)
            self.send_header("Location", self.__class__.redirect_target)
            self.end_headers()
            return
        if self.__class__.response_status != 200:
            self.send_response(self.__class__.response_status)
            self.end_headers()
            return
        count = len(self.__class__.calls[-1]["payload"]["events"])
        response = json.dumps({
            "accepted": count,
            "duplicates": 0,
            "conflicts": 0,
            "status": "staged_not_applied",
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, *args):
        return


def _server():
    _Handler.calls = []
    _Handler.response_status = 200
    _Handler.redirect_target = None
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _database(tmp_path, monkeypatch, *, transport_enabled=True, remote_status=200):
    monkeypatch.setenv("VETMED_SYNC_CREDENTIAL_KEY", Fernet.generate_key().decode("ascii"))
    engine = create_engine(f"sqlite:///{tmp_path / 'transport.db'}", future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    server, thread = _server()
    _Handler.response_status = remote_status

    local_uid = str(uuid.uuid4())
    remote_uid = str(uuid.uuid4())
    token = "remote-issued-token-" + ("t" * 48)
    with factory() as db:
        db.add(SyncNode(id=1, node_uid=local_uid, node_name="Test Local"))
        db.add(SyncPeer(
            peer_node_uid=remote_uid,
            display_name="Remote Test",
            token_hash="a" * 64,
            allow_push=True,
            allow_pull=True,
            is_active=True,
            remote_base_url=f"http://127.0.0.1:{server.server_port}",
            outbound_token_ciphertext=encrypt_outbound_token(token),
            transport_enabled=transport_enabled,
        ))
        db.add(SyncOutbox(
            id=1,
            event_uid=str(uuid.uuid4()),
            source_node_uid=local_uid,
            entity_type="owners",
            sync_uid=str(uuid.uuid4()),
            revision=1,
            operation="upsert",
            payload={
                "source_local_id": 1,
                "fields": {
                    "owner_code": "OWN-SYNC-TEST",
                    "full_name": "Synthetic Test Owner",
                    "phone": "+201000000000",
                    "email": None,
                    "address": "Synthetic data",
                    "notes": None,
                    "archived": False,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            },
            occurred_at=datetime.now(timezone.utc),
        ))
        db.commit()
    return engine, factory, server, thread, local_uid, remote_uid, token


def _dispose(engine, server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)
    engine.dispose()


def test_enabled_peer_sends_events_and_advances_only_after_staged_ack(tmp_path, monkeypatch):
    engine, factory, server, thread, local_uid, remote_uid, token = _database(tmp_path, monkeypatch)
    try:
        assert process_peer_once(factory, remote_uid, app_env="development") == "sent"
        assert len(_Handler.calls) == 1
        sent = _Handler.calls[0]
        assert sent["path"] == "/api/sync/v1/inbox"
        assert sent["authorization"] == f"Bearer {token}"
        assert sent["node"] == local_uid
        assert sent["payload"]["events"][0]["source_node_uid"] == local_uid

        with factory() as db:
            cursor = db.scalar(select(SyncCursor).where(
                SyncCursor.peer_node_uid == remote_uid,
                SyncCursor.direction == "push",
            ))
            peer = db.scalar(select(SyncPeer).where(SyncPeer.peer_node_uid == remote_uid))
            outbox = db.scalar(select(SyncOutbox))
            assert cursor.last_event_id == 1
            assert cursor.last_offered_event_id == 1
            assert peer.transport_last_success_at is not None
            assert peer.transport_failure_count == 0
            assert peer.transport_last_error is None
            assert outbox.published_at is not None
            assert token not in peer.outbound_token_ciphertext
    finally:
        _dispose(engine, server, thread)


def test_failed_remote_request_keeps_cursor_pending_and_uses_backoff(tmp_path, monkeypatch):
    engine, factory, server, thread, local_uid, remote_uid, token = _database(
        tmp_path, monkeypatch, remote_status=503,
    )
    try:
        assert process_peer_once(factory, remote_uid, app_env="development") == "failed"
        assert process_peer_once(factory, remote_uid, app_env="development") == "backoff"
        assert len(_Handler.calls) == 1
        with factory() as db:
            cursor = db.scalar(select(SyncCursor).where(
                SyncCursor.peer_node_uid == remote_uid,
                SyncCursor.direction == "push",
            ))
            peer = db.scalar(select(SyncPeer).where(SyncPeer.peer_node_uid == remote_uid))
            outbox = db.scalar(select(SyncOutbox))
            assert cursor.last_event_id == 0
            assert cursor.last_offered_event_id == 1
            assert peer.transport_failure_count == 1
            assert peer.transport_last_error == "remote API returned HTTP 503"
            assert outbox.published_at is None
    finally:
        _dispose(engine, server, thread)


def test_disabled_peer_never_sends_even_when_connection_is_configured(tmp_path, monkeypatch):
    engine, factory, server, thread, local_uid, remote_uid, token = _database(
        tmp_path, monkeypatch, transport_enabled=False,
    )
    try:
        assert process_peer_once(factory, remote_uid, app_env="development") == "skipped"
        assert _Handler.calls == []
        with factory() as db:
            cursor = db.scalar(select(SyncCursor).where(
                SyncCursor.peer_node_uid == remote_uid,
                SyncCursor.direction == "push",
            ))
            assert cursor is None
    finally:
        _dispose(engine, server, thread)


def test_transport_blocks_redirect_and_leaves_cursor_pending(tmp_path, monkeypatch):
    engine, factory, server, thread, local_uid, remote_uid, token = _database(tmp_path, monkeypatch)
    try:
        _Handler.redirect_target = "http://127.0.0.1:1/steal"
        assert process_peer_once(factory, remote_uid, app_env="development") == "failed"
        assert len(_Handler.calls) == 1
        with factory() as db:
            cursor = db.scalar(select(SyncCursor).where(
                SyncCursor.peer_node_uid == remote_uid,
                SyncCursor.direction == "push",
            ))
            assert cursor.last_event_id == 0
    finally:
        _dispose(engine, server, thread)
