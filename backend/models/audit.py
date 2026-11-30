"""
Audit event model — immutable record of every important operation.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    processing_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoice_records.processing_id"), nullable=True, index=True
    )
    # event_type: INVOICE_RECEIVED | EXTRACTION_COMPLETE | VALIDATION_COMPLETE |
    #              PO_MATCHED | DUPLICATE_DETECTED | DECISION_MADE |
    #              MANUAL_REVIEW_SUBMITTED | PO_BALANCE_UPDATED | SYSTEM_ERROR
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="SYSTEM")
    event_data: Mapped[dict] = mapped_column(JSON, default=dict)
    policy_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0.0")
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), index=True)

    invoice: Mapped["InvoiceRecord | None"] = relationship(back_populates="audit_events")  # type: ignore[name-defined]
