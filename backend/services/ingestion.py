"""
Ingestion service: handles file upload → storage → hash → classify → persist.
This is the first stage of the workflow. It is idempotent via file_hash uniqueness.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.config import get_settings
from backend.models.invoice import InvoiceRecord
from backend.models.workflow import WorkflowTransition
from backend.schemas.decision import InvoiceUploadResponse
from backend.utils.hash_utils import sha256_bytes, generate_processing_id
from backend.workflow.states import WorkflowState
from backend.audit.logger import log_event
from document_processor.classification.classifier import classify_pdf

logger = logging.getLogger(__name__)
settings = get_settings()


async def ingest_invoice(
    db: AsyncSession,
    *,
    file_bytes: bytes,
    original_filename: str,
    content_type: str,
) -> InvoiceUploadResponse:
    """
    Validate, store, hash, and register an uploaded invoice PDF.

    Returns InvoiceUploadResponse with the processing_id.
    Raises ValueError for invalid files, IntegrityError for exact duplicates.
    """
    # 1. Validate file type
    if content_type not in ["application/pdf", "application/octet-stream"]:
        if not original_filename.lower().endswith(".pdf"):
            raise ValueError(f"Unsupported file type: {content_type}. Only PDF files are accepted.")

    # 2. Validate file size
    max_bytes = settings.max_file_size_bytes
    if len(file_bytes) > max_bytes:
        raise ValueError(
            f"File too large: {len(file_bytes) / 1024 / 1024:.1f} MB. "
            f"Maximum allowed: {settings.max_file_size_mb} MB."
        )

    if len(file_bytes) < 100:
        raise ValueError("File appears to be empty or corrupt.")

    # 3. Compute SHA-256 hash BEFORE writing to disk
    file_hash = sha256_bytes(file_bytes)

    # 4. Check for exact duplicate by hash
    existing = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.file_hash == file_hash)
    )
    if existing:
        logger.warning(
            "Exact duplicate upload detected: hash=%s existing_id=%s",
            file_hash,
            existing.processing_id,
        )
        raise ValueError(
            f"This exact file was already uploaded. "
            f"Existing processing ID: {existing.processing_id} "
            f"(state: {existing.workflow_state})"
        )

    # 5. Generate processing ID
    processing_id = generate_processing_id()

    # 6. Store file on disk
    upload_dir = settings.upload_dir / processing_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_filename = Path(original_filename).name  # strip any path traversal
    file_path = upload_dir / safe_filename
    file_path.write_bytes(file_bytes)
    logger.info("Stored invoice PDF: %s (%d bytes)", file_path, len(file_bytes))

    # 7. Classify PDF (machine-readable vs scanned)
    doc_type = classify_pdf(file_path)
    logger.info("Document type: %s", doc_type)

    # 8. Persist invoice record
    invoice = InvoiceRecord(
        processing_id=processing_id,
        file_hash=file_hash,
        original_filename=original_filename,
        file_path=str(file_path),
        file_size_bytes=len(file_bytes),
        doc_type=doc_type,
        workflow_state=WorkflowState.RECEIVED.value,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(invoice)

    # 9. Record workflow transition
    transition = WorkflowTransition(
        processing_id=processing_id,
        from_state=None,
        to_state=WorkflowState.RECEIVED.value,
        stage_name="INGESTION",
        status="SUCCESS",
        stage_result={
            "file_hash": file_hash,
            "doc_type": doc_type,
            "file_size_bytes": len(file_bytes),
        },
        started_at=datetime.utcnow(),
        completed_at=datetime.utcnow(),
    )
    db.add(transition)

    await db.flush()

    # 10. Audit log
    await log_event(
        db,
        event_type="INVOICE_RECEIVED",
        processing_id=processing_id,
        event_data={
            "original_filename": original_filename,
            "file_hash": file_hash,
            "doc_type": doc_type,
            "file_size_bytes": len(file_bytes),
        },
    )

    await db.commit()

    return InvoiceUploadResponse(
        processing_id=processing_id,
        status=WorkflowState.RECEIVED.value,
        message=f"Invoice received. Document type: {doc_type}. Processing started.",
        file_hash=file_hash,
    )
