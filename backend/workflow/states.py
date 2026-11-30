"""
Workflow state definitions and allowed transitions.
Central place for all state machine constants.
"""

from __future__ import annotations

from enum import Enum


class WorkflowState(str, Enum):
    RECEIVED = "RECEIVED"
    EXTRACTING = "EXTRACTING"
    EXTRACTED = "EXTRACTED"
    VALIDATING = "VALIDATING"
    VALIDATED = "VALIDATED"
    MATCHING_PO = "MATCHING_PO"
    PO_MATCHED = "PO_MATCHED"
    DUPLICATE_CHECKED = "DUPLICATE_CHECKED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    DECISION_PENDING = "DECISION_PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class DecisionOutcome(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class RuleStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARNING = "WARNING"
    SKIPPED = "SKIPPED"


class RuleSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class DocumentType(str, Enum):
    MACHINE_READABLE = "MACHINE_READABLE"
    SCANNED = "SCANNED"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class ExtractionMethod(str, Enum):
    PDFPLUMBER = "pdfplumber"
    PYMUPDF = "pymupdf"
    OCR = "ocr"
    LLM = "llm"


# Valid state transitions — only these are allowed
ALLOWED_TRANSITIONS: dict[WorkflowState, list[WorkflowState]] = {
    WorkflowState.RECEIVED: [WorkflowState.EXTRACTING, WorkflowState.FAILED],
    WorkflowState.EXTRACTING: [WorkflowState.EXTRACTED, WorkflowState.FAILED, WorkflowState.NEEDS_REVIEW],
    WorkflowState.EXTRACTED: [WorkflowState.VALIDATING],
    WorkflowState.VALIDATING: [WorkflowState.VALIDATED, WorkflowState.NEEDS_REVIEW, WorkflowState.FAILED],
    WorkflowState.VALIDATED: [WorkflowState.MATCHING_PO],
    WorkflowState.MATCHING_PO: [WorkflowState.PO_MATCHED, WorkflowState.NEEDS_REVIEW, WorkflowState.FAILED],
    WorkflowState.PO_MATCHED: [WorkflowState.DUPLICATE_CHECKED],
    WorkflowState.DUPLICATE_CHECKED: [WorkflowState.DECISION_PENDING, WorkflowState.NEEDS_REVIEW, WorkflowState.REJECTED],
    WorkflowState.NEEDS_REVIEW: [WorkflowState.VALIDATING, WorkflowState.REJECTED, WorkflowState.APPROVED],
    WorkflowState.DECISION_PENDING: [WorkflowState.APPROVED, WorkflowState.REJECTED, WorkflowState.NEEDS_REVIEW],
    WorkflowState.APPROVED: [],
    WorkflowState.REJECTED: [],
    WorkflowState.FAILED: [WorkflowState.EXTRACTING],  # retry
}

TERMINAL_STATES = {WorkflowState.APPROVED, WorkflowState.REJECTED, WorkflowState.FAILED}


def is_valid_transition(from_state: WorkflowState, to_state: WorkflowState) -> bool:
    return to_state in ALLOWED_TRANSITIONS.get(from_state, [])
