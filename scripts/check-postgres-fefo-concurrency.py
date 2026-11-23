from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

SERVER_SOURCE = Path(__file__).resolve().parents[1] / "apps" / "server"
sys.path.insert(0, str(SERVER_SOURCE))

import httpx
from sqlalchemy import func, select, text

from app.database import SessionLocal, engine
from app.main import app
from app.models import InventoryBatch, InventoryDispense, StockMovement, User
from app.security import hash_password


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def require_status(response: httpx.Response, expected: int, label: str) -> None:
    if response.status_code != expected:
        raise RuntimeError(
            f"{label}: expected HTTP {expected}, received {response.status_code}: "
            f"{response.text[:1200]}"
        )


async def main_async() -> None:
    database_url = os.environ.get("VETMED_DATABASE_URL", "").strip()
    require(
        database_url.startswith(("postgresql://", "postgresql+psycopg://")),
        "VETMED_DATABASE_URL must point to PostgreSQL.",
    )
    with engine.connect() as connection:
        version = int(connection.execute(text("SHOW server_version_num")).scalar_one())
    require(170000 <= version < 180000, f"Expected PostgreSQL 17, got {version}.")

    suffix = uuid.uuid4().hex[:12]
    username = f"pg-fefo-{suffix}"
    password = f"CI-Only-{uuid.uuid4().hex}-Strong!"
    with SessionLocal() as db:
        db.add(
            User(
                username=username,
                full_name="PostgreSQL FEFO Concurrency Probe",
                password_hash=hash_password(password),
                is_admin=True,
                is_active=True,
            )
        )
        db.commit()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://vetmed-ci.local",
        timeout=30.0,
    ) as client:
        login = await client.post(
            "/api/auth/login",
            json={"username": username, "password": password, "device_id": "POSTGRES-CI"},
        )
        require_status(login, 200, "Administrator login")
        token = login.json().get("access_token")
        require(isinstance(token, str) and token, "Login response did not contain an access token.")
        headers = {"Authorization": f"Bearer {token}", "X-Device-ID": "POSTGRES-CI"}

        owner_response = await client.post(
            "/api/owners",
            headers=headers,
            json={"full_name": f"FEFO Probe {suffix}", "phone": "01000000000"},
        )
        require_status(owner_response, 200, "Create owner")
        owner_id = owner_response.json()["id"]

        pet_response = await client.post(
            f"/api/owners/{owner_id}/pets",
            headers=headers,
            json={"name": "FEFO Probe Patient", "species": "Dog"},
        )
        require_status(pet_response, 200, "Create patient")
        pet_id = pet_response.json()["id"]

        visit_ids: list[int] = []
        for index in (1, 2):
            visit_response = await client.post(
                f"/api/pets/{pet_id}/visits",
                headers=headers,
                json={"chief_complaint": f"Concurrent FEFO request {index}"},
            )
            require_status(visit_response, 200, f"Create visit {index}")
            visit_ids.append(visit_response.json()["id"])

        item_response = await client.post(
            "/api/inventory/items",
            headers=headers,
            json={
                "sku": f"PG-FEFO-{suffix}",
                "name": f"FEFO Concurrency Probe {suffix}",
                "category": "medication",
                "stock_unit": "tablet",
                "reorder_level": "1.000",
            },
        )
        require_status(item_response, 200, "Create medication inventory item")
        item_id = item_response.json()["id"]

        expiry_date = (
            __import__("datetime").datetime.now(ZoneInfo("Africa/Cairo")).date()
            + timedelta(days=90)
        ).isoformat()
        receipt_response = await client.post(
            "/api/inventory/receipts",
            headers=headers,
            json={
                "supplier": "PostgreSQL FEFO CI supplier",
                "paid": False,
                "items": [
                    {
                        "inventory_item_id": item_id,
                        "batch_number": f"LOT-{suffix}",
                        "expiry_date": expiry_date,
                        "quantity": "10.000",
                        "unit_cost": "1.00",
                    }
                ],
            },
        )
        require_status(receipt_response, 200, "Receive ten tablets")

        prescription = {
            "medication_name": "FEFO Concurrency Probe",
            "dose": "1 tablet",
            "route": "oral",
            "frequency": "once",
            "duration": "1 day",
            "inventory_item_id": item_id,
            "dispense_quantity": "7.000",
        }

        # Release both requests together. The API must serialize them on the
        # inventory-item row, then re-read the batch quantity after the lock.
        start = asyncio.Event()

        async def dispense(visit_id: int) -> httpx.Response:
            await start.wait()
            return await client.post(
                f"/api/visits/{visit_id}/prescriptions",
                headers=headers,
                json=prescription,
            )

        requests = [
            asyncio.create_task(dispense(visit_ids[0])),
            asyncio.create_task(dispense(visit_ids[1])),
        ]
        await asyncio.sleep(0)
        start.set()
        responses = await asyncio.gather(*requests)
        statuses = sorted(response.status_code for response in responses)
        require(
            statuses == [200, 409],
            "Two concurrent 7-tablet requests against 10 tablets must yield one success and one conflict; "
            f"received {statuses}, bodies={[response.text[:500] for response in responses]}",
        )

    with SessionLocal() as db:
        batch = db.scalar(
            select(InventoryBatch).where(InventoryBatch.item_id == item_id)
        )
        require(batch is not None, "The received inventory batch was not found.")
        remaining = Decimal(batch.remaining_quantity)
        dispenses = db.scalar(
            select(func.count(InventoryDispense.id)).where(
                InventoryDispense.inventory_item_id == item_id
            )
        )
        movement_total = db.scalar(
            select(func.coalesce(func.sum(StockMovement.quantity), 0)).where(
                StockMovement.item_id == item_id,
                StockMovement.source_type == "prescription",
                StockMovement.direction == "out",
            )
        ) or Decimal("0")
        require(
            remaining == Decimal("3.000"),
            f"Expected exactly 3.000 tablets to remain, found {remaining}.",
        )
        require(dispenses == 1, f"Expected exactly one dispense record, found {dispenses}.")
        require(
            Decimal(movement_total) == Decimal("7.000"),
            f"Expected exactly 7.000 tablets in outgoing movements, found {movement_total}.",
        )

    print("PostgreSQL 17 concurrent prescription dispensing: PASS")
    print("HTTP outcomes: one 200 success + one 409 insufficient-stock conflict")
    print("Inventory invariant: 10.000 received = 7.000 dispensed + 3.000 remaining")
    print("Concurrency acceptance: PASS")


if __name__ == "__main__":
    asyncio.run(main_async())
