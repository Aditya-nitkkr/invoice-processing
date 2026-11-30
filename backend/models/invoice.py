"""
SQLAlchemy ORM model for the central invoice processing record.
One row per uploaded invoice PDF.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class InvoiceRecord(Base):
    __tablename__ = "invoice_records"

    # ── Identity ────────────────────────────────────────────────────────────
    processing_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # doc_type: MACHINE_READABLE | SCANNED | MIXED | UNKNOWN
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")

    # ── Workflow ─────────────────────────────────────────────────────────────
    workflow_state: Mapped[str] = mapped_column(String(32), nullable=False, default="RECEIVED", index=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── Extracted data (JSON blob — schema enforced by Pydantic) ─────────────
    extracted_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # ── Convenience denormalized columns (from extraction) ───────────────────
    invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    invoice_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    total_amount: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    extracted_vendor_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    extracted_po_number: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # ── Stage results (JSON blobs) ────────────────────────────────────────────
    validation_results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    po_match_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    duplicate_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    decision: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # ── Matched records ───────────────────────────────────────────────────────
    matched_po_id: Mapped[str | None] = mapped_column(
        ForeignKey("purchase_orders.po_id"), nullable=True, index=True
    )
    matched_vendor_id: Mapped[str | None] = mapped_column(
        ForeignKey("vendors.vendor_id"), nullable=True, index=True
    )

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    # ── Relationships ─────────────────────────────────────────────────────────
    matched_po: Mapped["PurchaseOrder | None"] = relationship(back_populates="invoices")  # type: ignore[name-defined]
    matched_vendor: Mapped["Vendor | None"] = relationship(back_populates="invoices")  # type: ignore[name-defined]
    workflow_history: Mapped[list["WorkflowTransition"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")  # type: ignore[name-defined]
    manual_reviews: Mapped[list["ManualReview"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")  # type: ignore[name-defined]
    audit_events: Mapped[list["AuditEvent"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")  # type: ignore[name-defined]

    # ── Constraints ───────────────────────────────────────────────────────────
    # Business-level duplicate prevention (applied only for active invoices)
    __table_args__ = (
        UniqueConstraint(
            "file_hash",
            name="uq_file_hash",
        ),
    )
