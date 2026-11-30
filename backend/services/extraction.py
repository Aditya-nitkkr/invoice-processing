"""
Extraction service: orchestrates PyMuPDF/OCR → Gemini LLM → Pydantic validation.
Updates the invoice record with extracted data and advances workflow state.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.models.invoice import InvoiceRecord
from backend.models.workflow import WorkflowTransition
from backend.schemas.invoice_extraction import InvoiceExtraction
from backend.workflow.states import WorkflowState
from backend.audit.logger import log_event
from document_processor.ingestion.file_handler import extract_text_best_effort
from document_processor.ocr.tesseract_ocr import ocr_pdf
from document_processor.extraction.local_llm_extractor import extract_invoice_with_llm

logger = logging.getLogger(__name__)


async def run_extraction(
    db: AsyncSession,
    processing_id: str,
) -> InvoiceExtraction:
    """
    Full extraction pipeline for one invoice:
    1. Load invoice record from DB
    2. Extract text (PyMuPDF or OCR depending on doc_type)
    3. Call Gemini for structured extraction
    4. Persist results and advance state

    Returns the InvoiceExtraction model.
    Raises on unrecoverable errors (caller handles retry/FAILED state).
    """
    start_time = datetime.utcnow()

    # Load invoice
    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise ValueError(f"Invoice not found: {processing_id}")

    # Advance state to EXTRACTING
    invoice.workflow_state = WorkflowState.EXTRACTING.value
    invoice.updated_at = datetime.utcnow()
    db.add(WorkflowTransition(
        processing_id=processing_id,
        from_state=WorkflowState.RECEIVED.value,
        to_state=WorkflowState.EXTRACTING.value,
        stage_name="EXTRACTION_START",
        status="SUCCESS",
        started_at=start_time,
        completed_at=start_time,
    ))
    await db.commit()

    pdf_path = Path(invoice.file_path)
    doc_type = invoice.doc_type
    page_details: list[dict] = []
    combined_text = ""

    # ── Step 1: Text Extraction ──────────────────────────────────────────────
    if doc_type in ("MACHINE_READABLE", "MIXED", "UNKNOWN"):
        logger.info("Running PyMuPDF/pdfplumber extraction for %s", processing_id)
        combined_text, page_details = extract_text_best_effort(pdf_path)

    if doc_type in ("SCANNED", "MIXED") or len(combined_text.strip()) < 100:
        logger.info("Running OCR for %s (doc_type=%s)", processing_id, doc_type)
        ocr_pages = ocr_pdf(pdf_path)
        if ocr_pages:
            # Merge OCR results with existing page_details
            ocr_text = "\n\n".join(p["text"] for p in ocr_pages if p["text"])
            if len(ocr_text) > len(combined_text):
                combined_text = ocr_text
                page_details = [
                    {
                        "page": p["page"],
                        "text": p["text"],
                        "confidence": p.get("confidence"),
                        "source": "ocr",
                    }
                    for p in ocr_pages
                ]
            logger.info(
                "OCR complete. Pages: %d, avg confidence: %.2f",
                len(ocr_pages),
                sum(p.get("confidence", 0) for p in ocr_pages) / max(len(ocr_pages), 1),
            )

    if not combined_text.strip():
        # Nothing extracted — could be encrypted or corrupted
        invoice.workflow_state = WorkflowState.FAILED.value
        invoice.last_error = "No text could be extracted from the PDF. The file may be encrypted, corrupted, or completely image-based without OCR support."
        invoice.updated_at = datetime.utcnow()
        db.add(WorkflowTransition(
            processing_id=processing_id,
            from_state=WorkflowState.EXTRACTING.value,
            to_state=WorkflowState.FAILED.value,
            stage_name="TEXT_EXTRACTION",
            status="FAILED",
            error_detail=invoice.last_error,
            started_at=start_time,
            completed_at=datetime.utcnow(),
        ))
        await db.commit()
        raise ValueError(invoice.last_error)

    # ── Step 2: Local Open-Source LLM Structured Extraction ─────────────────
    logger.info("Sending %d chars to regex+LLM extractor", len(combined_text))
    try:
        extraction = await extract_invoice_with_llm(combined_text, page_details, doc_type)
    except Exception as e:
        # Extraction failed — mark as FAILED with a helpful error message
        invoice.workflow_state = WorkflowState.FAILED.value
        invoice.last_error = f"Extraction failed: {str(e)[:500]}"
        invoice.updated_at = datetime.utcnow()
        db.add(WorkflowTransition(
            processing_id=processing_id,
            from_state=WorkflowState.EXTRACTING.value,
            to_state=WorkflowState.FAILED.value,
            stage_name="LLM_EXTRACTION",
            status="FAILED",
            error_detail=invoice.last_error,
            started_at=start_time,
            completed_at=datetime.utcnow(),
        ))
        await db.commit()
        raise

    # ── Step 3: Persist Results ──────────────────────────────────────────────
    extraction_dict = extraction.model_dump()
    invoice.extracted_data = extraction_dict
    invoice.workflow_state = WorkflowState.EXTRACTED.value
    invoice.updated_at = datetime.utcnow()

    # Denormalize critical fields for fast DB queries
    invoice.invoice_number = (
        str(extraction.invoice_number.value)
        if extraction.invoice_number.value is not None else None
    )
    invoice.total_amount = (
        float(extraction.total_amount.value)
        if extraction.total_amount.value is not None else None
    )
    invoice.currency = (
        str(extraction.currency.value)
        if extraction.currency.value is not None else None
    )
    invoice.extracted_vendor_name = (
        str(extraction.vendor_name.value)
        if extraction.vendor_name.value is not None else None
    )
    invoice.extracted_po_number = (
        str(extraction.po_number.value)
        if extraction.po_number.value is not None else None
    )

    # Parse invoice date
    if extraction.invoice_date.value:
        try:
            from dateutil import parser as dateutil_parser
            invoice.invoice_date = dateutil_parser.parse(str(extraction.invoice_date.value))
        except Exception:
            pass

    end_time = datetime.utcnow()
    duration_ms = int((end_time - start_time).total_seconds() * 1000)

    db.add(WorkflowTransition(
        processing_id=processing_id,
        from_state=WorkflowState.EXTRACTING.value,
        to_state=WorkflowState.EXTRACTED.value,
        stage_name="LLM_EXTRACTION",
        status="SUCCESS",
        stage_result={
            "invoice_number": invoice.invoice_number,
            "vendor_name": invoice.extracted_vendor_name,
            "total_amount": invoice.total_amount,
            "currency": invoice.currency,
            "line_items_count": len(extraction.line_items),
            "warnings": extraction.extraction_warnings,
        },
        duration_ms=duration_ms,
        started_at=start_time,
        completed_at=end_time,
    ))

    await log_event(
        db,
        event_type="EXTRACTION_COMPLETE",
        processing_id=processing_id,
        event_data={
            "doc_type": doc_type,
            "invoice_number": invoice.invoice_number,
            "vendor_name": invoice.extracted_vendor_name,
            "total_amount": invoice.total_amount,
            "extraction_warnings": extraction.extraction_warnings,
            "duration_ms": duration_ms,
        },
    )

    await db.commit()
    logger.info("Extraction complete for %s in %dms", processing_id, duration_ms)
    return extraction
