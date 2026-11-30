import pytest
from backend.workflow.states import WorkflowState, is_valid_transition

def test_valid_transitions():
    assert is_valid_transition(WorkflowState.RECEIVED, WorkflowState.EXTRACTING)
    assert is_valid_transition(WorkflowState.EXTRACTING, WorkflowState.EXTRACTED)
    assert is_valid_transition(WorkflowState.EXTRACTED, WorkflowState.VALIDATING)
    assert is_valid_transition(WorkflowState.VALIDATING, WorkflowState.VALIDATED)
    assert is_valid_transition(WorkflowState.VALIDATED, WorkflowState.MATCHING_PO)
    assert is_valid_transition(WorkflowState.MATCHING_PO, WorkflowState.PO_MATCHED)
    assert is_valid_transition(WorkflowState.PO_MATCHED, WorkflowState.DUPLICATE_CHECKED)
    assert is_valid_transition(WorkflowState.DUPLICATE_CHECKED, WorkflowState.DECISION_PENDING)
    assert is_valid_transition(WorkflowState.DECISION_PENDING, WorkflowState.APPROVED)
    assert is_valid_transition(WorkflowState.DECISION_PENDING, WorkflowState.REJECTED)
    assert is_valid_transition(WorkflowState.DECISION_PENDING, WorkflowState.NEEDS_REVIEW)
    assert is_valid_transition(WorkflowState.NEEDS_REVIEW, WorkflowState.VALIDATING)

def test_invalid_transitions():
    # Direct jump from RECEIVED to APPROVED must be prohibited
    assert not is_valid_transition(WorkflowState.RECEIVED, WorkflowState.APPROVED)
    assert not is_valid_transition(WorkflowState.EXTRACTED, WorkflowState.APPROVED)
    assert not is_valid_transition(WorkflowState.APPROVED, WorkflowState.EXTRACTING)
