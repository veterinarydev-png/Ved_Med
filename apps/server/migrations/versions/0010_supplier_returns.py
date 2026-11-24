"""Add supplier returns and supplier credit notes.

Revision ID: 0010_supplier_returns
Revises: 0009_inventory_stock
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa


revision = "0010_supplier_returns"
down_revision = "0009_inventory_stock"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "supplier_returns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("return_code", sa.String(length=24), nullable=False),
        sa.Column("supplier", sa.String(length=180), nullable=False),
        sa.Column("credit_note_number", sa.String(length=120), nullable=True),
        sa.Column("reason", sa.String(length=480), nullable=False),
        sa.Column("total_credit", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="issued", nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("return_code", name="uq_supplier_returns_return_code"),
        sa.CheckConstraint("total_credit >= 0", name="ck_supplier_return_total_credit"),
    )
    op.create_index("ix_supplier_returns_supplier", "supplier_returns", ["supplier"])
    op.create_index("ix_supplier_returns_created_at", "supplier_returns", ["created_at"])

    op.create_table(
        "supplier_return_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("supplier_return_id", sa.Integer(), sa.ForeignKey("supplier_returns.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("adjustment_id", sa.Integer(), sa.ForeignKey("inventory_adjustments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sku", sa.String(length=48), nullable=False),
        sa.Column("item_name", sa.String(length=180), nullable=False),
        sa.Column("batch_number", sa.String(length=100), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("credit_total", sa.Numeric(12, 2), nullable=False),
        sa.UniqueConstraint("supplier_return_id", "batch_id", name="uq_supplier_return_batch"),
        sa.UniqueConstraint("adjustment_id", name="uq_supplier_return_adjustment"),
        sa.CheckConstraint("quantity > 0", name="ck_supplier_return_line_quantity"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_supplier_return_line_unit_cost"),
        sa.CheckConstraint("credit_total >= 0", name="ck_supplier_return_line_credit_total"),
    )
    op.create_index("ix_supplier_return_lines_supplier_return_id", "supplier_return_lines", ["supplier_return_id"])
    op.create_index("ix_supplier_return_lines_batch_id", "supplier_return_lines", ["batch_id"])


def downgrade():
    op.drop_index("ix_supplier_return_lines_batch_id", table_name="supplier_return_lines")
    op.drop_index("ix_supplier_return_lines_supplier_return_id", table_name="supplier_return_lines")
    op.drop_table("supplier_return_lines")
    op.drop_index("ix_supplier_returns_created_at", table_name="supplier_returns")
    op.drop_index("ix_supplier_returns_supplier", table_name="supplier_returns")
    op.drop_table("supplier_returns")
