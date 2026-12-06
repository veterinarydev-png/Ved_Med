from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

SERVER_ROOT = Path(__file__).resolve().parents[1]


def _config(database_url: str) -> Config:
    cfg = Config(str(SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(SERVER_ROOT))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def test_0015_sync_foundation_backfills_stable_ids_without_creating_outbox_events(
    tmp_path, monkeypatch
):
    from app import config as app_config

    database_url = f"sqlite:///{tmp_path / 'sync-migration.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _config(database_url)
    command.upgrade(cfg, "0014_invoice_inventory_posting")

    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO owners (owner_code, full_name, phone, archived, created_at) "
                    "VALUES ('OWN-LEGACY-1', 'Legacy Owner', '+201000000010', 0, CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO pets (pet_code, owner_id, name, species, medical_history, archived, created_at) "
                    "VALUES ('PET-LEGACY-1', 1, 'Legacy Pet', 'Cat', '{}', 0, CURRENT_TIMESTAMP)"
                )
            )

        command.upgrade(cfg, "head")
        inspector = inspect(engine)
        expected = {
            "sync_nodes", "sync_identities", "sync_outbox", "sync_inbox",
            "sync_cursors", "sync_conflicts", "sync_tombstones",
        }
        assert expected <= set(inspector.get_table_names())
        with engine.connect() as connection:
            identities = connection.execute(
                text(
                    "SELECT entity_type, local_id, sync_uid, revision "
                    "FROM sync_identities ORDER BY entity_type, local_id"
                )
            ).all()
            outbox_count = connection.execute(text("SELECT COUNT(*) FROM sync_outbox")).scalar_one()
            nodes = connection.execute(text("SELECT id, node_uid FROM sync_nodes")).all()
        mapping = {(row[0], row[1]): row[2] for row in identities}
        assert ("owners", 1) in mapping
        assert ("pets", 1) in mapping
        assert mapping[("owners", 1)] != mapping[("pets", 1)]
        assert all(row[3] == 0 for row in identities)
        assert outbox_count == 0
        assert len(nodes) == 1 and nodes[0][0] == 1 and nodes[0][1]
    finally:
        engine.dispose()


def test_0016_sync_peer_transport_adds_peer_tokens_and_inbox_payload_columns(
    tmp_path, monkeypatch
):
    from app import config as app_config

    database_url = f"sqlite:///{tmp_path / 'sync-peer-migration.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _config(database_url)
    command.upgrade(cfg, "0015_sync_foundation")
    command.upgrade(cfg, "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert inspector.has_table("sync_peers")
        inbox_columns = {item["name"] for item in inspector.get_columns("sync_inbox")}
        assert {"source_event_id", "payload"} <= inbox_columns
        peer_columns = {item["name"] for item in inspector.get_columns("sync_peers")}
        assert {
            "peer_node_uid", "display_name", "token_hash",
            "allow_push", "allow_pull", "is_active",
        } <= peer_columns
        assert "uq_sync_inbox_source_event_id" in {
            item["name"] for item in inspector.get_indexes("sync_inbox")
        }
        cursor_columns = {item["name"] for item in inspector.get_columns("sync_cursors")}
        assert "last_offered_event_id" in cursor_columns
    finally:
        engine.dispose()


def test_0017_sync_transport_integrity_adds_offer_and_payload_hash_columns(
    tmp_path, monkeypatch
):
    from app import config as app_config

    database_url = f"sqlite:///{tmp_path / 'sync-integrity-migration.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _config(database_url)
    command.upgrade(cfg, "0016_sync_peer_transport")
    command.upgrade(cfg, "head")

    engine = create_engine(database_url)
    try:
        cursor_columns = {item["name"] for item in inspect(engine).get_columns("sync_cursors")}
        inbox_columns = {item["name"] for item in inspect(engine).get_columns("sync_inbox")}
        assert "last_offered_event_id" in cursor_columns
        assert "payload_sha256" in inbox_columns
    finally:
        engine.dispose()
