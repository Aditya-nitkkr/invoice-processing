"""
SQLAlchemy ORM models for vendors and purchase orders.
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class Vendor(Base):
    __tablename__ = "vendors"

    vendor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    aliases: Mapped[list] = mapped_column(JSON, default=list)  # list[str]
    gstin: Mapped[str | None] = mapped_column(String(20), nullable=True, unique=True, index=True)
    # approval_status: APPROVED | UNAPPROVED | BLOCKED | PENDING
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False, default="APPROVED")
    registration_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    payment_terms: Mapped[str | None] = mapped_column(String(128), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(256), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    purchase_orders: Mapped[list["PurchaseOrder"]] = relationship(back_populates="vendor")
    invoices: Mapped[list["InvoiceRecord"]] = relationship(back_populates="matched_vendor")  # type: ignore[name-defined]


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    po_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.vendor_id"), nullable=False, index=True)
    # status: OPEN | CLOSED | CANCELLED | PARTIALLY_INVOICED
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    approved_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    line_items: Mapped[list] = mapped_column(JSON, default=list)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), default=0.0)
    tax_rate: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    previously_invoiced: Mapped[float] = mapped_column(Numeric(18, 4), default=0.0)
    previously_approved: Mapped[float] = mapped_column(Numeric(18, 4), default=0.0)
    remaining_balance: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    po_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expiry_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    policy_version: Mapped[str] = mapped_column(String(16), default="1.0.0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    vendor: Mapped["Vendor"] = relationship(back_populates="purchase_orders")
    invoices: Mapped[list["InvoiceRecord"]] = relationship(back_populates="matched_po")  # type: ignore[name-defined]
