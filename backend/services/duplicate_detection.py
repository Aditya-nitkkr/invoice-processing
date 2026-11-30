"""
Duplicate Detection Service.
3-level detection: file hash → business key → potential (fuzzy date/amount).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_

from backend.models.invoice import InvoiceRecord
from backend.models.workflow import WorkflowTransition
from backend.schemas.decision import DuplicateResult, DuplicateMatch
from backend.workflow.states import WorkflowState
from backend.rules.policy_loader import get_policy
from backend.audit.logger import log_event

logger = logging.getLogger(__name__)


async def run_duplicate_detection(
    db: AsyncSession,
    processing_id: str,
) -> DuplicateResult:
    start_time = datetime.utcnow()
    policy = get_policy()

    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise ValueError(f"Invoice not found: {processing_id}")

    matches: list[DuplicateMatch] = []
    is_duplicate = False
    duplicate_type: str | None = None

    # ── Level 1: Exact file hash duplicate ───────────────────────────────────
    # (Already blocked at upload — this is a safety check)
    hash_dups = (
        await db.execute(
            select(InvoiceRecord).where(
                and_(
                    InvoiceRecord.file_hash == invoice.file_hash,
                    InvoiceRecord.processing_id != processing_id,
                )
            )
        )
    ).scalars().all()

    if hash_dups:
        is_duplicate = True
        duplicate_type = "EXACT_HASH"
        for dup in hash_dups:
            matches.append(DuplicateMatch(
                processing_id=processing_id,
                duplicate_type="EXACT_HASH",
                matched_processing_id=dup.processing_id,
                matched_invoice_number=dup.invoice_number,
                matched_vendor=dup.extracted_vendor_name,
                matched_date=str(dup.invoice_date) if dup.invoice_date else None,
                matched_amount=float(dup.total_amount) if dup.total_amount else None,
                evidence={"file_hash": invoice.file_hash},
            ))

    # ── Level 2: Business-level duplicate ────────────────────────────────────
    if not is_duplicate and invoice.invoice_number and invoice.matched_vendor_id:
        biz_dups = (
            await db.execute(
                select(InvoiceRecord).where(
                    and_(
                        InvoiceRecord.invoice_number == invoice.invoice_number,
                        InvoiceRecord.matched_vendor_id == invoice.matched_vendor_id,
                        InvoiceRecord.processing_id != processing_id,
                        InvoiceRecord.workflow_state.notin_(["FAILED", "REJECTED"]),
                    )
                )
            )
        ).scalars().all()

        if biz_dups:
            is_duplicate = True
            duplicate_type = "BUSINESS_LEVEL"
            for dup in biz_dups:
                matches.append(DuplicateMatch(
                    processing_id=processing_id,
                    duplicate_type="BUSINESS_LEVEL",
                    matched_processing_id=dup.processing_id,
                    matched_invoice_number=dup.invoice_number,
                    matched_vendor=dup.extracted_vendor_name,
                    matched_date=str(dup.invoice_date) if dup.invoice_date else None,
                    matched_amount=float(dup.total_amount) if dup.total_amount else None,
                    evidence={
                        "invoice_number": invoice.invoice_number,
                        "vendor_id": invoice.matched_vendor_id,
                        "matched_state": dup.workflow_state,
                    },
                ))

    # ── Level 3: Potential duplicate ─────────────────────────────────────────
    if not is_duplicate and invoice.invoice_date and invoice.total_amount and invoice.matched_vendor_id:
        window = timedelta(days=policy.duplicate.potential_date_window_days)
        tol_pct = policy.duplicate.potential_amount_tolerance_pct / 100.0
        min_amt = float(invoice.total_amount) * (1 - tol_pct)
        max_amt = float(invoice.total_amount) * (1 + tol_pct)
        date_min = invoice.invoice_date - window
        date_max = invoice.invoice_date + window

        potential_dups = (
            await db.execute(
                select(InvoiceRecord).where(
                    and_(
                        InvoiceRecord.matched_vendor_id == invoice.matched_vendor_id,
                        InvoiceRecord.processing_id != processing_id,
                        InvoiceRecord.invoice_date >= date_min,
                        InvoiceRecord.invoice_date <= date_max,
                        InvoiceRecord.total_amount >= min_amt,
                        InvoiceRecord.total_amount <= max_amt,
                        InvoiceRecord.workflow_state.notin_(["FAILED", "REJECTED"]),
                    )
                )
            )
        ).scalars().all()

        if potential_dups:
            is_duplicate = True
            duplicate_type = "POTENTIAL"
            for dup in potential_dups:
                matches.append(DuplicateMatch(
                    processing_id=processing_id,
                    duplicate_type="POTENTIAL",
                    matched_processing_id=dup.processing_id,
                    matched_invoice_number=dup.invoice_number,
                    matched_vendor=dup.extracted_vendor_name,
                    matched_date=str(dup.invoice_date) if dup.invoice_date else None,
                    matched_amount=float(dup.total_amount) if dup.total_amount else None,
                    evidence={
                        "date_window_days": policy.duplicate.potential_date_window_days,
                        "amount_tolerance_pct": policy.duplicate.potential_amount_tolerance_pct,
                        "this_amount": float(invoice.total_amount),
                        "matched_amount": float(dup.total_amount) if dup.total_amount else None,
                    },
                ))

    # Determine recommended action
    if not is_duplicate:
        recommended_action = "PASS"
        next_state = WorkflowState.DUPLICATE_CHECKED
    elif duplicate_type == "POTENTIAL":
        recommended_action = "MANUAL_REVIEW"
        next_state = WorkflowState.NEEDS_REVIEW
    else:  # EXACT_HASH or BUSINESS_LEVEL
        recommended_action = "REJECT"
        next_state = WorkflowState.REJECTED

    result = DuplicateResult(
        processing_id=processing_id,
        is_duplicate=is_duplicate,
        duplicate_type=duplicate_type,
        matches=matches,
        recommended_action=recommended_action,
    )

    invoice.duplicate_result = result.model_dump()
    invoice.workflow_state = next_state.value
    invoice.updated_at = datetime.utcnow()

    end_time = datetime.utcnow()
    db.add(WorkflowTransition(
        processing_id=processing_id,
        from_state=WorkflowState.PO_MATCHED.value,
        to_state=next_state.value,
        stage_name="DUPLICATE_DETECTION",
        status="SUCCESS",
        stage_result={
            "is_duplicate": is_duplicate,
            "duplicate_type": duplicate_type,
            "matches_count": len(matches),
        },
        duration_ms=int((end_time - start_time).total_seconds() * 1000),
        started_at=start_time,
        completed_at=end_time,
    ))

    await log_event(db, event_type="DUPLICATE_DETECTION", processing_id=processing_id,
        event_data={"is_duplicate": is_duplicate, "duplicate_type": duplicate_type,
                    "recommended_action": recommended_action})
    await db.commit()

    logger.info("Duplicate detection: %s → is_duplicate=%s type=%s action=%s",
                processing_id, is_duplicate, duplicate_type, recommended_action)
    return result
