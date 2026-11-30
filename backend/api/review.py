"""
Manual review API endpoints.
Allows authorized humans to correct extracted data and resume processing.
Original extracted values are NEVER overwritten — corrections are appended.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.database import get_db
from backend.models.invoice import InvoiceRecord
from backend.models.workflow import ManualReview
from backend.workflow.states import WorkflowState
from backend.workflow.processor import resume_after_review

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Manual Review"])


class FieldCorrection(BaseModel):
    field_name: str
    corrected_value: str
    correction_reason: Optional[str] = None


class ReviewSubmission(BaseModel):
    reviewer_id: str
    corrections: list[FieldCorrection] = []
    selected_po_id: Optional[str] = None
    selected_vendor_id: Optional[str] = None
    action: str = "RESUME"  # RESUME | REJECT | APPROVE_OVERRIDE
    decision_reason: Optional[str] = None
    notes: Optional[str] = None


@router.post("/invoices/{processing_id}/review")
async def submit_review(
    processing_id: str,
    submission: ReviewSubmission,
    db: AsyncSession = Depends(get_db),
):
    """
    Submit human corrections for an invoice in NEEDS_REVIEW state.

    - Original extracted values are preserved in the audit trail.
    - Corrections are stored in manual_reviews table.
    - Processing resumes from VALIDATING state.
    """
    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise HTTPException(404, f"Invoice {processing_id} not found.")

    if invoice.workflow_state not in (
        WorkflowState.NEEDS_REVIEW.value,
        WorkflowState.FAILED.value,
    ):
        raise HTTPException(
            400,
            f"Invoice is in state '{invoice.workflow_state}'. "
            "Only NEEDS_REVIEW or FAILED invoices can be reviewed.",
        )

    if not submission.reviewer_id.strip():
        raise HTTPException(400, "reviewer_id is required.")

    # Record each correction (preserve originals)
    import copy
    import re
    from dateutil import parser as dp
    from sqlalchemy.orm.attributes import flag_modified
    from backend.models.vendor import Vendor, PurchaseOrder

    extracted = copy.deepcopy(invoice.extracted_data or {})
    for correction in submission.corrections:
        field_name = correction.field_name
        raw_val = correction.corrected_value.strip()

        # Find original value from extracted data
        field_data = extracted.get(field_name, {})
        original = None
        if isinstance(field_data, dict):
            original = field_data.get("value")
        elif field_data is not None:
            original = str(field_data)

        review_record = ManualReview(
            processing_id=processing_id,
            field_name=field_name,
            original_value=str(original) if original is not None else None,
            corrected_value=raw_val,
            reviewer_id=submission.reviewer_id,
            correction_reason=correction.correction_reason,
            reviewed_at=datetime.utcnow(),
        )
        db.add(review_record)

        # Convert numeric values if applicable
        parsed_val: Any = raw_val
        if field_name in ("total_amount", "subtotal", "discount_total"):
            cleaned = re.sub(r"[^\d.-]", "", raw_val.replace(",", ""))
            try:
                parsed_val = float(cleaned)
            except ValueError:
                parsed_val = raw_val

        # Apply correction to extracted_data
        if isinstance(field_data, dict):
            field_data["value"] = parsed_val
            field_data["corrected"] = True
            field_data["original_value"] = str(original) if original is not None else None
            field_data["corrected_by"] = submission.reviewer_id
            extracted[field_name] = field_data
        else:
            extracted[field_name] = {
                "value": parsed_val,
                "corrected": True,
                "original_value": str(original) if original is not None else None,
                "corrected_by": submission.reviewer_id,
                "extraction_method": "manual_correction",
            }

        # Sync denormalized fields on InvoiceRecord
        if field_name == "invoice_number":
            invoice.invoice_number = raw_val
        elif field_name == "total_amount":
            try:
                invoice.total_amount = float(parsed_val)
            except Exception:
                pass
        elif field_name == "currency":
            invoice.currency = raw_val.upper()
        elif field_name == "vendor_name":
            invoice.extracted_vendor_name = raw_val
        elif field_name == "po_number":
            invoice.extracted_po_number = raw_val
        elif field_name == "invoice_date":
            try:
                invoice.invoice_date = dp.parse(raw_val)
            except Exception:
                pass

    # Apply PO/vendor overrides if provided
    if submission.selected_po_id:
        po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == submission.selected_po_id))
        if not po:
            raise HTTPException(400, f"Purchase order '{submission.selected_po_id}' not found in registry.")
        invoice.matched_po_id = po.po_id
        invoice.extracted_po_number = po.po_id
        if "po_number" in extracted and isinstance(extracted["po_number"], dict):
            extracted["po_number"]["value"] = po.po_id
            extracted["po_number"]["corrected"] = True
        else:
            extracted["po_number"] = {"value": po.po_id, "corrected": True}

        db.add(ManualReview(
            processing_id=processing_id,
            field_name="matched_po_id",
            original_value=None,
            corrected_value=po.po_id,
            reviewer_id=submission.reviewer_id,
            correction_reason="Human selected PO from candidates",
            reviewed_at=datetime.utcnow(),
        ))

    if submission.selected_vendor_id:
        vendor = await db.scalar(select(Vendor).where(Vendor.vendor_id == submission.selected_vendor_id))
        if not vendor:
            raise HTTPException(400, f"Vendor '{submission.selected_vendor_id}' not found in registry.")
        invoice.matched_vendor_id = vendor.vendor_id
        invoice.extracted_vendor_name = vendor.name
        if "vendor_name" in extracted and isinstance(extracted["vendor_name"], dict):
            extracted["vendor_name"]["value"] = vendor.name
            extracted["vendor_name"]["corrected"] = True
        else:
            extracted["vendor_name"] = {"value": vendor.name, "corrected": True}
        if vendor.gstin:
            if "vendor_gstin" in extracted and isinstance(extracted["vendor_gstin"], dict):
                extracted["vendor_gstin"]["value"] = vendor.gstin
                extracted["vendor_gstin"]["corrected"] = True
            else:
                extracted["vendor_gstin"] = {"value": vendor.gstin, "corrected": True}

        db.add(ManualReview(
            processing_id=processing_id,
            field_name="matched_vendor_id",
            original_value=None,
            corrected_value=vendor.vendor_id,
            reviewer_id=submission.reviewer_id,
            correction_reason="Human selected vendor from candidates",
            reviewed_at=datetime.utcnow(),
        ))

    officer_reason = (submission.decision_reason or submission.notes or "").strip()
    if officer_reason:
        extracted["_reviewer_notes"] = {
            "value": officer_reason,
            "reviewer_id": submission.reviewer_id,
        }
        db.add(ManualReview(
            processing_id=processing_id,
            field_name="reviewer_notes",
            original_value=None,
            corrected_value=officer_reason,
            reviewer_id=submission.reviewer_id,
            correction_reason="Officer review notes",
            reviewed_at=datetime.utcnow(),
        ))

    invoice.extracted_data = extracted
    flag_modified(invoice, "extracted_data")
    invoice.last_error = None
    invoice.updated_at = datetime.utcnow()

    from backend.audit.logger import log_event
    await log_event(db, event_type="MANUAL_REVIEW_SUBMITTED",
        processing_id=processing_id,
        actor=submission.reviewer_id,
        event_data={
            "action": submission.action,
            "corrections_count": len(submission.corrections),
            "fields_corrected": [c.field_name for c in submission.corrections],
            "selected_po_id": submission.selected_po_id,
            "selected_vendor_id": submission.selected_vendor_id,
            "decision_reason": officer_reason,
        })

    # ── Action: REJECT ────────────────────────────────────────────────────────
    if submission.action == "REJECT":
        from backend.schemas.decision import FinalDecision, RuleEvaluation
        from backend.workflow.states import DecisionOutcome, RuleStatus, RuleSeverity
        from backend.models.workflow import WorkflowTransition

        rejection_reason = officer_reason or "Invoice rejected by AP inspection officer."

        db.add(ManualReview(
            processing_id=processing_id,
            field_name="decision_outcome",
            original_value=invoice.workflow_state,
            corrected_value="REJECT",
            reviewer_id=submission.reviewer_id,
            correction_reason=rejection_reason,
            reviewed_at=datetime.utcnow(),
        ))

        dec = FinalDecision(
            processing_id=processing_id,
            outcome=DecisionOutcome.REJECT,
            confidence="HIGH",
            summary=f"Invoice REJECTED by AP Officer ({submission.reviewer_id}): {rejection_reason}",
            reviewer_notes=rejection_reason,
            reviewed_by=submission.reviewer_id,
            rules_evaluated=[
                RuleEvaluation(
                    rule_id="MANUAL_REJECT",
                    rule_name="Manual Inspection Rejection",
                    status=RuleStatus.FAIL,
                    severity=RuleSeverity.CRITICAL,
                    explanation=rejection_reason,
                    evidence={"reviewer_id": submission.reviewer_id, "action": "REJECT"},
                )
            ],
            triggering_rules=["MANUAL_REJECT"],
            unresolved_issues=[rejection_reason],
            final_amount=float(invoice.total_amount) if invoice.total_amount else None,
            currency=invoice.currency,
            po_id=invoice.matched_po_id,
            remaining_po_balance=None,
            policy_version="1.0.0",
            decided_at=datetime.utcnow(),
        )
        invoice.decision = dec.model_dump(mode="json")
        invoice.workflow_state = WorkflowState.REJECTED.value
        invoice.updated_at = datetime.utcnow()

        db.add(WorkflowTransition(
            processing_id=processing_id,
            from_state=WorkflowState.NEEDS_REVIEW.value,
            to_state=WorkflowState.REJECTED.value,
            stage_name="MANUAL_REVIEW",
            status="SUCCESS",
            stage_result={"outcome": "REJECT", "reviewer_id": submission.reviewer_id, "reason": rejection_reason},
            started_at=datetime.utcnow(),
            completed_at=datetime.utcnow(),
        ))
        await db.commit()
        return {"message": f"Invoice rejected by reviewer: {rejection_reason}", "processing_id": processing_id}

    # ── Action: APPROVE_OVERRIDE ──────────────────────────────────────────────
    if submission.action == "APPROVE_OVERRIDE":
        from backend.schemas.decision import FinalDecision, RuleEvaluation
        from backend.workflow.states import DecisionOutcome, RuleStatus, RuleSeverity
        from backend.models.workflow import WorkflowTransition

        approval_reason = officer_reason or "Manually approved by AP inspection officer."

        db.add(ManualReview(
            processing_id=processing_id,
            field_name="decision_outcome",
            original_value=invoice.workflow_state,
            corrected_value="APPROVE",
            reviewer_id=submission.reviewer_id,
            correction_reason=approval_reason,
            reviewed_at=datetime.utcnow(),
        ))

        # Deduct PO balance if PO matched
        rem_balance = None
        if invoice.matched_po_id and invoice.total_amount:
            po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == invoice.matched_po_id))
            if po:
                prev_b = float(po.remaining_balance)
                po.remaining_balance = max(0.0, prev_b - float(invoice.total_amount))
                po.previously_invoiced = float(po.previously_invoiced) + float(invoice.total_amount)
                po.previously_approved = float(po.previously_approved) + float(invoice.total_amount)
                po.status = "PARTIALLY_INVOICED" if po.remaining_balance > 0 else "CLOSED"
                rem_balance = float(po.remaining_balance)

        dec = FinalDecision(
            processing_id=processing_id,
            outcome=DecisionOutcome.APPROVE,
            confidence="HIGH",
            summary=f"Invoice APPROVED by AP Officer ({submission.reviewer_id}): {approval_reason}",
            reviewer_notes=approval_reason,
            reviewed_by=submission.reviewer_id,
            rules_evaluated=[
                RuleEvaluation(
                    rule_id="MANUAL_APPROVE",
                    rule_name="Manual Inspection Approval",
                    status=RuleStatus.PASS,
                    severity=RuleSeverity.INFO,
                    explanation=approval_reason,
                    evidence={"reviewer_id": submission.reviewer_id, "action": "APPROVE_OVERRIDE"},
                )
            ],
            triggering_rules=[],
            unresolved_issues=[],
            final_amount=float(invoice.total_amount) if invoice.total_amount else None,
            currency=invoice.currency,
            po_id=invoice.matched_po_id,
            remaining_po_balance=rem_balance,
            policy_version="1.0.0",
            decided_at=datetime.utcnow(),
        )
        invoice.decision = dec.model_dump(mode="json")
        invoice.workflow_state = WorkflowState.APPROVED.value
        invoice.updated_at = datetime.utcnow()

        db.add(WorkflowTransition(
            processing_id=processing_id,
            from_state=WorkflowState.NEEDS_REVIEW.value,
            to_state=WorkflowState.APPROVED.value,
            stage_name="MANUAL_REVIEW",
            status="SUCCESS",
            stage_result={"outcome": "APPROVE", "reviewer_id": submission.reviewer_id, "reason": approval_reason},
            started_at=datetime.utcnow(),
            completed_at=datetime.utcnow(),
        ))
        await db.commit()
        return {"message": f"Invoice approved by reviewer: {approval_reason}", "processing_id": processing_id}

    # ── Action: RESUME (re-evaluate pipeline) ─────────────────────────────────
    invoice.workflow_state = WorkflowState.EXTRACTED.value
    await db.commit()

    import asyncio
    asyncio.create_task(resume_after_review(processing_id))

    return {
        "message": "Corrections recorded. Pipeline re-evaluation resumed.",
        "processing_id": processing_id,
        "corrections_applied": len(submission.corrections),
        "notes": officer_reason,
    }


@router.get("/invoices/{processing_id}/reviews")
async def get_review_history(
    processing_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get all manual review records for an invoice."""
    reviews = (
        await db.execute(
            select(ManualReview)
            .where(ManualReview.processing_id == processing_id)
            .order_by(ManualReview.reviewed_at)
        )
    ).scalars().all()

    return [
        {
            "id": r.id,
            "field_name": r.field_name,
            "original_value": r.original_value,
            "corrected_value": r.corrected_value,
            "reviewer_id": r.reviewer_id,
            "correction_reason": r.correction_reason,
            "reviewed_at": r.reviewed_at.isoformat(),
        }
        for r in reviews
    ]
