"""
FastAPI endpoints for invoice upload and retrieval.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, delete
import shutil
from pathlib import Path

from backend.database import get_db
from backend.models.invoice import InvoiceRecord
from backend.models.workflow import WorkflowTransition, ManualReview
from backend.models.audit import AuditEvent
from backend.models.vendor import PurchaseOrder
from backend.services.ingestion import ingest_invoice
from backend.workflow.processor import process_invoice
from backend.schemas.decision import InvoiceUploadResponse, InvoiceStatusResponse

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Invoices"])
SAMPLE_INVOICES_DIR = Path(__file__).resolve().parent.parent.parent / "sample_data" / "invoices"


def _resolve_sample_pdf(filename: str) -> Path:
    """Safely resolve a sample PDF inside SAMPLE_INVOICES_DIR."""
    safe_name = Path(filename).name
    if safe_name != filename or not safe_name.lower().endswith(".pdf"):
        raise HTTPException(400, "Invalid sample PDF filename.")
    target = SAMPLE_INVOICES_DIR / safe_name
    if not target.is_file():
        raise HTTPException(404, f"Sample PDF '{safe_name}' not found.")
    return target


@router.post("/invoices/upload", response_model=InvoiceUploadResponse)
async def upload_invoice(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a PDF invoice. Returns processing_id immediately.
    Background processing starts asynchronously.
    """
    if not file.filename:
        raise HTTPException(400, "No filename provided.")

    try:
        file_bytes = await file.read()
        response = await ingest_invoice(
            db,
            file_bytes=file_bytes,
            original_filename=file.filename,
            content_type=file.content_type or "application/pdf",
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.exception("Upload failed: %s", e)
        raise HTTPException(500, f"Upload failed: {str(e)}")

    # Launch background processing (non-blocking)
    asyncio.create_task(process_invoice(response.processing_id))

    return response


@router.get("/invoices/samples")
async def list_sample_invoices():
    """List built-in sample PDFs available in sample_data/invoices/ for testing."""
    if not SAMPLE_INVOICES_DIR.is_dir():
        return {"samples": []}

    samples = []
    for path in sorted(SAMPLE_INVOICES_DIR.glob("*.pdf"), key=lambda p: p.name.lower()):
        label = path.stem.replace("_", " ").title()
        samples.append({
            "filename": path.name,
            "label": label,
            "size_bytes": path.stat().st_size,
        })
    return {"samples": samples}


@router.get("/invoices/samples/{filename}/pdf")
async def preview_sample_invoice_pdf(filename: str):
    """Preview a built-in sample PDF inline in the browser."""
    target = _resolve_sample_pdf(filename)
    return FileResponse(
        str(target),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{target.name}"'},
    )


@router.post("/invoices/samples/{filename}/run", response_model=InvoiceUploadResponse)
async def run_sample_invoice(
    filename: str,
    db: AsyncSession = Depends(get_db),
):
    """Ingest and process a built-in sample PDF through the full pipeline."""
    target = _resolve_sample_pdf(filename)
    try:
        file_bytes = target.read_bytes()
        response = await ingest_invoice(
            db,
            file_bytes=file_bytes,
            original_filename=target.name,
            content_type="application/pdf",
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.exception("Sample run failed for %s: %s", filename, e)
        raise HTTPException(500, f"Sample run failed: {str(e)}")

    asyncio.create_task(process_invoice(response.processing_id))
    return response


@router.get("/invoices/{processing_id}/status", response_model=InvoiceStatusResponse)
async def get_invoice_status(
    processing_id: str,
    db: AsyncSession = Depends(get_db),
):
    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise HTTPException(404, f"Invoice {processing_id} not found.")

    return InvoiceStatusResponse(
        processing_id=invoice.processing_id,
        workflow_state=invoice.workflow_state,
        doc_type=invoice.doc_type,
        invoice_number=invoice.invoice_number,
        vendor_name=invoice.extracted_vendor_name,
        total_amount=float(invoice.total_amount) if invoice.total_amount else None,
        currency=invoice.currency,
        created_at=invoice.created_at,
        updated_at=invoice.updated_at,
        last_error=invoice.last_error,
    )


@router.get("/invoices/{processing_id}")
async def get_invoice_detail(
    processing_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Full invoice record including all stage results."""
    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise HTTPException(404, f"Invoice {processing_id} not found.")

    # Get workflow history
    transitions = (
        await db.execute(
            select(WorkflowTransition)
            .where(WorkflowTransition.processing_id == processing_id)
            .order_by(WorkflowTransition.started_at)
        )
    ).scalars().all()

    return {
        "processing_id": invoice.processing_id,
        "file_hash": invoice.file_hash,
        "original_filename": invoice.original_filename,
        "file_size_bytes": invoice.file_size_bytes,
        "doc_type": invoice.doc_type,
        "workflow_state": invoice.workflow_state,
        "retry_count": invoice.retry_count,
        "last_error": invoice.last_error,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
        "total_amount": float(invoice.total_amount) if invoice.total_amount else None,
        "currency": invoice.currency,
        "extracted_vendor_name": invoice.extracted_vendor_name,
        "extracted_po_number": invoice.extracted_po_number,
        "matched_po_id": invoice.matched_po_id,
        "matched_vendor_id": invoice.matched_vendor_id,
        "extracted_data": invoice.extracted_data,
        "validation_results": invoice.validation_results,
        "po_match_result": invoice.po_match_result,
        "duplicate_result": invoice.duplicate_result,
        "decision": invoice.decision,
        "created_at": invoice.created_at.isoformat(),
        "updated_at": invoice.updated_at.isoformat(),
        "workflow_history": [
            {
                "stage": t.stage_name,
                "from_state": t.from_state,
                "to_state": t.to_state,
                "status": t.status,
                "duration_ms": t.duration_ms,
                "started_at": t.started_at.isoformat() if t.started_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                "error_detail": t.error_detail,
            }
            for t in transitions
        ],
    }


@router.get("/invoices/{processing_id}/pdf")
async def get_invoice_pdf(
    processing_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Stream the original uploaded PDF."""
    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise HTTPException(404, "Invoice not found.")

    from pathlib import Path
    pdf_path = Path(invoice.file_path)
    if not pdf_path.exists():
        raise HTTPException(404, "PDF file not found on disk.")

    # Omit `filename=` so Starlette does NOT set `Content-Disposition: attachment`
    # (which forces a file download). Use `inline` so browsers render the PDF in-page.
    safe_name = Path(invoice.original_filename).name.replace('"', "")
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@router.get("/invoices")
async def list_invoices(
    state: Optional[str] = Query(None, description="Filter by workflow state"),
    vendor: Optional[str] = Query(None, description="Filter by vendor name (partial match)"),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """List invoices with optional filters."""
    query = select(InvoiceRecord).order_by(InvoiceRecord.created_at.desc())

    if state:
        query = query.where(InvoiceRecord.workflow_state == state.upper())
    if vendor:
        query = query.where(InvoiceRecord.extracted_vendor_name.ilike(f"%{vendor}%"))

    total = await db.scalar(select(func.count()).select_from(InvoiceRecord))
    invoices = (await db.execute(query.offset(offset).limit(limit))).scalars().all()

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "invoices": [
            {
                "processing_id": inv.processing_id,
                "workflow_state": inv.workflow_state,
                "invoice_number": inv.invoice_number,
                "vendor_name": inv.extracted_vendor_name,
                "total_amount": float(inv.total_amount) if inv.total_amount else None,
                "currency": inv.currency,
                "doc_type": inv.doc_type,
                "created_at": inv.created_at.isoformat(),
                "updated_at": inv.updated_at.isoformat(),
            }
            for inv in invoices
        ],
    }


@router.delete("/invoices/{processing_id}")
async def delete_invoice(
    processing_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Delete an invoice and its associated files, audit logs, and workflow history.
    If the invoice was APPROVED and consumed a PO balance, the balance is restored.
    """
    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise HTTPException(404, f"Invoice {processing_id} not found.")

    # Revert PO deduction if the invoice was approved
    if invoice.workflow_state == "APPROVED" and invoice.matched_po_id and invoice.total_amount:
        po = await db.scalar(
            select(PurchaseOrder).where(PurchaseOrder.po_id == invoice.matched_po_id)
        )
        if po:
            amt = float(invoice.total_amount)
            po.remaining_balance = float(po.remaining_balance) + amt
            po.previously_invoiced = max(0.0, float(po.previously_invoiced) - amt)
            po.previously_approved = max(0.0, float(po.previously_approved) - amt)
            if po.remaining_balance >= float(po.approved_amount):
                po.status = "OPEN"
            else:
                po.status = "PARTIALLY_INVOICED"

    # Delete related workflow transitions, manual reviews, audit events
    await db.execute(delete(WorkflowTransition).where(WorkflowTransition.processing_id == processing_id))
    await db.execute(delete(ManualReview).where(ManualReview.processing_id == processing_id))
    await db.execute(delete(AuditEvent).where(AuditEvent.processing_id == processing_id))

    # Delete file from disk
    if invoice.file_path:
        file_p = Path(invoice.file_path)
        if file_p.exists():
            try:
                if file_p.parent.name == processing_id:
                    shutil.rmtree(file_p.parent, ignore_errors=True)
                else:
                    file_p.unlink(missing_ok=True)
            except Exception as e:
                logger.warning("Failed to remove invoice file %s: %s", invoice.file_path, e)

    # Delete invoice record
    await db.delete(invoice)
    await db.commit()
    logger.info("Deleted invoice %s and associated resources", processing_id)

    return {"message": "Invoice deleted successfully", "processing_id": processing_id}

