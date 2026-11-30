"""
Validation service: Structural + Business + Financial checks.
Every check produces a ValidationResult. Never raises — always returns results.
The LLM is never involved here. All logic is deterministic.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone, date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.models.invoice import InvoiceRecord
from backend.models.vendor import Vendor
from backend.models.workflow import WorkflowTransition
from backend.schemas.invoice_extraction import InvoiceExtraction
from backend.schemas.decision import ValidationResult, ValidationReport
from backend.workflow.states import WorkflowState, RuleStatus, RuleSeverity
from backend.rules.policy_loader import get_policy
from backend.audit.logger import log_event

logger = logging.getLogger(__name__)

ROUNDING_TOLERANCE = Decimal("1.00")  # ₹1.00 absolute rounding tolerance (handles rounding differences in regex extraction)


def _r(v) -> Decimal | None:
    """Safe Decimal conversion."""
    if v is None:
        return None
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return None


def _pass(rule_id, rule_name, category, severity=RuleSeverity.INFO, evidence=None) -> ValidationResult:
    return ValidationResult(
        rule_id=rule_id, rule_name=rule_name, category=category,
        status=RuleStatus.PASS, severity=severity,
        supporting_evidence=evidence or {},
    )


def _fail(rule_id, rule_name, category, severity, expected, actual, reason, action=None, evidence=None) -> ValidationResult:
    return ValidationResult(
        rule_id=rule_id, rule_name=rule_name, category=category,
        status=RuleStatus.FAIL, severity=severity,
        expected=expected, actual=actual,
        failure_reason=reason, suggested_action=action,
        supporting_evidence=evidence or {},
    )


def _warn(rule_id, rule_name, category, severity, reason, evidence=None) -> ValidationResult:
    return ValidationResult(
        rule_id=rule_id, rule_name=rule_name, category=category,
        status=RuleStatus.WARNING, severity=severity,
        failure_reason=reason,
        supporting_evidence=evidence or {},
    )


# ── Structural Validation ─────────────────────────────────────────────────────

def validate_structural(extraction: InvoiceExtraction, policy) -> list[ValidationResult]:
    results = []

    # S001: Invoice number present
    if extraction.invoice_number.value is None:
        results.append(_fail("S001", "Invoice Number Present", "STRUCTURAL",
            RuleSeverity.HIGH, "Non-null invoice number", None,
            "Invoice number was not found in the document.",
            "Check document for invoice/bill number. Provide manually if missing."))
    else:
        results.append(_pass("S001", "Invoice Number Present", "STRUCTURAL", RuleSeverity.HIGH))

    # S002: Invoice date present
    if extraction.invoice_date.value is None:
        results.append(_fail("S002", "Invoice Date Present", "STRUCTURAL",
            RuleSeverity.HIGH, "Non-null date", None,
            "Invoice date not found.",
            "Provide invoice date manually."))
    else:
        # S003: Date parseable
        try:
            from dateutil import parser as dp
            dp.parse(str(extraction.invoice_date.value))
            results.append(_pass("S002", "Invoice Date Present", "STRUCTURAL", RuleSeverity.HIGH))
            results.append(_pass("S003", "Invoice Date Parseable", "STRUCTURAL", RuleSeverity.MEDIUM))
        except Exception:
            results.append(_pass("S002", "Invoice Date Present", "STRUCTURAL", RuleSeverity.HIGH))
            results.append(_fail("S003", "Invoice Date Parseable", "STRUCTURAL",
                RuleSeverity.MEDIUM, "Valid date format", extraction.invoice_date.value,
                "Date value cannot be parsed.",
                "Correct the date format."))

    # S004: Vendor name present
    if extraction.vendor_name.value is None:
        results.append(_fail("S004", "Vendor Name Present", "STRUCTURAL",
            RuleSeverity.HIGH, "Non-null vendor name", None,
            "Vendor name not found in document.",
            "Identify vendor and provide name manually."))
    else:
        results.append(_pass("S004", "Vendor Name Present", "STRUCTURAL", RuleSeverity.HIGH))

    # S005: Total amount present
    if extraction.total_amount.value is None:
        results.append(_fail("S005", "Total Amount Present", "STRUCTURAL",
            RuleSeverity.CRITICAL, "Non-null amount", None,
            "Invoice total amount not found.",
            "Locate total amount in document and provide manually."))
    else:
        amt = _r(extraction.total_amount.value)
        if amt is None or amt <= 0:
            results.append(_fail("S005", "Total Amount Valid", "STRUCTURAL",
                RuleSeverity.CRITICAL, "Positive amount", extraction.total_amount.value,
                "Total amount is zero, negative, or not a valid number.",
                "Verify total amount in document."))
        else:
            results.append(_pass("S005", "Total Amount Present", "STRUCTURAL", RuleSeverity.CRITICAL))

    # S006: Currency present
    if extraction.currency.value is None:
        results.append(_warn("S006", "Currency Present", "STRUCTURAL",
            RuleSeverity.MEDIUM,
            "Currency not explicitly stated. Will attempt to infer from vendor records.",
            {"extraction_method": extraction.currency.extraction_method}))
    else:
        results.append(_pass("S006", "Currency Present", "STRUCTURAL", RuleSeverity.MEDIUM))

    return results


# ── Business Validation ───────────────────────────────────────────────────────

async def validate_business(
    extraction: InvoiceExtraction,
    policy,
    db: AsyncSession,
) -> list[ValidationResult]:
    results = []

    # B001: Supported currency
    currency = extraction.currency.value
    if currency and str(currency).upper() not in [c.upper() for c in policy.supported_currencies]:
        results.append(_fail("B001", "Supported Currency", "BUSINESS",
            RuleSeverity.HIGH,
            f"One of {policy.supported_currencies}",
            currency,
            f"Currency '{currency}' is not in the supported list.",
            "Confirm currency with vendor. Add to supported list if appropriate."))
    elif currency:
        results.append(_pass("B001", "Supported Currency", "BUSINESS", RuleSeverity.HIGH))
    else:
        results.append(_warn("B001", "Supported Currency", "BUSINESS", RuleSeverity.MEDIUM,
            "Currency unknown — skipping currency validation."))

    # B002: Invoice date within policy window
    if extraction.invoice_date.value:
        try:
            from dateutil import parser as dp
            inv_date = dp.parse(str(extraction.invoice_date.value)).date()
            today = datetime.now(timezone.utc).date()
            days_old = (today - inv_date).days
            days_future = (inv_date - today).days

            if days_old > policy.invoice_date.max_days_in_past:
                results.append(_fail("B002", "Invoice Date Policy", "BUSINESS",
                    RuleSeverity.MEDIUM,
                    f"Within {policy.invoice_date.max_days_in_past} days",
                    f"{days_old} days old",
                    f"Invoice date is {days_old} days in the past, exceeding the {policy.invoice_date.max_days_in_past}-day limit.",
                    "Confirm invoice date with vendor.",
                    {"invoice_date": str(inv_date), "today": str(today)}))
            elif days_future > policy.invoice_date.max_days_in_future:
                results.append(_fail("B002", "Invoice Date Policy", "BUSINESS",
                    RuleSeverity.MEDIUM,
                    f"Not more than {policy.invoice_date.max_days_in_future} days in future",
                    f"{days_future} days in future",
                    f"Invoice date is {days_future} days in the future.",
                    "Verify this is not a data entry error.",
                    {"invoice_date": str(inv_date), "today": str(today)}))
            else:
                results.append(_pass("B002", "Invoice Date Policy", "BUSINESS", RuleSeverity.MEDIUM,
                    {"invoice_date": str(inv_date), "days_old": days_old}))
        except Exception:
            results.append(_warn("B002", "Invoice Date Policy", "BUSINESS", RuleSeverity.MEDIUM,
                "Could not parse invoice date for policy check."))

    # B003: GSTIN format (if present)
    gstin = extraction.vendor_gstin.value
    if gstin:
        import re
        gstin_pattern = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
        if not gstin_pattern.match(str(gstin).upper()):
            results.append(_warn("B003", "GSTIN Format", "BUSINESS", RuleSeverity.LOW,
                f"GSTIN '{gstin}' does not match expected format (e.g. 29AAAAA1234A1Z5).",
                {"extracted_gstin": gstin}))
        else:
            results.append(_pass("B003", "GSTIN Format", "BUSINESS", RuleSeverity.LOW,
                {"gstin": gstin}))
    elif policy.vendor.gstin_required:
        results.append(_fail("B003", "GSTIN Present", "BUSINESS",
            RuleSeverity.MEDIUM, "GSTIN number", None,
            "GSTIN is required by company policy but not found on invoice.",
            "Request GSTIN from vendor."))
    else:
        results.append(_warn("B003", "GSTIN Present", "BUSINESS", RuleSeverity.LOW,
            "GSTIN not found on invoice — not required by current policy."))

    return results


# ── Financial Validation ──────────────────────────────────────────────────────

def validate_financial(extraction: InvoiceExtraction, policy) -> list[ValidationResult]:
    results = []
    items = extraction.line_items
    tax_inclusive = extraction.tax_inclusive

    # F001: Line items present
    if not items:
        results.append(_warn("F001", "Line Items Present", "FINANCIAL", RuleSeverity.LOW,
            "No line items found. Cannot verify subtotal calculation."))
        return results
    results.append(_pass("F001", "Line Items Present", "FINANCIAL", RuleSeverity.LOW,
        {"count": len(items)}))

    # F002: Individual line totals
    line_total_errors = []
    computed_subtotal = Decimal("0")
    for i, item in enumerate(items):
        q = _r(item.quantity)
        up = _r(item.unit_price)
        disc = _r(item.discount) or Decimal("0")
        stated_total = _r(item.line_total)
        if q is not None and up is not None:
            expected = (q * up - disc).quantize(Decimal("0.01"), ROUND_HALF_UP)
            computed_subtotal += expected
            if stated_total is not None:
                diff = abs(expected - stated_total)
                if diff > ROUNDING_TOLERANCE:
                    line_total_errors.append({
                        "line": i + 1,
                        "description": item.description,
                        "expected": float(expected),
                        "stated": float(stated_total),
                        "diff": float(diff),
                    })
        elif item.line_total is not None:
            computed_subtotal += _r(item.line_total) or Decimal("0")

    if line_total_errors:
        results.append(_fail("F002", "Line Item Totals", "FINANCIAL",
            RuleSeverity.MEDIUM,
            "Line totals = qty × unit_price − discount",
            f"{len(line_total_errors)} line(s) have discrepancies",
            f"{len(line_total_errors)} line item(s) have calculation errors.",
            "Review line items and correct quantities, prices, or discounts.",
            {"errors": line_total_errors}))
    else:
        results.append(_pass("F002", "Line Item Totals", "FINANCIAL", RuleSeverity.MEDIUM))

    # F003: Subtotal check
    stated_subtotal = _r(extraction.subtotal.value)
    if stated_subtotal is not None and computed_subtotal > 0:
        diff = abs(stated_subtotal - computed_subtotal)
        if diff > ROUNDING_TOLERANCE:
            results.append(_fail("F003", "Subtotal Verification", "FINANCIAL",
                RuleSeverity.HIGH,
                float(computed_subtotal),
                float(stated_subtotal),
                f"Stated subtotal differs from sum of line items by {float(diff):.2f}.",
                "Verify line items add up to stated subtotal.",
                {"computed": float(computed_subtotal), "stated": float(stated_subtotal)}))
        else:
            results.append(_pass("F003", "Subtotal Verification", "FINANCIAL", RuleSeverity.HIGH,
                {"computed": float(computed_subtotal), "stated": float(stated_subtotal)}))
    else:
        results.append(_warn("F003", "Subtotal Verification", "FINANCIAL", RuleSeverity.MEDIUM,
            "Cannot verify subtotal: missing stated subtotal or line items lack qty/price."))

    # F004: Tax + Total reconciliation
    total = _r(extraction.total_amount.value)
    if total is not None and stated_subtotal is not None:
        tax_sum = sum(
            _r(t.tax_amount) or Decimal("0")
            for t in extraction.tax_details
        )
        charges_sum = sum(
            _r(c.amount) or Decimal("0")
            for c in extraction.additional_charges
        )
        discount_total = _r(extraction.discount_total.value) or Decimal("0")

        if tax_inclusive is True:
            # Tax embedded: total should equal subtotal (already includes tax) + charges - discounts
            expected_total_excl = (stated_subtotal + charges_sum - discount_total).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            )
            diff = abs(total - expected_total_excl)
            best_expected = expected_total_excl
        else:
            # Tax separate (or unknown): total = subtotal + taxes + charges - discounts
            expected_total_incl = (stated_subtotal + tax_sum + charges_sum - discount_total).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            )
            diff = abs(total - expected_total_incl)
            best_expected = expected_total_incl

            # If tax_inclusive is None (unknown), also check the tax-exclusive version
            # and pass if either matches — avoids false failures when tax treatment unknown
            if tax_inclusive is None:
                alt_expected = (stated_subtotal + charges_sum - discount_total).quantize(
                    Decimal("0.01"), ROUND_HALF_UP
                )
                alt_diff = abs(total - alt_expected)
                if alt_diff < diff:
                    diff = alt_diff
                    best_expected = alt_expected

        if diff > ROUNDING_TOLERANCE:
            results.append(_fail("F004", "Total Amount Reconciliation", "FINANCIAL",
                RuleSeverity.HIGH,  # Downgraded from CRITICAL — regex extraction may miss some charges
                float(best_expected),
                float(total),
                (
                    f"Total {float(total):.2f} does not match computed total {float(best_expected):.2f} "
                    f"(diff: {float(diff):.2f}). "
                    f"Tax treatment: {'inclusive' if tax_inclusive else 'exclusive/unknown'}."
                ),
                "Verify the tax calculation method (inclusive vs exclusive) and all charge amounts.",
                {
                    "subtotal": float(stated_subtotal),
                    "tax_sum": float(tax_sum),
                    "charges_sum": float(charges_sum),
                    "discount_total": float(discount_total),
                    "tax_inclusive": tax_inclusive,
                    "computed_total": float(best_expected),
                    "stated_total": float(total),
                }))
        else:
            results.append(_pass("F004", "Total Amount Reconciliation", "FINANCIAL",
                RuleSeverity.HIGH, {
                    "tax_inclusive": tax_inclusive,
                    "subtotal": float(stated_subtotal),
                    "total": float(total),
                    "diff": float(diff),
                }))
    else:
        results.append(_warn("F004", "Total Amount Reconciliation", "FINANCIAL",
            RuleSeverity.HIGH,
            "Cannot reconcile total: missing subtotal or total amount."))

    return results


# ── Orchestrator ──────────────────────────────────────────────────────────────

async def run_validation(
    db: AsyncSession,
    processing_id: str,
) -> ValidationReport:
    from backend.schemas.invoice_extraction import InvoiceExtraction as IE

    start_time = datetime.utcnow()
    policy = get_policy()

    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice or not invoice.extracted_data:
        raise ValueError(f"No extraction data for {processing_id}")

    extraction = IE.model_validate(invoice.extracted_data)

    # Run all three validation categories
    structural = validate_structural(extraction, policy)
    business = await validate_business(extraction, policy, db)
    financial = validate_financial(extraction, policy)

    all_results = structural + business + financial
    passed = sum(1 for r in all_results if r.status == RuleStatus.PASS)
    failed = sum(1 for r in all_results if r.status == RuleStatus.FAIL)
    warnings = sum(1 for r in all_results if r.status == RuleStatus.WARNING)

    report = ValidationReport(
        processing_id=processing_id,
        total_checks=len(all_results),
        passed=passed,
        failed=failed,
        warnings=warnings,
        results=all_results,
        overall_pass=(failed == 0),
    )

    # Determine next state
    # Only CRITICAL failures block auto-processing — HIGH failures go to NEEDS_REVIEW
    critical_failures = [
        r for r in all_results
        if r.status == RuleStatus.FAIL and r.severity == RuleSeverity.CRITICAL
    ]
    high_failures = [
        r for r in all_results
        if r.status == RuleStatus.FAIL and r.severity == RuleSeverity.HIGH
    ]
    if critical_failures:
        next_state = WorkflowState.NEEDS_REVIEW
    elif high_failures:
        next_state = WorkflowState.NEEDS_REVIEW
    else:
        next_state = WorkflowState.VALIDATED

    # Persist
    invoice.validation_results = report.model_dump()
    invoice.workflow_state = next_state.value
    invoice.updated_at = datetime.utcnow()

    end_time = datetime.utcnow()
    db.add(WorkflowTransition(
        processing_id=processing_id,
        from_state=WorkflowState.VALIDATING.value,
        to_state=next_state.value,
        stage_name="VALIDATION",
        status="SUCCESS",
        stage_result={"passed": passed, "failed": failed, "warnings": warnings},
        duration_ms=int((end_time - start_time).total_seconds() * 1000),
        started_at=start_time,
        completed_at=end_time,
    ))

    await log_event(db, event_type="VALIDATION_COMPLETE", processing_id=processing_id,
        event_data={"passed": passed, "failed": failed, "warnings": warnings,
                    "next_state": next_state.value})
    await db.commit()

    logger.info("Validation complete: %s → passed=%d failed=%d warnings=%d → %s",
                processing_id, passed, failed, warnings, next_state.value)
    return report
