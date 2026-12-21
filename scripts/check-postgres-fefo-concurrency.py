from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

SERVER_SOURCE = Path(__file__).resolve().parents[1] / "apps" / "server"
sys.path.insert(0, str(SERVER_SOURCE))

import httpx2 as httpx
from sqlalchemy import func, select, text

from app.database import SessionLocal, engine
from app.main import app
from app.models import CashbookEntry, Invoice, InventoryBatch, InventoryDispense, Payment, StockMovement, SupplierCreditSettlement, SupplierReturn, User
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

    async with app.router.lifespan_context(app):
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
                datetime.now(ZoneInfo("Africa/Cairo")).date()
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
    
            # Exercise supplier-return row locking separately from FEFO. Two
            # simultaneous 2 EGP collections race against a 3 EGP credit note:
            # only one may succeed, leaving exactly 1 EGP outstanding.
            receipt_batch_id = receipt_response.json()["batches"][0]["batch_id"]
            return_response = await client.post(
                "/api/inventory/supplier-returns",
                headers=headers,
                json={
                    "supplier": "PostgreSQL FEFO CI supplier",
                    "credit_note_number": f"CN-{suffix}",
                    "reason": "Concurrent settlement acceptance probe",
                    "lines": [{"batch_id": receipt_batch_id, "quantity": "3.000"}],
                },
            )
            require_status(return_response, 200, "Create supplier credit note")
            supplier_return_id = return_response.json()["id"]
            require(
                return_response.json()["total_credit"] == "3.00",
                "Supplier credit probe must be worth exactly 3.00 EGP.",
            )
    
            settlement_start = asyncio.Event()
    
            async def settle_supplier_credit() -> httpx.Response:
                await settlement_start.wait()
                return await client.post(
                    f"/api/inventory/supplier-returns/{supplier_return_id}/settlements",
                    headers=headers,
                    json={"amount": "2.00", "method": "cash"},
                )
    
            settlement_requests = [
                asyncio.create_task(settle_supplier_credit()),
                asyncio.create_task(settle_supplier_credit()),
            ]
            await asyncio.sleep(0)
            settlement_start.set()
            settlement_responses = await asyncio.gather(*settlement_requests)
            settlement_statuses = sorted(response.status_code for response in settlement_responses)
            require(
                settlement_statuses == [200, 409],
                "Two concurrent 2.00 EGP settlements against a 3.00 EGP supplier credit must yield "
                f"one success and one conflict; received {settlement_statuses}, "
                f"bodies={[response.text[:600] for response in settlement_responses]}",
            )
    
            # Exercise invoice row locking separately from supplier-credit locking.
            # Two simultaneous 2.00 EGP payments race against a 3.00 EGP invoice:
            # exactly one payment may be accepted and posted to the cashbook.
            invoice_response = await client.post(
                "/api/finance/invoices",
                headers=headers,
                json={
                    "visit_id": visit_ids[0],
                    "items": [{
                        "description": "Concurrent invoice payment acceptance probe",
                        "quantity": "1.000",
                        "unit_price": "3.00",
                    }],
                    "discount": "0.00",
                },
            )
            require_status(invoice_response, 200, "Create three-EGP invoice")
            invoice_id = invoice_response.json()["id"]
            require(
                invoice_response.json()["total"] == "3.00",
                "Concurrent invoice payment probe must total exactly 3.00 EGP.",
            )
    
            invoice_payment_start = asyncio.Event()
    
            async def pay_invoice() -> httpx.Response:
                await invoice_payment_start.wait()
                return await client.post(
                    f"/api/finance/invoices/{invoice_id}/payments",
                    headers=headers,
                    json={"amount": "2.00", "method": "cash"},
                )
    
            invoice_payment_requests = [
                asyncio.create_task(pay_invoice()),
                asyncio.create_task(pay_invoice()),
            ]
            await asyncio.sleep(0)
            invoice_payment_start.set()
            invoice_payment_responses = await asyncio.gather(*invoice_payment_requests)
            invoice_payment_statuses = sorted(response.status_code for response in invoice_payment_responses)
            require(
                invoice_payment_statuses == [200, 422],
                "Two concurrent 2.00 EGP payments against a 3.00 EGP invoice must yield "
                f"one success and one overpayment rejection; received {invoice_payment_statuses}, "
                f"bodies={[response.text[:600] for response in invoice_payment_responses]}",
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
            # Three units were deliberately returned to the supplier after the
            # FEFO race, so the final physical batch balance is now zero.
            require(
                remaining == Decimal("0.000"),
                f"Expected 0.000 tablets after returning the remaining three units, found {remaining}.",
            )
            require(dispenses == 1, f"Expected exactly one dispense record, found {dispenses}.")
            require(
                Decimal(movement_total) == Decimal("7.000"),
                f"Expected exactly 7.000 tablets in outgoing movements, found {movement_total}.",
            )
    
            supplier_return = db.get(SupplierReturn, supplier_return_id)
            settlements = db.scalars(
                select(SupplierCreditSettlement).where(
                    SupplierCreditSettlement.supplier_return_id == supplier_return_id
                )
            ).all()
            require(supplier_return is not None, "Concurrent supplier credit note disappeared.")
            require(supplier_return.status == "partially_settled", "Supplier credit status did not remain partially settled.")
            require(len(settlements) == 1, f"Expected one supplier settlement, found {len(settlements)}.")
            require(settlements[0].amount == Decimal("2.00"), "Supplier settlement amount is not exactly 2.00 EGP.")
            outstanding = Decimal(supplier_return.total_credit) - sum(
                (Decimal(row.amount) for row in settlements), Decimal("0.00")
            )
            require(outstanding == Decimal("1.00"), f"Expected 1.00 EGP outstanding, found {outstanding}.")
            cashbook_rows = db.scalars(
                select(CashbookEntry).where(
                    CashbookEntry.source_type == "supplier_credit_settlement",
                    CashbookEntry.source_id == settlements[0].id,
                )
            ).all()
            require(len(cashbook_rows) == 1, f"Expected one cashbook row for successful settlement, found {len(cashbook_rows)}.")
            require(cashbook_rows[0].amount == Decimal("2.00"), "Cashbook amount does not match the successful supplier settlement.")
    
            invoice = db.get(Invoice, invoice_id)
            require(invoice is not None, "Concurrent invoice disappeared.")
            invoice_payments = db.scalars(
                select(Payment).where(
                    Payment.invoice_id == invoice_id,
                    Payment.kind == "payment",
                )
            ).all()
            require(len(invoice_payments) == 1, f"Expected one accepted invoice payment, found {len(invoice_payments)}.")
            require(invoice_payments[0].amount == Decimal("2.00"), "Accepted invoice payment is not exactly 2.00 EGP.")
            invoice_paid = sum((Decimal(row.amount) for row in invoice_payments), Decimal("0.00"))
            invoice_outstanding = Decimal(invoice.total) - invoice_paid
            require(invoice.status == "partial", f"Expected invoice status partial, found {invoice.status}.")
            require(invoice_paid == Decimal("2.00"), f"Expected 2.00 EGP paid, found {invoice_paid}.")
            require(invoice_outstanding == Decimal("1.00"), f"Expected 1.00 EGP invoice balance, found {invoice_outstanding}.")
            invoice_cashbook_rows = db.scalars(
                select(CashbookEntry).where(
                    CashbookEntry.source_type == "payment",
                    CashbookEntry.source_id == invoice_payments[0].id,
                )
            ).all()
            require(len(invoice_cashbook_rows) == 1, f"Expected one cashbook row for accepted invoice payment, found {len(invoice_cashbook_rows)}.")
            require(
                invoice_cashbook_rows[0].direction == "income"
                and invoice_cashbook_rows[0].amount == Decimal("2.00"),
                "Invoice payment cashbook row does not match the accepted 2.00 EGP receipt.",
            )
    
        print("PostgreSQL 17 concurrent prescription dispensing: PASS")
        print("HTTP outcomes: one 200 success + one 409 insufficient-stock conflict")
        print("Inventory invariant: 10.000 received = 7.000 dispensed + 3.000 returned; 0.000 remaining")
        print("PostgreSQL 17 concurrent supplier-credit settlement: PASS")
        print("Supplier credit invariant: 3.00 issued = 2.00 settled + 1.00 outstanding")
        print("PostgreSQL 17 concurrent invoice payment: PASS")
        print("Invoice payment invariant: 3.00 invoiced = 2.00 paid + 1.00 outstanding; one cashbook receipt")
        print("Concurrency acceptance: PASS")
    

if __name__ == "__main__":
    asyncio.run(main_async())
