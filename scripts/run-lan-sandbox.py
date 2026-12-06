from __future__ import annotations

"""Three-node LAN integration sandbox for Vet med.

Starts three independent FastAPI processes, each backed by its own PostgreSQL
service. It verifies authenticated peer pairing, network transport, inbox
idempotency, per-peer acknowledgements, node restart persistence and recovery
after a simulated network partition. Inbound records remain staged by design.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = ROOT / "apps" / "server"
PASSWORD = "Sandbox-Only-Password-2026!"
BOOTSTRAP_ORIGIN = "tauri://localhost"


@dataclass
class Node:
    name: str
    port: int
    database_url: str
    data_dir: Path
    log_path: Path
    process: subprocess.Popen | None = None
    log_handle: object | None = None
    admin_token: str | None = None
    node_uid: str | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def call_api(
    node: Node,
    path: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    bearer: str | None = None,
    peer_uid: str | None = None,
    origin: str | None = None,
    timeout: float = 8,
) -> tuple[int, dict | list | str]:
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    if peer_uid:
        headers["X-VetMed-Sync-Node"] = peer_uid
    if origin:
        headers["Origin"] = origin
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        node.base_url + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8")
            return response.status, json.loads(payload) if payload else {}
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            parsed = payload
        return exc.code, parsed


def start_node(node: Node) -> None:
    node.data_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(SERVER_DIR),
            "VETMED_ENV": "development",
            "VETMED_DATABASE_URL": node.database_url,
            "VETMED_DATA_DIR": str(node.data_dir),
            "VETMED_SYNC_NODE_NAME": node.name,
            "VETMED_BACKUP_STORAGE_BACKEND": "disabled",
            "VETMED_BOOTSTRAP_TOKEN": "",
        }
    )
    node.log_handle = node.log_path.open("w", encoding="utf-8")
    node.process = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "0.0.0.0", "--port", str(node.port), "--log-level", "warning",
        ],
        cwd=SERVER_DIR,
        env=env,
        stdout=node.log_handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    wait_ready(node)


def stop_node(node: Node) -> None:
    if node.process and node.process.poll() is None:
        node.process.terminate()
        try:
            node.process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            node.process.kill()
            node.process.wait(timeout=5)
    if node.log_handle:
        node.log_handle.close()
        node.log_handle = None


def wait_ready(node: Node, timeout_seconds: int = 90) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error = "not contacted"
    while time.monotonic() < deadline:
        if node.process and node.process.poll() is not None:
            break
        try:
            status, payload = call_api(node, "/health/ready", timeout=2)
            if status == 200 and isinstance(payload, dict) and payload.get("status") == "ready":
                return
            last_error = f"HTTP {status}: {payload}"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(1)
    log_tail = ""
    try:
        log_tail = node.log_path.read_text(encoding="utf-8", errors="replace")[-6000:]
    except OSError:
        pass
    raise RuntimeError(f"{node.name} did not become ready: {last_error}\n{log_tail}")


def bootstrap_and_login(node: Node) -> None:
    status, payload = call_api(
        node,
        "/api/bootstrap",
        method="POST",
        body={
            "token": "",
            "username": "admin",
            "full_name": f"{node.name} Administrator",
            "password": PASSWORD,
        },
        origin=BOOTSTRAP_ORIGIN,
    )
    assert status == 200, f"{node.name} bootstrap: {status} {payload}"
    login_node(node)


def login_node(node: Node) -> None:
    status, payload = call_api(
        node,
        "/api/auth/login",
        method="POST",
        body={"username": "admin", "password": PASSWORD, "device_id": f"CI-{node.name}"},
    )
    assert status == 200, f"{node.name} login: {status} {payload}"
    node.admin_token = payload["access_token"]
    status, payload = call_api(node, "/api/sync/peers", bearer=node.admin_token)
    assert status == 200, f"{node.name} identity: {status} {payload}"
    if node.node_uid is None:
        node.node_uid = payload["node_uid"]
    else:
        assert node.node_uid == payload["node_uid"], "Node identity changed after process restart"


def register_peer(local: Node, remote: Node) -> str:
    status, payload = call_api(
        local,
        "/api/sync/peers",
        method="POST",
        bearer=local.admin_token,
        body={
            "peer_node_uid": remote.node_uid,
            "display_name": remote.name,
            "allow_push": True,
            "allow_pull": True,
        },
    )
    assert status == 200, f"{local.name} pairing {remote.name}: {status} {payload}"
    return payload["token"]


def create_owner(node: Node) -> int:
    status, payload = call_api(
        node,
        "/api/owners",
        method="POST",
        bearer=node.admin_token,
        body={
            "full_name": "LAN Sandbox Owner",
            "phone": "+201000000901",
            "email": "sandbox-owner@example.invalid",
            "address": "Synthetic test record",
        },
    )
    assert status == 200, f"owner create on {node.name}: {status} {payload}"
    return int(payload["id"])


def export_events(source: Node, peer_uid: str, source_peer_token: str) -> dict:
    status, payload = call_api(
        source, "/api/sync/v1/outbox",
        bearer=source_peer_token, peer_uid=peer_uid,
    )
    assert status == 200, f"{source.name} outbox: {status} {payload}"
    return payload


def push_events(destination: Node, source_uid: str, destination_peer_token: str, events: list[dict]) -> dict:
    if not events:
        raise AssertionError("Sandbox expected at least one exported event")
    status, payload = call_api(
        destination,
        "/api/sync/v1/inbox",
        method="POST",
        bearer=destination_peer_token,
        peer_uid=source_uid,
        body={"events": events},
    )
    assert status == 200, f"{destination.name} inbox: {status} {payload}"
    return payload


def acknowledge(source: Node, peer_uid: str, token: str, last_event_id: int) -> None:
    status, payload = call_api(
        source,
        "/api/sync/v1/ack",
        method="POST",
        bearer=token,
        peer_uid=peer_uid,
        body={"last_event_id": last_event_id},
    )
    assert status == 200, f"{source.name} acknowledgement: {status} {payload}"


def main() -> int:
    db_urls = [
        os.environ.get("VETMED_LAN_DB_URL_A", ""),
        os.environ.get("VETMED_LAN_DB_URL_B", ""),
        os.environ.get("VETMED_LAN_DB_URL_C", ""),
    ]
    if not all(db_urls):
        raise RuntimeError("Set VETMED_LAN_DB_URL_A, _B and _C to three independent PostgreSQL databases")

    work_dir = Path(tempfile.mkdtemp(prefix="vetmed-lan-sandbox-"))
    nodes = [
        Node("LAN-Server-A", 8765, db_urls[0], work_dir / "a", work_dir / "a.log"),
        Node("LAN-Client-B", 8766, db_urls[1], work_dir / "b", work_dir / "b.log"),
        Node("LAN-Client-C", 8767, db_urls[2], work_dir / "c", work_dir / "c.log"),
    ]
    a, b, c = nodes
    try:
        for node in nodes:
            start_node(node)
            bootstrap_and_login(node)
            print(f"[PASS] {node.name}: independent API process and PostgreSQL database ready")

        assert len({node.node_uid for node in nodes}) == 3, "Node UUIDs must be unique"
        print("[PASS] Three isolated node identities were created")

        a_to_b = register_peer(a, b)
        b_to_a = register_peer(b, a)
        a_to_c = register_peer(a, c)
        c_to_a = register_peer(c, a)
        print("[PASS] Mutual pairing established with one-time peer credentials")

        create_owner(a)
        first_batch_b = export_events(a, b.node_uid, a_to_b)
        assert any(
            item["entity_type"] == "owners"
            and item["payload"]["fields"]["full_name"] == "LAN Sandbox Owner"
            for item in first_batch_b["events"]
        ), "The expected owner event was not present in A's outbox"

        # Keep C offline while B receives and acknowledges the first batch.
        stop_node(c)
        try:
            call_api(c, "/health/ready", timeout=1)
            raise AssertionError("Client C should be unreachable while stopped")
        except (OSError, urllib.error.URLError, TimeoutError):
            pass
        print("[PASS] Network partition: Client C became unreachable without affecting A or B")

        received_b = push_events(b, a.node_uid, b_to_a, first_batch_b["events"])
        assert received_b["accepted"] == len(first_batch_b["events"])
        acknowledge(a, b.node_uid, a_to_b, first_batch_b["next_after_event_id"])

        status, a_status = call_api(a, "/api/sync/status", bearer=a.admin_token)
        assert status == 200 and a_status["outbox_pending"] >= 1, (
            "Outbox must remain pending until every active pull peer acknowledges"
        )
        print("[PASS] A kept delivery pending while the second active peer was offline")

        start_node(c)
        status, c_identity = call_api(c, "/api/sync/peers", bearer=c.admin_token)
        assert status == 200 and c_identity["node_uid"] == c.node_uid
        print("[PASS] Client C restarted with its database identity preserved")

        first_batch_c = export_events(a, c.node_uid, a_to_c)
        received_c = push_events(c, a.node_uid, c_to_a, first_batch_c["events"])
        assert received_c["accepted"] == len(first_batch_c["events"])
        acknowledge(a, c.node_uid, a_to_c, first_batch_c["next_after_event_id"])

        duplicate_b = push_events(b, a.node_uid, b_to_a, first_batch_b["events"])
        assert duplicate_b["accepted"] == 0
        assert duplicate_b["duplicates"] == len(first_batch_b["events"])
        print("[PASS] Inbox idempotency: duplicate delivery created no duplicate rows")

        tampered = json.loads(json.dumps(first_batch_b["events"][0]))
        tampered["payload"]["fields"]["full_name"] = "Tampered LAN payload"
        status, tamper_result = call_api(
            b,
            "/api/sync/v1/inbox",
            method="POST",
            bearer=b_to_a,
            peer_uid=a.node_uid,
            body={"events": [tampered]},
        )
        assert status == 409, f"Tampered duplicate should return 409, got {status}: {tamper_result}"
        print("[PASS] Inbox integrity: altered duplicate event was rejected")

        status, final_a_status = call_api(a, "/api/sync/status", bearer=a.admin_token)
        assert status == 200
        assert final_a_status["outbox_pending"] == 0
        assert final_a_status["outbox_published"] >= len(first_batch_b["events"])
        print("[PASS] Delivery marker completed only after both peer acknowledgements")

        stop_node(b)
        start_node(b)
        login_node(b)
        status, b_status = call_api(b, "/api/sync/status", bearer=b.admin_token)
        assert status == 200
        assert b_status["inbox_counts"]["received"] == len(first_batch_b["events"])
        print("[PASS] Client B restart preserved its staged inbox in PostgreSQL")

        status, denied = call_api(
            a, "/api/sync/v1/outbox", bearer=a_to_b, peer_uid=c.node_uid
        )
        assert status == 401, f"Wrong peer identity should be denied, got {status}: {denied}"
        print("[PASS] Peer authentication rejected a token/identity mismatch")

        print(
            "[PASS] LAN sandbox: 3 API processes, 3 PostgreSQL databases, "
            "2 clients, outage/recovery, duplicate/tamper, restart and multi-peer ACK"
        )
        print(
            "[INFO] Inbox state remains staged_not_applied. This verifies network "
            "transport and durability, not clinical-record application."
        )
        return 0
    finally:
        for node in reversed(nodes):
            stop_node(node)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        raise
