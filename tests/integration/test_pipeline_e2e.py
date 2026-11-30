"""
End-to-end pipeline integration tests with mocked LLM extraction.
Uses an isolated temporary SQLite database per test so runs are 100% deterministic.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.database import Base
from backend.models.invoice import InvoiceRecord
from backend.models.vendor import PurchaseOrder
from backend.models.workflow import ManualReview
from backend.repositories.vendor_repo import seed_sample_data
from backend.schemas.invoice_extraction import (
    ExtractedField,
    InvoiceExtraction,
    LineItem,
    TaxDetail,
)
from backend.services.ingestion import ingest_invoice
from backend.workflow import processor
from backend.workflow.states import WorkflowState


@pytest_asyncio.fixture
async def isolated_db(tmp_path, monkeypatch):
    """Create a fresh SQLite DB in tmp_path and patch AsyncSessionLocal + upload_dir."""
    db_file = tmp_path / "test_e2e.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
        autocommit=False,
    )

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestSessionLocal() as db:
        await seed_sample_data(db)

    monkeypatch.setattr(processor, "AsyncSessionLocal", TestSessionLocal)
    monkeypatch.setattr("backend.services.ingestion.settings.upload_dir", tmp_path / "uploads")

    yield TestSessionLocal

    await test_engine.dispose()


def _make_clean_extraction(
    invoice_number: str | None = "INV-E2E-001",
    vendor_name: str = "Acme Supplies Pvt Ltd",
    vendor_gstin: str | None = "29AAAAA1234A1Z5",
    po_number: str | None = "PO-2026-001",
    subtotal: float = 10000.0,
    tax_amount: float = 1800.0,
    total: float = 11800.0,
) -> InvoiceExtraction:
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return InvoiceExtraction(
        invoice_number=ExtractedField(value=invoice_number, confidence=0.98, page_number=1),
        invoice_date=ExtractedField(value=today_str, confidence=0.98, page_number=1),
        vendor_name=ExtractedField(value=vendor_name, confidence=0.98, page_number=1),
        vendor_gstin=ExtractedField(value=vendor_gstin, confidence=0.95, page_number=1),
        po_number=ExtractedField(value=po_number, confidence=0.95, page_number=1),
        currency=ExtractedField(value="INR", confidence=0.99, page_number=1),
        line_items=[
            LineItem(description="Office Chair", quantity=10, unit_price=subtotal / 10, line_total=subtotal),
        ],
        subtotal=ExtractedField(value=subtotal, confidence=0.98, page_number=1),
        tax_details=[TaxDetail(tax_type="GST", tax_rate=18.0, tax_amount=tax_amount)],
        total_amount=ExtractedField(value=total, confidence=0.98, page_number=1),
        tax_inclusive=False,
    )


@pytest.mark.asyncio
async def test_e2e_clean_approval_and_po_deduction(isolated_db):
    async with isolated_db() as db:
        po_before = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == "PO-2026-001"))
        initial_balance = float(po_before.remaining_balance)

    pdf_bytes = Path("sample_data/invoices/01_clean_valid_invoice.pdf").read_bytes()

    async with isolated_db() as db:
        up = await ingest_invoice(
            db,
            file_bytes=pdf_bytes,
            original_filename="01_clean_valid_invoice.pdf",
            content_type="application/pdf",
        )

    extraction = _make_clean_extraction(invoice_number="INV-E2E-CLEAN-001")

    with patch(
        "backend.services.extraction.extract_invoice_with_llm",
        new=AsyncMock(return_value=extraction),
    ):
        await processor.process_invoice(up.processing_id)

    async with isolated_db() as db:
        inv = await db.scalar(
            select(InvoiceRecord).where(InvoiceRecord.processing_id == up.processing_id)
        )
        assert inv is not None
        assert inv.workflow_state == WorkflowState.APPROVED.value, inv.decision
        assert inv.matched_po_id == "PO-2026-001"
        assert inv.decision["outcome"] == "APPROVE"

        po_after = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == "PO-2026-001"))
        assert float(po_after.remaining_balance) == pytest.approx(initial_balance - 11800.0, abs=0.01)


@pytest.mark.asyncio
async def test_e2e_missing_invoice_number_review_and_resume(isolated_db):
    pdf_bytes = Path("sample_data/invoices/02_missing_invoice_number.pdf").read_bytes()

    async with isolated_db() as db:
        up = await ingest_invoice(
            db,
            file_bytes=pdf_bytes,
            original_filename="02_missing_invoice_number.pdf",
            content_type="application/pdf",
        )

    extraction = _make_clean_extraction(
        invoice_number=None,
        vendor_name="Global Office Solutions",
        vendor_gstin="07CCCCC9012C3Z7",
        po_number="PO-2026-003",
        subtotal=5000.0,
        tax_amount=900.0,
        total=5900.0,
    )

    with patch(
        "backend.services.extraction.extract_invoice_with_llm",
        new=AsyncMock(return_value=extraction),
    ):
        await processor.process_invoice(up.processing_id)

    # Should pause at NEEDS_REVIEW because invoice_number is missing
    async with isolated_db() as db:
        inv = await db.scalar(
            select(InvoiceRecord).where(InvoiceRecord.processing_id == up.processing_id)
        )
        assert inv.workflow_state == WorkflowState.NEEDS_REVIEW.value

        # Simulate human correction (preserving original value in ManualReview)
        corrected_num = "GOS-FIXED-001"
        extracted = dict(inv.extracted_data)
        extracted["invoice_number"] = {
            "value": corrected_num,
            "corrected": True,
            "original_value": None,
            "corrected_by": "ap_tester",
            "extraction_method": "manual_correction",
        }
        inv.extracted_data = extracted
        inv.invoice_number = corrected_num
        db.add(ManualReview(
            processing_id=up.processing_id,
            field_name="invoice_number",
            original_value=None,
            corrected_value=corrected_num,
            reviewer_id="ap_tester",
            correction_reason="Supplied missing invoice number from scan",
        ))
        await db.commit()

    await processor.resume_after_review(up.processing_id)

    async with isolated_db() as db:
        inv = await db.scalar(
            select(InvoiceRecord).where(InvoiceRecord.processing_id == up.processing_id)
        )
        assert inv.workflow_state == WorkflowState.APPROVED.value, inv.decision
        assert inv.decision["outcome"] == "APPROVE"


@pytest.mark.asyncio
async def test_e2e_crash_recovery_resumes_in_flight_invoice(isolated_db):
    extraction = _make_clean_extraction(
        invoice_number="INV-CRASH-001",
        vendor_name="Global Office Solutions",
        vendor_gstin="07CCCCC9012C3Z7",
        po_number="PO-2026-003",
        subtotal=2000.0,
        tax_amount=360.0,
        total=2360.0,
    )

    pid = "INV-CRASH-RECOVERY-01"
    async with isolated_db() as db:
        inv = InvoiceRecord(
            processing_id=pid,
            file_hash="crash_hash_001",
            original_filename="crash.pdf",
            file_path="sample_data/invoices/01_clean_valid_invoice.pdf",
            file_size_bytes=1024,
            doc_type="MACHINE_READABLE",
            workflow_state=WorkflowState.VALIDATED.value,
            extracted_data=extraction.model_dump(),
            invoice_number=extraction.invoice_number.value,
            invoice_date=datetime.now(timezone.utc),
            total_amount=2360.0,
            currency="INR",
            extracted_vendor_name="Global Office Solutions",
            extracted_po_number="PO-2026-003",
        )
        db.add(inv)
        await db.commit()

    recovered = await processor.recover_unfinished_invoices()
    assert pid in recovered

    # Wait for background recovery task to finish
    for _ in range(20):
        await asyncio.sleep(0.1)
        async with isolated_db() as db:
            inv = await db.scalar(select(InvoiceRecord).where(InvoiceRecord.processing_id == pid))
            if inv.workflow_state in (WorkflowState.APPROVED.value, WorkflowState.NEEDS_REVIEW.value, WorkflowState.REJECTED.value):
                break

    async with isolated_db() as db:
        inv = await db.scalar(select(InvoiceRecord).where(InvoiceRecord.processing_id == pid))
        assert inv.workflow_state == WorkflowState.APPROVED.value, inv.decision
