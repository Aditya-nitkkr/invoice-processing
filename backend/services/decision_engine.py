"""
Decision Engine — deterministic, rule-based.
Evaluates rules in priority order and emits APPROVE / REJECT / MANUAL_REVIEW.
The LLM is never involved in this decision.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.models.invoice import InvoiceRecord
from backend.models.vendor import PurchaseOrder, Vendor
from backend.models.workflow import WorkflowTransition
from backend.schemas.decision import FinalDecision, RuleEvaluation
from backend.workflow.states import WorkflowState, DecisionOutcome, RuleStatus, RuleSeverity
from backend.rules.policy_loader import get_policy
from backend.audit.logger import log_event

logger = logging.getLogger(__name__)


def _eval(rule_id, rule_name, status, severity, explanation,
          expected=None, actual=None, evidence=None) -> RuleEvaluation:
    return RuleEvaluation(
        rule_id=rule_id,
        rule_name=rule_name,
        status=status,
        severity=severity,
        expected=expected,
        actual=actual,
        explanation=explanation,
        evidence=evidence or {},
    )


async def run_decision_engine(
    db: AsyncSession,
    processing_id: str,
) -> FinalDecision:
    start_time = datetime.utcnow()
    policy = get_policy()

    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice:
        raise ValueError(f"Invoice not found: {processing_id}")

    rules: list[RuleEvaluation] = []
    triggering_rules: list[str] = []
    unresolved: list[str] = []
    outcome = DecisionOutcome.APPROVE  # optimistic default

    dup_result = invoice.duplicate_result or {}
    val_result = invoice.validation_results or {}
    po_result = invoice.po_match_result or {}
    vendor_check = val_result.get("vendor_verification", {})

    # ════════════════════════════════════════════════════════════════════
    # PRIORITY 1 — REJECT rules (definitive — stop on first FAIL)
    # ════════════════════════════════════════════════════════════════════

    # R001: Exact document duplicate
    dup_type = dup_result.get("duplicate_type")
    if dup_result.get("is_duplicate") and dup_type in ("EXACT_HASH", "BUSINESS_LEVEL"):
        matches = dup_result.get("matches", [])
        matched_id = matches[0]["matched_processing_id"] if matches else "unknown"
        rules.append(_eval("R001", "Confirmed Duplicate Invoice",
            RuleStatus.FAIL, RuleSeverity.CRITICAL,
            f"This invoice is a confirmed duplicate of {matched_id}. "
            f"Duplicate type: {dup_type}.",
            expected="Unique invoice", actual=f"Duplicate of {matched_id}",
            evidence={"duplicate_type": dup_type, "matched_id": matched_id}))
        triggering_rules.append("R001")
        outcome = DecisionOutcome.REJECT
        return await _finalize(db, invoice, outcome, rules, triggering_rules, unresolved, policy, start_time)

    # R002: Blocked vendor
    approval_status = vendor_check.get("approval_status")
    if approval_status == "BLOCKED":
        vendor_name = vendor_check.get("matched_vendor_name", "Unknown")
        rules.append(_eval("R002", "Blocked Vendor",
            RuleStatus.FAIL, RuleSeverity.CRITICAL,
            f"Vendor '{vendor_name}' is flagged as BLOCKED in the vendor registry. "
            "No invoices may be processed for blocked vendors.",
            expected="APPROVED vendor", actual="BLOCKED",
            evidence={"vendor_id": vendor_check.get("matched_vendor_id"), "vendor_name": vendor_name}))
        triggering_rules.append("R002")
        outcome = DecisionOutcome.REJECT
        return await _finalize(db, invoice, outcome, rules, triggering_rules, unresolved, policy, start_time)

    # ════════════════════════════════════════════════════════════════════
    # PRIORITY 2 — MANUAL REVIEW rules
    # ════════════════════════════════════════════════════════════════════
    needs_review = False

    # M001: Critical fields missing
    val_results_list = val_result.get("results", [])
    critical_fails = [
        r for r in val_results_list
        if r.get("status") == "FAIL" and r.get("severity") in ("CRITICAL", "HIGH")
        and r.get("rule_id") in ("S001", "S004", "S005")
    ]
    if critical_fails:
        field_names = [r.get("rule_name") for r in critical_fails]
        rules.append(_eval("M001", "Critical Fields Missing",
            RuleStatus.FAIL, RuleSeverity.HIGH,
            f"Critical invoice fields are missing: {', '.join(field_names)}. "
            "Human review required to supply missing information.",
            expected="All critical fields present", actual=f"{len(critical_fails)} fields missing",
            evidence={"missing_fields": [r.get("rule_id") for r in critical_fails]}))
        triggering_rules.append("M001")
        needs_review = True
        unresolved.extend([f"Missing: {r.get('rule_name')}" for r in critical_fails])

    # M002: Low extraction confidence
    extracted_data = invoice.extracted_data or {}
    total_conf = extracted_data.get("total_amount", {}).get("confidence")
    if total_conf is not None and total_conf < policy.extraction.confidence_threshold:
        rules.append(_eval("M002", "Low Extraction Confidence",
            RuleStatus.FAIL, RuleSeverity.MEDIUM,
            f"Total amount extraction confidence ({total_conf:.2f}) is below threshold "
            f"({policy.extraction.confidence_threshold}). Values may be inaccurate.",
            expected=f">= {policy.extraction.confidence_threshold}", actual=total_conf,
            evidence={"confidence": total_conf}))
        triggering_rules.append("M002")
        needs_review = True
        unresolved.append(f"Low confidence extraction: {total_conf:.2f}")

    # M003: Vendor not found
    if not vendor_check.get("matched_vendor_id"):
        rules.append(_eval("M003", "Vendor Not Found",
            RuleStatus.FAIL, RuleSeverity.HIGH,
            f"Vendor '{vendor_check.get('extracted_vendor_name', 'Unknown')}' was not found in the vendor registry. "
            f"{len(vendor_check.get('candidates', []))} possible candidates.",
            expected="Registered vendor", actual="Not found",
            evidence={"extracted_name": vendor_check.get("extracted_vendor_name"),
                      "candidates": vendor_check.get("candidates", [])}))
        triggering_rules.append("M003")
        needs_review = True
        unresolved.append("Vendor not registered")

    # M004: Vendor unapproved
    elif approval_status in ("UNAPPROVED", "PENDING"):
        rules.append(_eval("M004", "Vendor Not Approved",
            RuleStatus.FAIL, RuleSeverity.HIGH,
            f"Vendor approval status is '{approval_status}'. "
            "An authorized user must approve this vendor before invoices can be processed.",
            expected="APPROVED", actual=approval_status,
            evidence={"vendor_id": vendor_check.get("matched_vendor_id"),
                      "approval_status": approval_status}))
        triggering_rules.append("M004")
        needs_review = True
        unresolved.append(f"Vendor status: {approval_status}")

    # M005: No PO match
    po_outcome = po_result.get("match_outcome")
    if po_outcome in (None, "NO_MATCH"):
        if not policy.po_matching.require_po_reference:
            rules.append(_eval("M005", "No PO Match Found",
                RuleStatus.WARNING, RuleSeverity.MEDIUM,
                "No matching Purchase Order found. PO reference is not mandatory by policy, "
                "but this invoice requires human review for approval.",
                evidence={"extracted_po": invoice.extracted_po_number}))
        else:
            rules.append(_eval("M005", "No PO Match Found",
                RuleStatus.FAIL, RuleSeverity.HIGH,
                "No matching Purchase Order found. PO reference is required by company policy.",
                expected="Matching PO", actual="No match found",
                evidence={"extracted_po": invoice.extracted_po_number}))
        triggering_rules.append("M005")
        needs_review = True
        unresolved.append("No matching PO")

    # M006: Multiple ambiguous PO matches
    elif po_outcome == "MULTI_MATCH":
        candidates_list = po_result.get("candidates", [])
        rules.append(_eval("M006", "Multiple PO Matches",
            RuleStatus.FAIL, RuleSeverity.HIGH,
            f"{len(candidates_list)} Purchase Orders could match this invoice. "
            "Human must select the correct PO.",
            expected="Single unique PO match", actual=f"{len(candidates_list)} matches",
            evidence={"candidate_po_ids": [c.get("po_id") for c in candidates_list[:5]]}))
        triggering_rules.append("M006")
        needs_review = True
        unresolved.append(f"Ambiguous PO: {len(candidates_list)} candidates")

    # M007: Invoice exceeds PO balance
    elif po_outcome == "UNIQUE_MATCH":
        within_tol = po_result.get("within_tolerance")
        diff_pct = po_result.get("amount_difference_pct")
        diff = po_result.get("amount_difference")
        if within_tol is False:
            rules.append(_eval("M007", "Amount Exceeds PO Balance",
                RuleStatus.FAIL, RuleSeverity.HIGH,
                f"Invoice amount exceeds PO remaining balance by {diff_pct:.1f}% "
                f"(tolerance: {policy.amount_tolerance.percentage}%). "
                f"Difference: {diff:.2f}.",
                expected=f"Within {policy.amount_tolerance.percentage}% tolerance",
                actual=f"{diff_pct:.1f}% over",
                evidence={"amount_difference": diff, "amount_difference_pct": diff_pct,
                          "tolerance": policy.amount_tolerance.percentage}))
            triggering_rules.append("M007")
            needs_review = True
            unresolved.append(f"Amount over PO balance by {diff_pct:.1f}%")

    # M008: Financial reconciliation failure
    fin_fails = [
        r for r in val_results_list
        if r.get("rule_id") == "F004" and r.get("status") == "FAIL"
    ]
    if fin_fails:
        rules.append(_eval("M008", "Financial Total Mismatch",
            RuleStatus.FAIL, RuleSeverity.HIGH,
            "Invoice total does not reconcile with subtotal + tax + charges. "
            "This may indicate a tax interpretation error (inclusive vs exclusive) "
            "or a data extraction error.",
            evidence={"validation_detail": fin_fails[0]}))
        triggering_rules.append("M008")
        needs_review = True
        unresolved.append("Financial reconciliation failed")

    # M009: Potential duplicate
    if dup_result.get("is_duplicate") and dup_type == "POTENTIAL":
        matches_list = dup_result.get("matches", [])
        rules.append(_eval("M009", "Potential Duplicate Detected",
            RuleStatus.WARNING, RuleSeverity.MEDIUM,
            f"Found {len(matches_list)} potentially duplicate invoice(s) with similar "
            "vendor, date, and amount. This may be a legitimate separate invoice or a duplicate.",
            evidence={"potential_matches": [m["matched_processing_id"] for m in matches_list]}))
        triggering_rules.append("M009")
        needs_review = True
        unresolved.append("Potential duplicate — verify with vendor")

    # M010: Date policy violation
    date_fails = [
        r for r in val_results_list
        if r.get("rule_id") == "B002" and r.get("status") == "FAIL"
    ]
    if date_fails:
        rules.append(_eval("M010", "Invoice Date Policy Violation",
            RuleStatus.WARNING, RuleSeverity.MEDIUM,
            date_fails[0].get("failure_reason", "Invoice date outside policy window."),
            evidence=date_fails[0].get("supporting_evidence", {})))
        triggering_rules.append("M010")
        needs_review = True
        unresolved.append("Invoice date outside policy window")

    # ════════════════════════════════════════════════════════════════════
    # PRIORITY 3 — APPROVE (all clear)
    # ════════════════════════════════════════════════════════════════════
    if not needs_review and outcome == DecisionOutcome.APPROVE:
        matched_po_id = invoice.matched_po_id or po_result.get("matched_po_id")
        matched_vendor_name = vendor_check.get("matched_vendor_name", "Unknown")
        rules.append(_eval("A001", "All Checks Passed",
            RuleStatus.PASS, RuleSeverity.INFO,
            f"All mandatory validation, vendor, PO matching, and duplicate checks passed. "
            f"Invoice matched to PO {matched_po_id} and vendor {matched_vendor_name}.",
            evidence={"matched_po_id": matched_po_id, "vendor": matched_vendor_name}))
        outcome = DecisionOutcome.APPROVE
    else:
        outcome = DecisionOutcome.MANUAL_REVIEW

    return await _finalize(db, invoice, outcome, rules, triggering_rules, unresolved, policy, start_time)


async def _finalize(
    db: AsyncSession,
    invoice: InvoiceRecord,
    outcome: DecisionOutcome,
    rules: list[RuleEvaluation],
    triggering_rules: list[str],
    unresolved: list[str],
    policy,
    start_time: datetime,
) -> FinalDecision:
    po_result = invoice.po_match_result or {}
    matched_po_id = invoice.matched_po_id or po_result.get("matched_po_id")
    remaining_balance = None

    from backend.models.workflow import ManualReview

    if matched_po_id:
        po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == matched_po_id))
        if po:
            remaining_balance = float(po.remaining_balance)

    # Check if this invoice underwent manual review inspection
    reviews = (
        await db.execute(
            select(ManualReview)
            .where(ManualReview.processing_id == invoice.processing_id)
            .order_by(ManualReview.reviewed_at.desc())
        )
    ).scalars().all()

    reviewed_by = None
    reviewer_notes = None
    if reviews:
        reviewed_by = reviews[0].reviewer_id
        for r in reviews:
            if r.field_name in ("reviewer_notes", "decision_outcome", "inspection_notes") and r.corrected_value:
                reviewer_notes = r.corrected_value
                break
            elif r.correction_reason:
                reviewer_notes = r.correction_reason

    if not reviewer_notes and invoice.extracted_data and "_reviewer_notes" in invoice.extracted_data:
        rn = invoice.extracted_data["_reviewer_notes"]
        if isinstance(rn, dict):
            reviewer_notes = rn.get("value")
            reviewed_by = rn.get("reviewer_id") or reviewed_by

    if outcome == DecisionOutcome.APPROVE:
        if reviewed_by:
            note_str = f" (Officer Notes: {reviewer_notes})" if reviewer_notes else ""
            summary = (
                f"Invoice APPROVED after manual inspection by AP Officer {reviewed_by}{note_str}. "
                f"All validation and PO matching checks passed. "
                f"Amount: {invoice.total_amount} {invoice.currency}. PO: {matched_po_id}."
            )
            rules.insert(0, _eval(
                "MANUAL_REVIEW_VERIFIED",
                "Manual Inspection Approval",
                RuleStatus.PASS,
                RuleSeverity.INFO,
                f"Inspected & verified by AP Officer {reviewed_by}. Reason: {reviewer_notes or 'All corrections resolved.'}",
                evidence={"reviewer_id": reviewed_by, "notes": reviewer_notes}
            ))
        else:
            summary = (
                f"Invoice APPROVED. All validation, vendor, PO matching, and duplicate checks passed. "
                f"Amount: {invoice.total_amount} {invoice.currency}. PO: {matched_po_id}."
            )
        confidence = "HIGH"
    elif outcome == DecisionOutcome.REJECT:
        if reviewed_by and reviewer_notes:
            summary = f"Invoice REJECTED. Officer Reason ({reviewed_by}): {reviewer_notes}"
        else:
            reason = rules[-1].explanation if rules else "Policy rule violation."
            summary = f"Invoice REJECTED. {reason}"
        confidence = "HIGH"
    else:
        summary = (
            f"Invoice requires MANUAL REVIEW. "
            f"{len(unresolved)} unresolved issue(s): {'; '.join(unresolved[:3])}."
        )
        confidence = "LOW" if len(unresolved) >= 3 else "MEDIUM"

    decision = FinalDecision(
        processing_id=invoice.processing_id,
        outcome=outcome,
        confidence=confidence,
        summary=summary,
        reviewer_notes=reviewer_notes,
        reviewed_by=reviewed_by,
        rules_evaluated=rules,
        triggering_rules=triggering_rules,
        unresolved_issues=unresolved,
        final_amount=float(invoice.total_amount) if invoice.total_amount else None,
        currency=invoice.currency,
        po_id=matched_po_id,
        remaining_po_balance=remaining_balance,
        policy_version=policy.version,
        decided_at=datetime.utcnow(),
    )

    # Determine final workflow state
    state_map = {
        DecisionOutcome.APPROVE: WorkflowState.APPROVED,
        DecisionOutcome.REJECT: WorkflowState.REJECTED,
        DecisionOutcome.MANUAL_REVIEW: WorkflowState.NEEDS_REVIEW,
    }
    final_state = state_map[outcome]

    invoice.decision = decision.model_dump(mode="json")
    invoice.workflow_state = final_state.value
    invoice.updated_at = datetime.utcnow()

    end_time = datetime.utcnow()
    db.add(WorkflowTransition(
        processing_id=invoice.processing_id,
        from_state=WorkflowState.DECISION_PENDING.value,
        to_state=final_state.value,
        stage_name="DECISION_ENGINE",
        status="SUCCESS",
        stage_result={"outcome": outcome.value, "confidence": confidence,
                      "triggering_rules": triggering_rules},
        duration_ms=int((end_time - start_time).total_seconds() * 1000),
        started_at=start_time,
        completed_at=end_time,
    ))

    await log_event(db, event_type="DECISION_MADE", processing_id=invoice.processing_id,
        event_data={
            "outcome": outcome.value,
            "confidence": confidence,
            "triggering_rules": triggering_rules,
            "unresolved_issues": unresolved,
            "policy_version": policy.version,
        })

    # If APPROVED: deduct PO balance inside same transaction
    if outcome == DecisionOutcome.APPROVE and matched_po_id and invoice.total_amount:
        from sqlalchemy import select as _sel
        po = await db.scalar(_sel(PurchaseOrder).where(PurchaseOrder.po_id == matched_po_id))
        if po:
            prev_balance = float(po.remaining_balance)
            po.remaining_balance = max(0.0, prev_balance - float(invoice.total_amount))
            po.previously_invoiced = float(po.previously_invoiced) + float(invoice.total_amount)
            po.previously_approved = float(po.previously_approved) + float(invoice.total_amount)
            po.status = "PARTIALLY_INVOICED" if po.remaining_balance > 0 else "CLOSED"
            po.updated_at = datetime.utcnow()
            logger.info(
                "PO %s balance updated: %.2f → %.2f",
                matched_po_id, prev_balance, float(po.remaining_balance)
            )
            await log_event(db, event_type="PO_BALANCE_UPDATED",
                processing_id=invoice.processing_id,
                event_data={
                    "po_id": matched_po_id,
                    "previous_balance": prev_balance,
                    "new_balance": float(po.remaining_balance),
                    "deducted": float(invoice.total_amount),
                })

    await db.commit()
    logger.info("Decision: %s → %s (confidence=%s)", invoice.processing_id, outcome.value, confidence)
    return decision
