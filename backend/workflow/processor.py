"""
Workflow orchestrator — coordinates all processing stages in sequence.
Recoverable: picks up from last committed state on restart.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.models.invoice import InvoiceRecord
from backend.models.workflow import WorkflowTransition
from backend.workflow.states import WorkflowState
from backend.services.extraction import run_extraction
from backend.services.validation import run_validation
from backend.services.vendor_verification import verify_vendor
from backend.services.po_matching import run_po_matching
from backend.services.duplicate_detection import run_duplicate_detection
from backend.services.decision_engine import run_decision_engine
from backend.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


async def process_invoice(processing_id: str) -> None:
    """
    Full invoice processing pipeline. Runs asynchronously in the background.
    State is persisted after each stage — safe to restart from any point.
    """
    logger.info("Starting pipeline for %s", processing_id)

    async with AsyncSessionLocal() as db:
        try:
            invoice = await db.scalar(
                select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
            )
            if not invoice:
                logger.error("Invoice %s not found — aborting pipeline", processing_id)
                return

            current_state = WorkflowState(invoice.workflow_state)

            # ── Stage 1: Extraction ───────────────────────────────────────────
            if current_state in (WorkflowState.RECEIVED, WorkflowState.EXTRACTING):
                logger.info("[%s] Stage: EXTRACTION", processing_id)
                await _advance_state(db, invoice, WorkflowState.EXTRACTING)
                try:
                    await run_extraction(db, processing_id)
                except Exception as e:
                    await _handle_stage_error(db, invoice, "EXTRACTION", e)
                    return

            # Reload
            await db.refresh(invoice)
            current_state = WorkflowState(invoice.workflow_state)

            if current_state == WorkflowState.FAILED:
                return
            if current_state == WorkflowState.NEEDS_REVIEW:
                logger.info("[%s] Paused at NEEDS_REVIEW after extraction", processing_id)
                return

            # ── Stage 2: Validation ───────────────────────────────────────────
            if current_state in (WorkflowState.EXTRACTED, WorkflowState.VALIDATING):
                logger.info("[%s] Stage: VALIDATION", processing_id)
                await _advance_state(db, invoice, WorkflowState.VALIDATING)
                try:
                    await run_validation(db, processing_id)
                except Exception as e:
                    await _handle_stage_error(db, invoice, "VALIDATION", e)
                    return

            await db.refresh(invoice)
            current_state = WorkflowState(invoice.workflow_state)
            if current_state == WorkflowState.NEEDS_REVIEW:
                logger.info("[%s] Paused at NEEDS_REVIEW after validation", processing_id)
                return

            # ── Stage 3: Vendor Verification ──────────────────────────────────
            if current_state == WorkflowState.VALIDATED:
                logger.info("[%s] Stage: VENDOR_VERIFICATION", processing_id)
                try:
                    await verify_vendor(db, processing_id)
                except Exception as e:
                    logger.warning("[%s] Vendor verification error (non-fatal): %s", processing_id, e)

            # ── Stage 4: PO Matching ───────────────────────────────────────────
            if current_state in (WorkflowState.VALIDATED, WorkflowState.MATCHING_PO):
                logger.info("[%s] Stage: PO_MATCHING", processing_id)
                await _advance_state(db, invoice, WorkflowState.MATCHING_PO)
                try:
                    await run_po_matching(db, processing_id)
                except Exception as e:
                    await _handle_stage_error(db, invoice, "PO_MATCHING", e)
                    return

            await db.refresh(invoice)
            current_state = WorkflowState(invoice.workflow_state)
            if current_state == WorkflowState.NEEDS_REVIEW:
                logger.info("[%s] Paused at NEEDS_REVIEW after PO matching", processing_id)
                return

            # ── Stage 5: Duplicate Detection ───────────────────────────────────
            if current_state in (WorkflowState.PO_MATCHED,):
                logger.info("[%s] Stage: DUPLICATE_DETECTION", processing_id)
                try:
                    await run_duplicate_detection(db, processing_id)
                except Exception as e:
                    await _handle_stage_error(db, invoice, "DUPLICATE_DETECTION", e)
                    return

            await db.refresh(invoice)
            current_state = WorkflowState(invoice.workflow_state)
            if current_state in (WorkflowState.NEEDS_REVIEW, WorkflowState.REJECTED):
                logger.info("[%s] Stopped at %s after duplicate check", processing_id, current_state.value)
                return

            # ── Stage 6: Decision Engine ───────────────────────────────────────
            if current_state in (WorkflowState.DUPLICATE_CHECKED, WorkflowState.DECISION_PENDING):
                logger.info("[%s] Stage: DECISION_ENGINE", processing_id)
                await _advance_state(db, invoice, WorkflowState.DECISION_PENDING)
                try:
                    await run_decision_engine(db, processing_id)
                except Exception as e:
                    await _handle_stage_error(db, invoice, "DECISION", e)
                    return

            await db.refresh(invoice)
            logger.info("[%s] Pipeline complete. Final state: %s",
                        processing_id, invoice.workflow_state)

        except Exception as e:
            logger.exception("Unhandled pipeline error for %s: %s", processing_id, e)


async def resume_after_review(processing_id: str) -> None:
    """
    Resume processing after a human correction.
    Restarts from VALIDATING — human corrections invalidate downstream stages.
    Preserves human-selected matched_po_id, matched_vendor_id, and corrected fields.
    """
    logger.info("Resuming pipeline after manual review for %s", processing_id)
    async with AsyncSessionLocal() as db:
        invoice = await db.scalar(
            select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
        )
        if not invoice:
            return
        # Reset downstream results (preserving extracted_data, matched_po_id, matched_vendor_id)
        invoice.validation_results = None
        invoice.po_match_result = None
        invoice.duplicate_result = None
        invoice.decision = None
        invoice.last_error = None
        invoice.workflow_state = WorkflowState.EXTRACTED.value  # re-validate from scratch
        invoice.updated_at = datetime.utcnow()
        await db.commit()

    await process_invoice(processing_id)


async def _advance_state(db: AsyncSession, invoice: InvoiceRecord, state: WorkflowState) -> None:
    invoice.workflow_state = state.value
    invoice.updated_at = datetime.utcnow()
    await db.commit()


async def _handle_stage_error(
    db: AsyncSession,
    invoice: InvoiceRecord,
    stage: str,
    error: Exception,
) -> None:
    logger.error("[%s] Stage %s failed: %s", invoice.processing_id, stage, error)
    invoice.retry_count = (invoice.retry_count or 0) + 1
    invoice.workflow_state = WorkflowState.FAILED.value
    if invoice.retry_count >= 3:
        invoice.last_error = f"{stage} failed after 3 retries: {str(error)[:500]}"
    else:
        invoice.last_error = f"{stage} error (attempt {invoice.retry_count}): {str(error)[:500]}"
    invoice.updated_at = datetime.utcnow()
    await db.commit()


async def recover_unfinished_invoices() -> list[str]:
    """
    Crash recovery: find invoices left in non-terminal, non-paused states
    (e.g., after an unexpected server restart) and resume their pipeline.

    Special handling for EXTRACTING state:
    - If the invoice has been in EXTRACTING for > 10 minutes (indicating a
      crash during LLM loading), mark it FAILED instead of re-queuing.
    - Otherwise (recent upload, e.g., RECEIVED), re-queue normally.
    """
    import asyncio

    stale_cutoff = datetime.utcnow() - timedelta(minutes=10)

    recoverable_states = [
        WorkflowState.RECEIVED.value,
        WorkflowState.EXTRACTED.value,
        WorkflowState.VALIDATING.value,
        WorkflowState.VALIDATED.value,
        WorkflowState.MATCHING_PO.value,
        WorkflowState.PO_MATCHED.value,
        WorkflowState.DUPLICATE_CHECKED.value,
        WorkflowState.DECISION_PENDING.value,
    ]

    recovered: list[str] = []

    async with AsyncSessionLocal() as db:
        # Handle stale EXTRACTING invoices (crashed during LLM loading)
        stale_extracting = (
            await db.execute(
                select(InvoiceRecord).where(
                    InvoiceRecord.workflow_state == WorkflowState.EXTRACTING.value,
                    InvoiceRecord.updated_at < stale_cutoff,
                )
            )
        ).scalars().all()

        for invoice in stale_extracting:
            logger.warning(
                "Invoice %s stuck in EXTRACTING since %s — marking FAILED",
                invoice.processing_id,
                invoice.updated_at,
            )
            invoice.workflow_state = WorkflowState.FAILED.value
            invoice.last_error = (
                "Extraction stage did not complete (server restarted or LLM crashed). "
                "Please re-upload the invoice."
            )
            invoice.updated_at = datetime.utcnow()

        # Handle recent EXTRACTING (uploaded just before this restart — re-queue)
        recent_extracting = (
            await db.execute(
                select(InvoiceRecord).where(
                    InvoiceRecord.workflow_state == WorkflowState.EXTRACTING.value,
                    InvoiceRecord.updated_at >= stale_cutoff,
                )
            )
        ).scalars().all()
        # Reset them to RECEIVED so the pipeline restarts cleanly
        for invoice in recent_extracting:
            logger.info(
                "Invoice %s was recently in EXTRACTING — resetting to RECEIVED",
                invoice.processing_id,
            )
            invoice.workflow_state = WorkflowState.RECEIVED.value
            invoice.updated_at = datetime.utcnow()
            recovered.append(invoice.processing_id)

        await db.commit()

        # Find all other in-flight invoices
        rows = (
            await db.execute(
                select(InvoiceRecord.processing_id).where(
                    InvoiceRecord.workflow_state.in_(recoverable_states)
                )
            )
        ).scalars().all()

    for pid in rows:
        logger.info("Recovering unfinished invoice: %s", pid)
        asyncio.create_task(process_invoice(pid))
        if pid not in recovered:
            recovered.append(pid)

    for pid in [inv.processing_id for inv in recent_extracting]:
        asyncio.create_task(process_invoice(pid))

    return recovered
