from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Owner, Pet, SyncIdentity, SyncNode, SyncOutbox, SyncTombstone
from app.sync import register_sync_capture


def _database(tmp_path):
    register_sync_capture()
    engine = create_engine(f"sqlite:///{tmp_path / 'sync.db'}", future=True)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def test_sync_outbox_captures_create_update_delete_and_stable_foreign_keys(tmp_path):
    engine, factory = _database(tmp_path)
    try:
        with factory() as db:
            owner = Owner(
                owner_code="OWN-SYNC-001",
                full_name="Sync Owner",
                phone="+201000000001",
            )
            db.add(owner)
            db.commit()
            owner_id = owner.id

            pet = Pet(
                pet_code="PET-SYNC-001",
                owner_id=owner_id,
                name="Before",
                species="Dog",
            )
            db.add(pet)
            db.commit()
            pet_id = pet.id

            identity_rows = db.scalars(
                select(SyncIdentity).order_by(SyncIdentity.entity_type, SyncIdentity.local_id)
            ).all()
            identities = {(row.entity_type, row.local_id): row for row in identity_rows}
            owner_identity = identities[("owners", owner_id)]
            pet_identity = identities[("pets", pet_id)]
            assert owner_identity.sync_uid
            assert pet_identity.sync_uid
            assert pet_identity.revision == 1

            create_event = db.scalar(
                select(SyncOutbox).where(
                    SyncOutbox.entity_type == "pets",
                    SyncOutbox.sync_uid == pet_identity.sync_uid,
                )
            )
            assert create_event.operation == "upsert"
            assert create_event.payload["source_local_id"] == pet_id
            assert create_event.payload["fields"]["owner_id"] == {
                "$ref": owner_identity.sync_uid,
                "entity_type": "owners",
            }

            pet.name = "After"
            db.commit()
            assert pet_identity.revision == 2
            update_event = db.scalar(
                select(SyncOutbox).where(
                    SyncOutbox.sync_uid == pet_identity.sync_uid,
                    SyncOutbox.revision == 2,
                )
            )
            assert update_event.payload["fields"]["name"] == "After"

            db.delete(pet)
            db.commit()
            assert pet_identity.revision == 3
            tombstone = db.scalar(
                select(SyncTombstone).where(
                    SyncTombstone.sync_uid == pet_identity.sync_uid,
                    SyncTombstone.revision == 3,
                )
            )
            assert tombstone is not None
            assert db.scalar(
                select(SyncOutbox).where(
                    SyncOutbox.sync_uid == pet_identity.sync_uid,
                    SyncOutbox.revision == 3,
                )
            ).operation == "delete"

            node = db.get(SyncNode, 1)
            assert node is not None and node.node_uid
            assert {row.source_node_uid for row in db.scalars(select(SyncOutbox)).all()} == {node.node_uid}
    finally:
        engine.dispose()


def test_sync_capture_can_be_disabled_during_authorized_inbound_apply(tmp_path):
    engine, factory = _database(tmp_path)
    try:
        with factory() as db:
            owner = Owner(
                owner_code="OWN-SYNC-002",
                full_name="Initial Name",
                phone="+201000000002",
            )
            db.add(owner)
            db.commit()
            before = len(db.scalars(select(SyncOutbox)).all())

            db.info["vetmed_sync_capture_disabled"] = True
            owner.full_name = "Applied From Peer"
            db.commit()
            db.info.pop("vetmed_sync_capture_disabled", None)

            after = len(db.scalars(select(SyncOutbox)).all())
            assert after == before
            assert owner.full_name == "Applied From Peer"
    finally:
        engine.dispose()


def test_sync_outbox_reuses_identity_rows_across_multiple_flushes_in_one_transaction(tmp_path):
    engine, factory = _database(tmp_path)
    try:
        with factory() as db:
            owner = Owner(
                owner_code="OWN-SYNC-FLUSH-001",
                full_name="Multiple Flush Owner",
                phone="+201000000003",
            )
            db.add(owner)
            db.flush()

            pet = Pet(
                pet_code="PET-SYNC-FLUSH-001",
                owner_id=owner.id,
                name="Flush Pet",
                species="Dog",
            )
            db.add(pet)
            db.flush()
            db.commit()

            identities = db.scalars(select(SyncIdentity)).all()
            keys = [(row.entity_type, row.local_id) for row in identities]
            assert len(keys) == len(set(keys))
            assert {("owners", owner.id), ("pets", pet.id)} <= set(keys)
            events = db.scalars(select(SyncOutbox)).all()
            assert len(events) == 2
    finally:
        engine.dispose()


def test_sync_capture_discards_pending_events_after_failed_flush_and_rollback(tmp_path):
    from sqlalchemy.exc import IntegrityError

    engine, factory = _database(tmp_path)
    try:
        with factory() as db:
            db.add(Owner(
                owner_code="OWN-SYNC-DUPLICATE",
                full_name="Duplicate One",
                phone="+201000000004",
            ))
            db.commit()

            db.add(Owner(
                owner_code="OWN-SYNC-DUPLICATE",
                full_name="Duplicate Two",
                phone="+201000000005",
            ))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            db.add(Owner(
                owner_code="OWN-SYNC-VALID-AFTER-ROLLBACK",
                full_name="Valid After Rollback",
                phone="+201000000006",
            ))
            db.commit()

            rows = db.scalars(select(SyncOutbox)).all()
            assert len(rows) == 2
            assert {row.payload["fields"]["owner_code"] for row in rows} == {
                "OWN-SYNC-DUPLICATE",
                "OWN-SYNC-VALID-AFTER-ROLLBACK",
            }
            assert "vetmed_sync_pending" not in db.info
    finally:
        engine.dispose()
