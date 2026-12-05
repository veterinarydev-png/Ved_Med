from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import uuid

from sqlalchemy import func, select

from app.models import (
    CashbookEntry,
    InventoryAdjustment,
    InventoryBatch,
    InventoryItem,
    InventoryReceipt,
    Invoice,
    InvoiceItem,
    InvoiceStockReturn,
    InvoiceStockReturnLine,
    Owner,
    Payment,
    Pet,
    StockMovement,
    User,
    Visit,
)


def _seed_invoice_with_stock_movement(client, *, expiry_days: int = 365):
    factory = client.app.state.test_session_factory
    with factory() as db:
        admin_id = db.scalar(select(User.id).where(User.username == "admin"))
        owner = Owner(
            owner_code=f"OWN-{uuid.uuid4().hex[:10].upper()}",
            full_name="Stock Return Owner",
            phone="+201000000099",
        )
        db.add(owner)
        db.flush()
        pet = Pet(
            pet_code=f"PET-{uuid.uuid4().hex[:10].upper()}",
            owner_id=owner.id,
            name="Stock Return Pet",
            species="Dog",
        )
        db.add(pet)
        db.flush()
        visit = Visit(
            visit_code=f"VIS-{uuid.uuid4().hex[:10].upper()}",
            pet_id=pet.id,
            chief_complaint="Customer stock return acceptance",
            created_by=admin_id,
        )
        item = InventoryItem(
            sku=f"SKU-{uuid.uuid4().hex[:10].upper()}",
            name="Synthetic Medication",
            category="medication",
            stock_unit="tablet",
            created_by=admin_id,
        )
        db.add_all([visit, item])
        db.flush()
        receipt = InventoryReceipt(
            receipt_code=f"REC-{uuid.uuid4().hex[:10].upper()}",
            supplier="Synthetic supplier",
            status="unpaid",
            total_cost=Decimal("0.00"),
            created_by=admin_id,
        )
        db.add(receipt)
        db.flush()
        batch = InventoryBatch(
            item_id=item.id,
            receipt_id=receipt.id,
            receipt_unit_label="tablet",
            receipt_quantity=Decimal("10.000"),
            base_units_per_receipt_unit=Decimal("1.000000"),
            receipt_unit_cost=Decimal("10.00"),
            batch_number=f"LOT-{uuid.uuid4().hex[:8].upper()}",
            expiry_date=date.today() + timedelta(days=expiry_days),
            received_quantity=Decimal("10.000"),
            remaining_quantity=Decimal("7.000"),
            unit_cost=Decimal("1.00000000"),
            created_by=admin_id,
        )
        db.add(batch)
        db.flush()
        invoice = Invoice(
            invoice_code=f"INV-{uuid.uuid4().hex[:10].upper()}",
            visit_id=visit.id,
            owner_id=owner.id,
            subtotal=Decimal("30.00"),
            discount=Decimal("0.00"),
            total=Decimal("30.00"),
            currency="EGP",
            status="unpaid",
        )
        db.add(invoice)
        db.flush()
        invoice_item = InvoiceItem(
            invoice_id=invoice.id,
            description=item.name,
            quantity=Decimal("3.000"),
            unit_price=Decimal("10.00"),
            line_total=Decimal("30.00"),
            inventory_item_id=item.id,
            inventory_sku_snapshot=item.sku,
            inventory_name_snapshot=item.name,
            inventory_unit_label="tablet",
            base_units_per_sale_unit=Decimal("1.000000"),
        )
        db.add(invoice_item)
        db.flush()
        original_movement = StockMovement(
            movement_code=f"SM-{uuid.uuid4().hex[:16].upper()}",
            item_id=item.id,
            batch_id=batch.id,
            source_type="invoice",
            source_id=invoice_item.id,
            direction="out",
            quantity=Decimal("3.000"),
            unit_cost=Decimal("1.00000000"),
            reason="Synthetic invoice sale",
            created_by=admin_id,
        )
        db.add(original_movement)
        db.commit()
        return {
            "invoice_id": invoice.id,
            "invoice_item_id": invoice_item.id,
            "movement_id": original_movement.id,
            "batch_id": batch.id,
        }


def _payload(seed, *, quantity="1.000", condition="unopened_intact", disposition="restock", key=None):
    return {
        "idempotency_key": key or uuid.uuid4().hex,
        "reason": "Customer returned stock for inspection",
        "lines": [{
            "invoice_item_id": seed["invoice_item_id"],
            "source_movement_id": seed["movement_id"],
            "quantity": quantity,
            "condition": condition,
            "disposition": disposition,
        }],
    }


def test_invoice_stock_return_restock_is_limited_to_original_movement_and_idempotent(client, admin_headers):
    seed = _seed_invoice_with_stock_movement(client)
    payload = _payload(seed, key="stock-return-request-0001")
    url = f"/api/finance/invoices/{seed['invoice_id']}/stock-returns"

    first = client.post(url, headers=admin_headers, json=payload)
    assert first.status_code == 200, first.text
    first_result = first.json()
    assert first_result["duplicate_request"] is False
    assert first_result["lines"][0]["disposition"] == "restock"
    assert first_result["lines"][0]["quantity"] == "1.000"

    invoice_detail = client.get(
        f"/api/finance/invoices/{seed['invoice_id']}",
        headers=admin_headers,
    )
    assert invoice_detail.status_code == 200, invoice_detail.text
    allocation = invoice_detail.json()["items"][0]["stock_allocations"][0]
    assert allocation["movement_id"] == seed["movement_id"]
    assert allocation["returned_quantity"] == "1.000"
    assert allocation["returnable_quantity"] == "2.000"

    replay = client.post(url, headers=admin_headers, json=payload)
    assert replay.status_code == 200, replay.text
    assert replay.json()["duplicate_request"] is True
    assert replay.json()["return_code"] == first_result["return_code"]

    with client.app.state.test_session_factory() as db:
        assert Decimal(db.get(InventoryBatch, seed["batch_id"]).remaining_quantity) == Decimal("8.000")
        assert db.scalar(select(func.count(InvoiceStockReturn.id))) == 1
        assert db.scalar(select(func.count(InvoiceStockReturnLine.id))) == 1
        assert db.scalar(select(func.count(InventoryAdjustment.id))) == 1
        assert db.scalar(select(func.count(StockMovement.id))) == 2
        assert db.scalar(select(func.count(Payment.id))) == 0
        assert db.scalar(select(func.count(CashbookEntry.id))) == 0

    over_return = _payload(seed, quantity="2.001", disposition="quarantine", condition="opened_or_damaged")
    over = client.post(url, headers=admin_headers, json=over_return)
    assert over.status_code == 409, over.text


def test_quarantine_and_discard_returns_never_increase_sellable_stock(client, admin_headers):
    seed = _seed_invoice_with_stock_movement(client)
    response = client.post(
        f"/api/finance/invoices/{seed['invoice_id']}/stock-returns",
        headers=admin_headers,
        json=_payload(seed, quantity="1.500", condition="opened_or_damaged", disposition="quarantine"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["lines"][0]["adjustment_id"] is None
    with client.app.state.test_session_factory() as db:
        assert Decimal(db.get(InventoryBatch, seed["batch_id"]).remaining_quantity) == Decimal("7.000")
        assert db.scalar(select(func.count(InventoryAdjustment.id))) == 0
        assert db.scalar(select(func.count(StockMovement.id))) == 1


def test_opened_or_damaged_stock_cannot_be_restocked(client, admin_headers):
    seed = _seed_invoice_with_stock_movement(client)
    response = client.post(
        f"/api/finance/invoices/{seed['invoice_id']}/stock-returns",
        headers=admin_headers,
        json=_payload(seed, condition="opened_or_damaged", disposition="restock"),
    )
    assert response.status_code == 422, response.text


def test_expired_batch_stock_cannot_be_restocked(client, admin_headers):
    seed = _seed_invoice_with_stock_movement(client, expiry_days=-7)
    response = client.post(
        f"/api/finance/invoices/{seed['invoice_id']}/stock-returns",
        headers=admin_headers,
        json=_payload(seed),
    )
    assert response.status_code == 409, response.text


def test_stock_return_requires_inventory_manage_permission(client, staff_headers):
    seed = _seed_invoice_with_stock_movement(client)
    response = client.post(
        f"/api/finance/invoices/{seed['invoice_id']}/stock-returns",
        headers=staff_headers,
        json=_payload(seed),
    )
    assert response.status_code == 403, response.text


def test_stock_return_idempotency_key_cannot_be_reused_for_changed_payload(client, admin_headers):
    seed = _seed_invoice_with_stock_movement(client)
    payload = _payload(seed, key="stock-return-request-0002")
    url = f"/api/finance/invoices/{seed['invoice_id']}/stock-returns"
    first = client.post(url, headers=admin_headers, json=payload)
    assert first.status_code == 200, first.text
    changed = _payload(seed, quantity="2.000", key=payload["idempotency_key"])
    replay = client.post(url, headers=admin_headers, json=changed)
    assert replay.status_code == 409, replay.text
