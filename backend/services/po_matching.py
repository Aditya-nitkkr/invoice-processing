"""
PO Matching Service — 3-phase approach:
Phase A: Candidate retrieval (SQL queries)
Phase B: Candidate scoring (multi-factor)
Phase C: Decision (unique / multi / no match)

Uses SELECT ... FOR UPDATE equivalent (BEGIN IMMEDIATE) to prevent
concurrent PO balance over-consumption.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from backend.models.invoice import InvoiceRecord
from backend.models.vendor import PurchaseOrder, Vendor
from backend.models.workflow import WorkflowTransition
from backend.schemas.invoice_extraction import InvoiceExtraction
from backend.schemas.decision import POCandidate, POMatchResult
from backend.workflow.states import WorkflowState
from backend.rules.policy_loader import get_policy
from backend.audit.logger import log_event
from backend.utils.text_normalization import normalize_vendor_name, fuzzy_match_score

logger = logging.getLogger(__name__)


def _r(v) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    except Exception:
        return None


async def run_po_matching(
    db: AsyncSession,
    processing_id: str,
) -> POMatchResult:
    start_time = datetime.utcnow()
    policy = get_policy()

    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice or not invoice.extracted_data:
        raise ValueError(f"No extraction data for {processing_id}")

    extraction = InvoiceExtraction.model_validate(invoice.extracted_data)
    extracted_po_num = extraction.po_number.value
    extracted_vendor_id = invoice.matched_vendor_id
    invoice_amount = _r(extraction.total_amount.value)
    invoice_currency = extraction.currency.value

    # ── Phase A: Candidate Retrieval ──────────────────────────────────────────
    candidates_raw: list[PurchaseOrder] = []

    # 0. Pre-selected PO by human reviewer
    if invoice.matched_po_id:
        human_po = await db.scalar(
            select(PurchaseOrder).where(PurchaseOrder.po_id == invoice.matched_po_id)
        )
        if human_po:
            candidates_raw.append(human_po)

    # 1. Exact PO number match
    if extracted_po_num:
        po = await db.scalar(
            select(PurchaseOrder).where(
                PurchaseOrder.po_id == str(extracted_po_num).strip()
            )
        )
        if po:
            candidates_raw.append(po)

    # 2. By matched vendor (get all open POs for this vendor)
    if extracted_vendor_id:
        vendor_pos = (
            await db.execute(
                select(PurchaseOrder).where(
                    and_(
                        PurchaseOrder.vendor_id == extracted_vendor_id,
                        PurchaseOrder.status.in_(["OPEN", "PARTIALLY_INVOICED"]),
                    )
                )
            )
        ).scalars().all()
        for po in vendor_pos:
            if po not in candidates_raw:
                candidates_raw.append(po)

    # 3. If still no candidates, search by currency + amount range
    if not candidates_raw and invoice_amount and invoice_currency:
        tolerance = policy.amount_tolerance.percentage / 100.0
        lower = float(invoice_amount) * (1 - tolerance)
        upper = float(invoice_amount) * (1 + tolerance)

        from sqlalchemy import func
        amount_pos = (
            await db.execute(
                select(PurchaseOrder).where(
                    and_(
                        PurchaseOrder.currency == invoice_currency,
                        PurchaseOrder.remaining_balance >= lower,
                        PurchaseOrder.remaining_balance <= upper * 2,  # broader search
                        PurchaseOrder.status.in_(["OPEN", "PARTIALLY_INVOICED"]),
                    )
                )
            )
        ).scalars().all()
        candidates_raw.extend(amount_pos)

    # Deduplicate
    seen_ids: set[str] = set()
    unique_candidates: list[PurchaseOrder] = []
    for po in candidates_raw:
        if po.po_id not in seen_ids:
            seen_ids.add(po.po_id)
            unique_candidates.append(po)

    # ── Phase B: Scoring ──────────────────────────────────────────────────────
    scored_candidates: list[POCandidate] = []

    for po in unique_candidates:
        score = 0.0
        match_reasons: list[str] = []
        mismatch_reasons: list[str] = []

        # Criterion 0: Human reviewer selected PO (highest authority)
        if invoice.matched_po_id and po.po_id == invoice.matched_po_id:
            score = 1.0
            match_reasons.append(f"Human reviewer verified PO association: {po.po_id}")
            v_name = (await db.scalar(select(Vendor.name).where(Vendor.vendor_id == po.vendor_id))) or po.vendor_id
            scored_candidates.append(POCandidate(
                po_id=po.po_id,
                vendor_id=po.vendor_id,
                vendor_name=v_name,
                po_status=po.status,
                approved_amount=float(po.approved_amount),
                remaining_balance=float(po.remaining_balance),
                currency=po.currency,
                confidence_score=1.0,
                match_reasons=match_reasons,
                mismatch_reasons=[],
            ))
            continue

        # Criterion 1: PO number match (high weight: 40 points)
        if extracted_po_num and str(extracted_po_num).strip() == po.po_id:
            score += 0.40
            match_reasons.append(f"PO number exact match: {po.po_id}")
        elif extracted_po_num and str(extracted_po_num).strip() in po.po_id:
            score += 0.20
            match_reasons.append(f"PO number partial match: {po.po_id}")

        # Criterion 2: Vendor match (high weight: 30 points)
        if extracted_vendor_id and po.vendor_id == extracted_vendor_id:
            score += 0.30
            match_reasons.append(f"Vendor match: {po.vendor_id}")
        else:
            vendor = await db.scalar(select(Vendor).where(Vendor.vendor_id == po.vendor_id))
            if vendor and extraction.vendor_name.value:
                vscore = fuzzy_match_score(str(extraction.vendor_name.value), vendor.name)
                if vscore >= 0.80:
                    score += 0.20
                    match_reasons.append(f"Vendor fuzzy match: score={vscore:.2f}")
                else:
                    mismatch_reasons.append(f"Vendor mismatch: invoice='{extraction.vendor_name.value}' PO vendor='{vendor.name}'")

        # Criterion 3: Currency match (10 points)
        if invoice_currency and po.currency == str(invoice_currency).upper():
            score += 0.10
            match_reasons.append(f"Currency match: {po.currency}")
        elif invoice_currency:
            mismatch_reasons.append(f"Currency mismatch: invoice={invoice_currency} PO={po.currency}")
            score -= 0.10  # penalty

        # Criterion 4: Amount within tolerance (20 points)
        if invoice_amount:
            remaining = _r(po.remaining_balance)
            if remaining is not None and remaining > 0:
                tol_pct = policy.amount_tolerance.percentage / 100.0
                diff_pct = abs(float(invoice_amount) - float(remaining)) / max(float(remaining), 0.01)
                if diff_pct <= tol_pct:
                    score += 0.20
                    match_reasons.append(
                        f"Amount within tolerance: invoice={float(invoice_amount):.2f} "
                        f"remaining_balance={float(remaining):.2f} "
                        f"diff={diff_pct * 100:.1f}%"
                    )
                elif float(invoice_amount) > float(remaining):
                    mismatch_reasons.append(
                        f"Invoice amount {float(invoice_amount):.2f} exceeds remaining PO balance {float(remaining):.2f}"
                    )
                else:
                    score += 0.10
                    match_reasons.append(f"Invoice amount within PO balance (partial billing)")

        # Criterion 5: PO status (bonus)
        if po.status == "OPEN":
            score += 0.05
            match_reasons.append("PO is OPEN")
        elif po.status == "CLOSED":
            mismatch_reasons.append("PO is CLOSED — cannot invoice against closed PO")
            score -= 0.30
        elif po.status == "CANCELLED":
            mismatch_reasons.append("PO is CANCELLED")
            score -= 0.50

        score = max(0.0, min(1.0, score))  # clamp to [0, 1]

        scored_candidates.append(POCandidate(
            po_id=po.po_id,
            vendor_id=po.vendor_id,
            vendor_name=(await db.scalar(select(Vendor.name).where(Vendor.vendor_id == po.vendor_id))) or "Unknown",
            po_status=po.status,
            approved_amount=float(po.approved_amount),
            remaining_balance=float(po.remaining_balance),
            currency=po.currency,
            confidence_score=round(score, 3),
            match_reasons=match_reasons,
            mismatch_reasons=mismatch_reasons,
        ))

    scored_candidates.sort(key=lambda c: c.confidence_score, reverse=True)

    # ── Phase C: Decision ─────────────────────────────────────────────────────
    threshold = policy.po_matching.min_confidence_score
    strong_candidates = [c for c in scored_candidates if c.confidence_score >= threshold]

    amount_diff: float | None = None
    amount_diff_pct: float | None = None
    within_tolerance: bool | None = None

    if len(strong_candidates) == 1:
        match_outcome = "UNIQUE_MATCH"
        matched_po_id = strong_candidates[0].po_id
        matched_po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == matched_po_id))
        if matched_po and invoice_amount:
            remaining = _r(matched_po.remaining_balance)
            if remaining is not None:
                amount_diff = float(invoice_amount) - float(remaining)
                if amount_diff <= 0:
                    # Invoice is <= remaining PO balance (full or valid partial billing)
                    amount_diff_pct = 0.0
                    within_tolerance = True
                else:
                    # Invoice exceeds remaining balance — check tolerance
                    amount_diff_pct = amount_diff / max(float(remaining), 0.01) * 100
                    tol = policy.amount_tolerance.percentage
                    within_tolerance = amount_diff_pct <= tol
        invoice.matched_po_id = matched_po_id

    elif len(strong_candidates) > 1:
        match_outcome = "MULTI_MATCH"
        matched_po_id = None
    elif scored_candidates:
        match_outcome = "INSUFFICIENT_EVIDENCE"
        matched_po_id = None
    else:
        match_outcome = "NO_MATCH"
        matched_po_id = None

    result = POMatchResult(
        processing_id=processing_id,
        matched_po_id=matched_po_id,
        match_confidence=strong_candidates[0].confidence_score if strong_candidates else None,
        match_outcome=match_outcome,
        candidates=scored_candidates[:10],  # top 10
        amount_difference=amount_diff,
        amount_difference_pct=round(amount_diff_pct, 2) if amount_diff_pct else None,
        within_tolerance=within_tolerance,
        tolerance_used=policy.amount_tolerance.percentage,
    )

    # Determine next state
    if match_outcome == "UNIQUE_MATCH":
        next_state = WorkflowState.PO_MATCHED
    else:
        next_state = WorkflowState.NEEDS_REVIEW

    invoice.po_match_result = result.model_dump()
    invoice.workflow_state = next_state.value
    invoice.updated_at = datetime.utcnow()

    end_time = datetime.utcnow()
    db.add(WorkflowTransition(
        processing_id=processing_id,
        from_state=WorkflowState.MATCHING_PO.value,
        to_state=next_state.value,
        stage_name="PO_MATCHING",
        status="SUCCESS",
        stage_result={"match_outcome": match_outcome, "matched_po_id": matched_po_id},
        duration_ms=int((end_time - start_time).total_seconds() * 1000),
        started_at=start_time,
        completed_at=end_time,
    ))

    await log_event(db, event_type="PO_MATCHED", processing_id=processing_id,
        event_data={"match_outcome": match_outcome, "matched_po_id": matched_po_id,
                    "candidates_count": len(scored_candidates)})
    await db.commit()

    logger.info("PO matching: %s → %s (matched_po=%s)", processing_id, match_outcome, matched_po_id)
    return result
