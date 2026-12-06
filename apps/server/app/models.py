from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, JSON, Numeric,
    String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index(
            "uq_users_single_primary_admin", "is_primary_admin", unique=True,
            sqlite_where=text("is_primary_admin = 1"),
            postgresql_where=text("is_primary_admin IS TRUE"),
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_primary_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    permissions: Mapped[list["UserPermission"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserPermission(Base):
    __tablename__ = "user_permissions"
    __table_args__ = (UniqueConstraint("user_id", "permission_key", name="uq_user_permission"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    permission_key: Mapped[str] = mapped_column(String(100), index=True)
    allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    user: Mapped[User] = relationship(back_populates="permissions")


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(String(120), default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="unknown")
    succeeded: Mapped[bool] = mapped_column(Boolean, default=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Owner(Base):
    __tablename__ = "owners"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), index=True)
    phone: Mapped[str] = mapped_column(String(32), index=True)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    pets: Mapped[list["Pet"]] = relationship(back_populates="owner")


class Pet(Base):
    __tablename__ = "pets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pet_code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    species: Mapped[str] = mapped_column(String(80), index=True)
    breed: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sex: Mapped[str | None] = mapped_column(String(20), nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    color: Mapped[str | None] = mapped_column(String(80), nullable=True)
    distinguishing_marks: Mapped[str | None] = mapped_column(Text, nullable=True)
    microchip_id: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    reproductive_status: Mapped[str | None] = mapped_column(String(80), nullable=True)
    medical_history: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    owner: Mapped[Owner] = relationship(back_populates="pets")
    visits: Mapped[list["Visit"]] = relationship(back_populates="pet", cascade="all, delete-orphan")


class Visit(Base):
    __tablename__ = "visits"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), index=True)
    visited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    chief_complaint: Mapped[str] = mapped_column(Text)
    history: Mapped[str | None] = mapped_column(Text, nullable=True)
    subjective: Mapped[str | None] = mapped_column(Text, nullable=True)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessment: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    pet: Mapped[Pet] = relationship(back_populates="visits")
    vitals: Mapped[list["VitalSign"]] = relationship(cascade="all, delete-orphan")
    diagnoses: Mapped[list["Diagnosis"]] = relationship(cascade="all, delete-orphan")
    prescriptions: Mapped[list["Prescription"]] = relationship(cascade="all, delete-orphan")
    vaccinations: Mapped[list["Vaccination"]] = relationship(cascade="all, delete-orphan")


class VitalSign(Base):
    __tablename__ = "vital_signs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    heart_rate_bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    respiratory_rate_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mucous_membranes: Mapped[str | None] = mapped_column(String(80), nullable=True)
    crt_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    hydration: Mapped[str | None] = mapped_column(String(80), nullable=True)
    body_condition_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    pain_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Diagnosis(Base):
    __tablename__ = "diagnoses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="differential")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Prescription(Base):
    __tablename__ = "prescriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    medication_name: Mapped[str] = mapped_column(String(180))
    active_ingredient: Mapped[str | None] = mapped_column(String(180), nullable=True)
    dose: Mapped[str] = mapped_column(String(120))
    route: Mapped[str] = mapped_column(String(80))
    frequency: Mapped[str] = mapped_column(String(120))
    duration: Mapped[str] = mapped_column(String(120))
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)



class Vaccination(Base):
    __tablename__ = "vaccinations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int | None] = mapped_column(ForeignKey("visits.id", ondelete="SET NULL"), nullable=True, index=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), index=True)
    vaccine_name: Mapped[str] = mapped_column(String(180))
    manufacturer: Mapped[str | None] = mapped_column(String(180), nullable=True)
    indication: Mapped[str | None] = mapped_column(Text, nullable=True)
    administered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dose_value: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    dose_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    volume_ml: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    concentration: Mapped[str | None] = mapped_column(String(100), nullable=True)
    route: Mapped[str | None] = mapped_column(String(80), nullable=True)
    injection_site: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lot_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    batch_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    booster_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    administered_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("currency = 'EGP'", name="ck_invoice_currency_egp"),
        UniqueConstraint("idempotency_key", name="uq_invoices_idempotency_key"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="RESTRICT"), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("owners.id", ondelete="RESTRICT"), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subtotal: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    discount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="EGP", nullable=False)
    clinic_name: Mapped[str] = mapped_column(String(180), default="Vet med Veterinary Clinic", nullable=False)
    clinic_phone: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    clinic_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    clinic_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    clinic_license_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="unpaid")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    items: Mapped[list["InvoiceItem"]] = relationship(cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(cascade="all, delete-orphan")


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), default=1)
    unit_price: Mapped[float] = mapped_column(Numeric(12, 2))
    line_total: Mapped[float] = mapped_column(Numeric(12, 2))
    # These references are added in migration 0014 after the inventory tables exist.
    # Keeping the initial schema independent avoids forward-reference failures on fresh PostgreSQL installs.
    inventory_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    unit_conversion_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    inventory_sku_snapshot: Mapped[str | None] = mapped_column(String(48), nullable=True)
    inventory_name_snapshot: Mapped[str | None] = mapped_column(String(180), nullable=True)
    inventory_unit_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    base_units_per_sale_unit: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    method: Mapped[str] = mapped_column(String(40))
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="payment")
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        UniqueConstraint("expense_code", name="uq_expenses_expense_code"),
        CheckConstraint("amount > 0", name="ck_expense_amount_positive"),
        CheckConstraint("currency = 'EGP'", name="ck_expense_currency_egp"),
        CheckConstraint("payment_method IN ('cash', 'card', 'bank_transfer', 'wallet')", name="ck_expense_payment_method"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    expense_code: Mapped[str] = mapped_column(String(24))
    category: Mapped[str] = mapped_column(String(60), index=True)
    description: Mapped[str] = mapped_column(String(240))
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="EGP", nullable=False)
    payment_method: Mapped[str] = mapped_column(String(40))
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vendor: Mapped[str | None] = mapped_column(String(160), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CashbookEntry(Base):
    """Append-only EGP ledger; every operational money movement has one source row."""
    __tablename__ = "cashbook_entries"
    __table_args__ = (
        UniqueConstraint("entry_code", name="uq_cashbook_entries_entry_code"),
        UniqueConstraint("source_type", "source_id", name="uq_cashbook_source"),
        CheckConstraint("direction IN ('income', 'expense')", name="ck_cashbook_direction"),
        CheckConstraint("source_type IN ('payment', 'refund', 'expense', 'opening_balance', 'supplier_credit_settlement')", name="ck_cashbook_source_type"),
        CheckConstraint("amount > 0", name="ck_cashbook_amount_positive"),
        CheckConstraint("currency = 'EGP'", name="ck_cashbook_currency_egp"),
        CheckConstraint("method IN ('cash', 'card', 'bank_transfer', 'wallet')", name="ck_cashbook_method"),
        Index("ix_cashbook_occurred_at", "occurred_at"),
        Index("ix_cashbook_direction_method", "direction", "method"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_code: Mapped[str] = mapped_column(String(24))
    direction: Mapped[str] = mapped_column(String(12))
    source_type: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(60), index=True)
    description: Mapped[str] = mapped_column(String(240))
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="EGP", nullable=False)
    method: Mapped[str] = mapped_column(String(40))
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        UniqueConstraint("sku", name="uq_inventory_items_sku"),
        CheckConstraint("category IN ('medication', 'vaccine', 'consumable', 'equipment')", name="ck_inventory_item_category"),
        CheckConstraint("reorder_level >= 0", name="ck_inventory_item_reorder_level"),
        CheckConstraint("default_sale_price IS NULL OR default_sale_price >= 0", name="ck_inventory_item_sale_price"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(48))
    name: Mapped[str] = mapped_column(String(180), index=True)
    category: Mapped[str] = mapped_column(String(24), index=True)
    active_ingredient: Mapped[str | None] = mapped_column(String(180), nullable=True)
    dosage_form: Mapped[str | None] = mapped_column(String(100), nullable=True)
    stock_unit: Mapped[str] = mapped_column(String(40))
    reorder_level: Mapped[float] = mapped_column(Numeric(12, 3), default=0, nullable=False)
    default_sale_price: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InventoryUnitConversion(Base):
    """Versioned package-to-base-unit mapping. Used conversions are immutable."""
    __tablename__ = "inventory_unit_conversions"
    __table_args__ = (
        UniqueConstraint("inventory_item_id", "unit_label", "version", name="uq_inventory_unit_conversion_version"),
        CheckConstraint("base_units_per_package > 0", name="ck_inventory_unit_conversion_factor_positive"),
        CheckConstraint("version > 0", name="ck_inventory_unit_conversion_version_positive"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inventory_item_id: Mapped[int] = mapped_column(ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False, index=True)
    unit_label: Mapped[str] = mapped_column(String(80), nullable=False)
    base_units_per_package: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class InventoryReceipt(Base):
    __tablename__ = "inventory_receipts"
    __table_args__ = (
        UniqueConstraint("receipt_code", name="uq_inventory_receipts_code"),
        UniqueConstraint("expense_id", name="uq_inventory_receipts_expense_id"),
        CheckConstraint("status IN ('unpaid', 'paid')", name="ck_inventory_receipt_status"),
        CheckConstraint(
            "(status = 'unpaid' AND expense_id IS NULL AND payment_method IS NULL AND paid_at IS NULL) OR "
            "(status = 'paid' AND expense_id IS NOT NULL AND payment_method IS NOT NULL AND paid_at IS NOT NULL)",
            name="ck_inventory_receipt_payment_state",
        ),
        CheckConstraint("total_cost >= 0", name="ck_inventory_receipt_total_cost"),
        CheckConstraint("payment_method IS NULL OR payment_method IN ('cash', 'card', 'bank_transfer', 'wallet')", name="ck_inventory_receipt_payment_method"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    receipt_code: Mapped[str] = mapped_column(String(32))
    supplier: Mapped[str] = mapped_column(String(180))
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="unpaid", nullable=False)
    total_cost: Mapped[float] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    payment_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    expense_id: Mapped[int | None] = mapped_column(ForeignKey("expenses.id", ondelete="RESTRICT"), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InventoryBatch(Base):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        Index("ix_inventory_batches_item_batch", "item_id", "batch_number"),
        CheckConstraint("received_quantity > 0", name="ck_inventory_batch_received_positive"),
        CheckConstraint("remaining_quantity >= 0", name="ck_inventory_batch_remaining_nonnegative"),
        CheckConstraint("unit_cost >= 0", name="ck_inventory_batch_unit_cost"),
        Index("ix_inventory_batches_item_expiry", "item_id", "expiry_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("inventory_items.id", ondelete="RESTRICT"), index=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("inventory_receipts.id", ondelete="RESTRICT"), index=True)
    unit_conversion_id: Mapped[int | None] = mapped_column(
        ForeignKey("inventory_unit_conversions.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    receipt_unit_label: Mapped[str] = mapped_column(String(80), nullable=False)
    receipt_quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    base_units_per_receipt_unit: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False)
    receipt_unit_cost: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    batch_number: Mapped[str] = mapped_column(String(100))
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    received_quantity: Mapped[float] = mapped_column(Numeric(12, 3))
    remaining_quantity: Mapped[float] = mapped_column(Numeric(12, 3))
    unit_cost: Mapped[float] = mapped_column(Numeric(18, 8))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class InventoryAdjustment(Base):
    __tablename__ = "inventory_adjustments"
    __table_args__ = (
        CheckConstraint("direction IN ('in', 'out')", name="ck_inventory_adjustment_direction"),
        CheckConstraint("quantity > 0", name="ck_inventory_adjustment_quantity_positive"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id", ondelete="RESTRICT"), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[float] = mapped_column(Numeric(12, 3))
    reason: Mapped[str] = mapped_column(String(500))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierReturn(Base):
    """Immutable supplier return / credit-note document."""
    __tablename__ = "supplier_returns"
    __table_args__ = (
        UniqueConstraint("return_code", name="uq_supplier_returns_return_code"),
        CheckConstraint("total_credit >= 0", name="ck_supplier_return_total_credit"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    return_code: Mapped[str] = mapped_column(String(24), nullable=False)
    supplier: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    credit_note_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reason: Mapped[str] = mapped_column(String(480), nullable=False)
    total_credit: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="issued", nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SupplierReturnLine(Base):
    __tablename__ = "supplier_return_lines"
    __table_args__ = (
        UniqueConstraint("supplier_return_id", "batch_id", name="uq_supplier_return_batch"),
        UniqueConstraint("adjustment_id", name="uq_supplier_return_adjustment"),
        CheckConstraint("quantity > 0", name="ck_supplier_return_line_quantity"),
        CheckConstraint("unit_cost >= 0", name="ck_supplier_return_line_unit_cost"),
        CheckConstraint("credit_total >= 0", name="ck_supplier_return_line_credit_total"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_return_id: Mapped[int] = mapped_column(ForeignKey("supplier_returns.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    adjustment_id: Mapped[int] = mapped_column(ForeignKey("inventory_adjustments.id", ondelete="RESTRICT"), nullable=False)
    sku: Mapped[str] = mapped_column(String(48), nullable=False)
    item_name: Mapped[str] = mapped_column(String(180), nullable=False)
    batch_number: Mapped[str] = mapped_column(String(100), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    unit_cost: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False)
    credit_total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)


class SupplierCreditSettlement(Base):
    """Immutable record of money actually received against a supplier credit note."""
    __tablename__ = "supplier_credit_settlements"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_supplier_credit_settlement_amount"),
        CheckConstraint(
            "method IN ('cash', 'card', 'bank_transfer', 'wallet')",
            name="ck_supplier_credit_settlement_method",
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_return_id: Mapped[int] = mapped_column(
        ForeignKey("supplier_returns.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(40), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StockMovement(Base):
    """Append-only quantity ledger. Batch remaining quantities are the locked projection."""
    __tablename__ = "stock_movements"
    __table_args__ = (
        UniqueConstraint("movement_code", name="uq_stock_movement_code"),
        UniqueConstraint("source_type", "source_id", "batch_id", name="uq_stock_movement_source_batch"),
        CheckConstraint("source_type IN ('receipt', 'prescription', 'vaccination', 'adjustment', 'invoice')", name="ck_stock_movement_source_type"),
        CheckConstraint("direction IN ('in', 'out')", name="ck_stock_movement_direction"),
        CheckConstraint("quantity > 0", name="ck_stock_movement_quantity_positive"),
        Index("ix_stock_movements_item_time", "item_id", "occurred_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    movement_code: Mapped[str] = mapped_column(String(32))
    item_id: Mapped[int] = mapped_column(ForeignKey("inventory_items.id", ondelete="RESTRICT"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id", ondelete="RESTRICT"), index=True)
    source_type: Mapped[str] = mapped_column(String(24))
    source_id: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[float] = mapped_column(Numeric(12, 3))
    unit_cost: Mapped[float] = mapped_column(Numeric(18, 8), default=0)
    reason: Mapped[str] = mapped_column(String(500))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class InventoryDispense(Base):
    __tablename__ = "inventory_dispenses"
    __table_args__ = (
        UniqueConstraint("prescription_id", name="uq_inventory_dispense_prescription"),
        UniqueConstraint("vaccination_id", name="uq_inventory_dispense_vaccination"),
        UniqueConstraint("invoice_item_id", name="uq_inventory_dispense_invoice_item"),
        CheckConstraint(
            "(prescription_id IS NOT NULL AND vaccination_id IS NULL AND invoice_item_id IS NULL) OR "
            "(prescription_id IS NULL AND vaccination_id IS NOT NULL AND invoice_item_id IS NULL) OR "
            "(prescription_id IS NULL AND vaccination_id IS NULL AND invoice_item_id IS NOT NULL)",
            name="ck_inventory_dispense_single_source",
        ),
        CheckConstraint("dispensed_quantity > 0", name="ck_inventory_dispense_quantity_positive"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prescription_id: Mapped[int | None] = mapped_column(ForeignKey("prescriptions.id", ondelete="RESTRICT"), nullable=True, index=True)
    vaccination_id: Mapped[int | None] = mapped_column(ForeignKey("vaccinations.id", ondelete="RESTRICT"), nullable=True, index=True)
    invoice_item_id: Mapped[int | None] = mapped_column(ForeignKey("invoice_items.id", ondelete="RESTRICT"), nullable=True, index=True)
    inventory_item_id: Mapped[int] = mapped_column(ForeignKey("inventory_items.id", ondelete="RESTRICT"), index=True)
    dispensed_quantity: Mapped[float] = mapped_column(Numeric(12, 3))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FollowUp(Base):
    __tablename__ = "followups"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), index=True)
    visit_id: Mapped[int | None] = mapped_column(ForeignKey("visits.id", ondelete="SET NULL"), nullable=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_uuid: Mapped[str] = mapped_column(String(36), unique=True, default=lambda: str(uuid.uuid4()))
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    field_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    device_id: Mapped[str] = mapped_column(String(120), default="unknown")
    ip_address: Mapped[str] = mapped_column(String(64), default="unknown")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    previous_hash: Mapped[str] = mapped_column(String(64), default="0" * 64)
    event_hash: Mapped[str] = mapped_column(String(64), unique=True)


class DiagnosticTest(Base):
    __tablename__ = "diagnostic_tests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    test_name: Mapped[str] = mapped_column(String(180))
    specimen: Mapped[str | None] = mapped_column(String(120), nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_range: Mapped[str | None] = mapped_column(String(180), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    performed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProcedureRecord(Base):
    __tablename__ = "procedures"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    procedure_name: Mapped[str] = mapped_column(String(180))
    performed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    surgeon: Mapped[str | None] = mapped_column(String(160), nullable=True)
    anesthesia: Mapped[str | None] = mapped_column(Text, nullable=True)
    findings: Mapped[str | None] = mapped_column(Text, nullable=True)
    complications: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class AnesthesiaRecord(Base):
    __tablename__ = "anesthesia_records"
    __table_args__ = (UniqueConstraint("procedure_id", name="uq_anesthesia_procedure"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    procedure_id: Mapped[int | None] = mapped_column(ForeignKey("procedures.id", ondelete="SET NULL"), nullable=True, index=True)
    preanesthetic_assessment: Mapped[str | None] = mapped_column(Text, nullable=True)
    asa_status: Mapped[str | None] = mapped_column(String(8), nullable=True)
    fasted_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    premedication: Mapped[str | None] = mapped_column(Text, nullable=True)
    induction_agent: Mapped[str | None] = mapped_column(String(180), nullable=True)
    induction_dose: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    induction_dose_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    induction_route: Mapped[str | None] = mapped_column(String(80), nullable=True)
    induction_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    maintenance_agent: Mapped[str | None] = mapped_column(String(180), nullable=True)
    maintenance_mode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    oxygen_flow_l_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    airway_device: Mapped[str | None] = mapped_column(String(100), nullable=True)
    airway_size: Mapped[str | None] = mapped_column(String(40), nullable=True)
    analgesia: Mapped[str | None] = mapped_column(Text, nullable=True)
    fluid_therapy: Mapped[str | None] = mapped_column(Text, nullable=True)
    complications: Mapped[str | None] = mapped_column(Text, nullable=True)
    recovery_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    anesthetist: Mapped[str | None] = mapped_column(String(160), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AnesthesiaObservation(Base):
    __tablename__ = "anesthesia_observations"
    __table_args__ = (
        CheckConstraint("spo2_percent IS NULL OR (spo2_percent >= 0 AND spo2_percent <= 100)", name="ck_anesthesia_spo2_range"),
        CheckConstraint("heart_rate_bpm IS NULL OR heart_rate_bpm > 0", name="ck_anesthesia_hr_positive"),
        CheckConstraint("respiratory_rate_min IS NULL OR respiratory_rate_min > 0", name="ck_anesthesia_rr_positive"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    anesthesia_record_id: Mapped[int] = mapped_column(ForeignKey("anesthesia_records.id", ondelete="CASCADE"), index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    heart_rate_bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    respiratory_rate_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spo2_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    etco2_mmhg: Mapped[float | None] = mapped_column(Float, nullable=True)
    bp_systolic_mmhg: Mapped[float | None] = mapped_column(Float, nullable=True)
    bp_diastolic_mmhg: Mapped[float | None] = mapped_column(Float, nullable=True)
    bp_mean_mmhg: Mapped[float | None] = mapped_column(Float, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    anesthetic_depth: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class Hospitalization(Base):
    __tablename__ = "hospitalizations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), index=True)
    admitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    discharged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(Text)
    ward_or_cage: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="admitted")
    care_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    discharge_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pet_id: Mapped[int] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), index=True)
    visit_id: Mapped[int | None] = mapped_column(ForeignKey("visits.id", ondelete="SET NULL"), nullable=True, index=True)
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


Index("ix_visit_pet_visited", Visit.pet_id, Visit.visited_at)
Index("ix_audit_occurred_action", AuditEvent.occurred_at, AuditEvent.action)


class ProfilePhoto(Base):
    __tablename__ = "profile_photos"
    __table_args__ = (
        CheckConstraint("(owner_id IS NOT NULL AND pet_id IS NULL) OR (owner_id IS NULL AND pet_id IS NOT NULL)", name="ck_profile_photo_single_parent"),
        UniqueConstraint("owner_id", name="uq_profile_photo_owner"),
        UniqueConstraint("pet_id", name="uq_profile_photo_pet"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("owners.id", ondelete="CASCADE"), nullable=True, index=True)
    pet_id: Mapped[int | None] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), nullable=True, index=True)
    stored_name: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(40))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class UserProfilePhoto(Base):
    __tablename__ = "user_profile_photos"
    __table_args__ = (UniqueConstraint("user_id", name="uq_user_profile_photo_user"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    stored_name: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(40))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class ClinicProfile(Base):
    """Single-row clinic identity used by the desktop shell and printable reports."""
    __tablename__ = "clinic_profile"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_clinic_profile_singleton"),
        CheckConstraint("currency = 'EGP'", name="ck_clinic_profile_currency_egp"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    phone: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    license_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="EGP", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class SyncNode(Base):
    """Persistent identity for one independent Local or Cloud database node."""
    __tablename__ = "sync_nodes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    node_uid: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    node_name: Mapped[str] = mapped_column(String(120), default="Vet med node", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class SyncIdentity(Base):
    """Maps a local integer primary key to a stable cross-node UUID."""
    __tablename__ = "sync_identities"
    __table_args__ = (
        UniqueConstraint("entity_type", "local_id", name="uq_sync_identity_local"),
        UniqueConstraint("sync_uid", name="uq_sync_identity_uid"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    local_id: Mapped[int] = mapped_column(Integer, nullable=False)
    sync_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class SyncOutbox(Base):
    """Transactional after-image queue; transport workers are added in a later stage."""
    __tablename__ = "sync_outbox"
    __table_args__ = (
        UniqueConstraint("event_uid", name="uq_sync_outbox_event_uid"),
        UniqueConstraint("entity_type", "sync_uid", "revision", name="uq_sync_outbox_entity_revision"),
        CheckConstraint("operation IN ('upsert', 'delete')", name="ck_sync_outbox_operation"),
        Index("ix_sync_outbox_pending", "published_at", "id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    source_node_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    sync_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(12), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SyncInbox(Base):
    """Deduplicates and durably stages inbound events before a separate apply phase."""
    __tablename__ = "sync_inbox"
    __table_args__ = (
        UniqueConstraint("source_node_uid", "event_uid", name="uq_sync_inbox_source_event"),
        Index("uq_sync_inbox_source_event_id", "source_node_uid", "source_event_id", unique=True),
        CheckConstraint("status IN ('received', 'applied', 'conflict', 'rejected')", name="ck_sync_inbox_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_node_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    source_event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    sync_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    payload_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="received", nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SyncPeer(Base):
    """A mutually registered sync node with a one-way stored bearer-token hash."""
    __tablename__ = "sync_peers"
    __table_args__ = (
        UniqueConstraint("peer_node_uid", name="uq_sync_peer_node_uid"),
        UniqueConstraint("token_hash", name="uq_sync_peer_token_hash"),
        CheckConstraint("allow_push OR allow_pull", name="ck_sync_peer_has_scope"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    peer_node_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    allow_push: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allow_pull: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    remote_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    outbound_token_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    transport_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    transport_failure_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    transport_last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transport_last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transport_last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SyncCursor(Base):
    """Independent push/pull checkpoint for each remote peer."""
    __tablename__ = "sync_cursors"
    __table_args__ = (
        UniqueConstraint("peer_node_uid", "direction", name="uq_sync_cursor_peer_direction"),
        CheckConstraint("direction IN ('push', 'pull')", name="ck_sync_cursor_direction"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    peer_node_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    last_event_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_offered_event_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class SyncConflict(Base):
    """Stores both immutable conflict sides until an authorized manager resolves them."""
    __tablename__ = "sync_conflicts"
    __table_args__ = (
        UniqueConstraint("conflict_uid", name="uq_sync_conflict_uid"),
        CheckConstraint("status IN ('open', 'resolved', 'rejected')", name="ck_sync_conflict_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conflict_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    sync_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    local_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    remote_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    local_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    remote_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="open", nullable=False)
    resolution: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SyncTombstone(Base):
    """Deletion markers are retained until every configured peer acknowledges them."""
    __tablename__ = "sync_tombstones"
    __table_args__ = (
        UniqueConstraint("entity_type", "sync_uid", "revision", name="uq_sync_tombstone_revision"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    sync_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    source_node_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InvoiceStockReturn(Base):
    """An explicitly approved physical return against an invoice stock movement."""
    __tablename__ = "invoice_stock_returns"
    __table_args__ = (
        UniqueConstraint("return_code", name="uq_invoice_stock_returns_code"),
        UniqueConstraint("idempotency_key", name="uq_invoice_stock_returns_idempotency"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_invoice_stock_returns_reason"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    return_code: Mapped[str] = mapped_column(String(24), nullable=False)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class InvoiceStockReturnLine(Base):
    """An immutable disposition for a quantity previously sold from one exact batch."""
    __tablename__ = "invoice_stock_return_lines"
    __table_args__ = (
        UniqueConstraint("return_id", "source_movement_id", name="uq_invoice_stock_return_movement"),
        CheckConstraint("quantity > 0", name="ck_invoice_stock_return_line_quantity"),
        CheckConstraint(
            "condition IN ('unopened_intact', 'opened_or_damaged', 'temperature_excursion', 'expired')",
            name="ck_invoice_stock_return_line_condition",
        ),
        CheckConstraint(
            "disposition IN ('restock', 'quarantine', 'discard')",
            name="ck_invoice_stock_return_line_disposition",
        ),
        CheckConstraint(
            "(disposition = 'restock' AND condition = 'unopened_intact' AND adjustment_id IS NOT NULL) OR "
            "(disposition IN ('quarantine', 'discard') AND adjustment_id IS NULL)",
            name="ck_invoice_stock_return_line_adjustment",
        ),
        Index("ix_invoice_stock_return_lines_source_movement", "source_movement_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    return_id: Mapped[int] = mapped_column(ForeignKey("invoice_stock_returns.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_item_id: Mapped[int] = mapped_column(ForeignKey("invoice_items.id", ondelete="RESTRICT"), nullable=False, index=True)
    source_movement_id: Mapped[int] = mapped_column(ForeignKey("stock_movements.id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    condition: Mapped[str] = mapped_column(String(32), nullable=False)
    disposition: Mapped[str] = mapped_column(String(12), nullable=False)
    adjustment_id: Mapped[int | None] = mapped_column(ForeignKey("inventory_adjustments.id", ondelete="RESTRICT"), nullable=True)
