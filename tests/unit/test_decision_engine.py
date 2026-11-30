import uuid
import pytest
from datetime import datetime
from backend.models.invoice import InvoiceRecord
from backend.services.decision_engine import run_decision_engine
from backend.workflow.states import DecisionOutcome, WorkflowState
from backend.database import Base, AsyncSessionLocal, engine
from backend.repositories.vendor_repo import seed_sample_data

@pytest.mark.asyncio
async def test_decision_engine_rejects_confirmed_duplicate():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    uid = uuid.uuid4().hex[:8]
    pid = f"INV-TEST-DUP-{uid}"
    async with AsyncSessionLocal() as db:
        await seed_sample_data(db)

        inv = InvoiceRecord(
            processing_id=pid,
            file_hash=f"hash_dup_{uid}",
            original_filename="dup.pdf",
            file_path="dummy.pdf",
            file_size_bytes=1000,
            workflow_state=WorkflowState.DECISION_PENDING.value,
            invoice_number="INV-2026-0001",
            total_amount=88500.0,
            duplicate_result={
                "is_duplicate": True,
                "duplicate_type": "BUSINESS_LEVEL",
                "matches": [{"matched_processing_id": "INV-ORIG-01"}],
                "recommended_action": "REJECT"
            },
            validation_results={"results": []},
            po_match_result={"match_outcome": "UNIQUE_MATCH", "matched_po_id": "PO-2026-001"}
        )
        db.add(inv)
        await db.commit()

        decision = await run_decision_engine(db, pid)
        assert decision.outcome == DecisionOutcome.REJECT
        assert "R001" in decision.triggering_rules
        assert "duplicate" in decision.summary.lower()

@pytest.mark.asyncio
async def test_decision_engine_needs_review_on_missing_fields():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    uid = uuid.uuid4().hex[:8]
    pid = f"INV-TEST-MISSING-{uid}"
    async with AsyncSessionLocal() as db:
        inv = InvoiceRecord(
            processing_id=pid,
            file_hash=f"hash_missing_{uid}",
            original_filename="missing.pdf",
            file_path="dummy.pdf",
            file_size_bytes=1000,
            workflow_state=WorkflowState.DECISION_PENDING.value,
            invoice_number=None,
            total_amount=5000.0,
            duplicate_result={"is_duplicate": False},
            validation_results={
                "results": [
                    {
                        "rule_id": "S001",
                        "rule_name": "Invoice Number Present",
                        "status": "FAIL",
                        "severity": "HIGH",
                        "failure_reason": "Invoice number missing"
                    }
                ]
            },
            po_match_result={"match_outcome": "NO_MATCH"}
        )
        db.add(inv)
        await db.commit()

        decision = await run_decision_engine(db, pid)
        assert decision.outcome == DecisionOutcome.MANUAL_REVIEW
        assert "M001" in decision.triggering_rules
