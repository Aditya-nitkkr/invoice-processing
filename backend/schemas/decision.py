"""
Pydantic schemas for validation results, PO matching, duplicate detection,
and the final decision. Used for API responses and DB JSON blobs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from backend.workflow.states import DecisionOutcome, RuleSeverity, RuleStatus


# ── Validation ────────────────────────────────────────────────────────────────

class ValidationResult(BaseModel):
    rule_id: str
    rule_name: str
    category: str           # STRUCTURAL | BUSINESS | FINANCIAL
    status: RuleStatus
    severity: RuleSeverity
    expected: Any = None
    actual: Any = None
    failure_reason: str | None = None
    supporting_evidence: dict = Field(default_factory=dict)
    suggested_action: str | None = None


class ValidationReport(BaseModel):
    processing_id: str
    total_checks: int
    passed: int
    failed: int
    warnings: int
    results: list[ValidationResult]
    overall_pass: bool


# ── PO Matching ───────────────────────────────────────────────────────────────

class POCandidate(BaseModel):
    po_id: str
    vendor_id: str
    vendor_name: str
    po_status: str
    approved_amount: float
    remaining_balance: float
    currency: str
    confidence_score: float
    match_reasons: list[str]
    mismatch_reasons: list[str]


class POMatchResult(BaseModel):
    processing_id: str
    matched_po_id: str | None
    match_confidence: float | None
    match_outcome: str    # UNIQUE_MATCH | NO_MATCH | MULTI_MATCH | INSUFFICIENT_EVIDENCE
    candidates: list[POCandidate]
    amount_difference: float | None = None
    amount_difference_pct: float | None = None
    within_tolerance: bool | None = None
    tolerance_used: float | None = None


# ── Duplicate Detection ────────────────────────────────────────────────────────

class DuplicateMatch(BaseModel):
    processing_id: str
    duplicate_type: str    # EXACT_HASH | BUSINESS_LEVEL | POTENTIAL
    matched_processing_id: str
    matched_invoice_number: str | None
    matched_vendor: str | None
    matched_date: str | None
    matched_amount: float | None
    evidence: dict


class DuplicateResult(BaseModel):
    processing_id: str
    is_duplicate: bool
    duplicate_type: str | None    # EXACT_HASH | BUSINESS_LEVEL | POTENTIAL | None
    matches: list[DuplicateMatch]
    recommended_action: str       # REJECT | MANUAL_REVIEW | PASS


# ── Decision Engine ────────────────────────────────────────────────────────────

class RuleEvaluation(BaseModel):
    rule_id: str
    rule_name: str
    status: RuleStatus
    severity: RuleSeverity
    expected: Any = None
    actual: Any = None
    explanation: str
    evidence: dict = Field(default_factory=dict)


class FinalDecision(BaseModel):
    processing_id: str
    outcome: DecisionOutcome
    confidence: str                        # HIGH | MEDIUM | LOW
    summary: str                           # Short human-readable explanation
    reviewer_notes: str | None = None      # Inspection officer notes or rejection reason
    reviewed_by: str | None = None         # Officer/reviewer identity
    rules_evaluated: list[RuleEvaluation]
    triggering_rules: list[str]            # Rule IDs that drove the outcome
    unresolved_issues: list[str]
    final_amount: float | None
    currency: str | None
    po_id: str | None
    remaining_po_balance: float | None
    policy_version: str
    decided_at: datetime = Field(default_factory=datetime.utcnow)


# ── API Response schemas ────────────────────────────────────────────────────────

class InvoiceUploadResponse(BaseModel):
    processing_id: str
    status: str
    message: str
    file_hash: str


class InvoiceStatusResponse(BaseModel):
    processing_id: str
    workflow_state: str
    doc_type: str
    invoice_number: str | None
    vendor_name: str | None
    total_amount: float | None
    currency: str | None
    created_at: datetime
    updated_at: datetime
    last_error: str | None


class DashboardStats(BaseModel):
    total: int
    received: int
    processing: int
    approved: int
    rejected: int
    needs_review: int
    failed: int
