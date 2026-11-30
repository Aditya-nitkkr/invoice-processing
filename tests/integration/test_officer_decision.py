import uuid
from datetime import datetime, timezone
import pytest
from httpx import AsyncClient, ASGITransport
from backend.main import app
from backend.database import AsyncSessionLocal, init_db
from backend.models.invoice import InvoiceRecord
from backend.workflow.states import WorkflowState, DecisionOutcome


@pytest.mark.asyncio
async def test_manual_review_rejection_reason_in_final_decision():
    await init_db()
    uid = uuid.uuid4().hex[:8]
    pid = f"INV-TEST-REJ-{uid}"

    async with AsyncSessionLocal() as db:
        inv = InvoiceRecord(
            processing_id=pid,
            file_hash=f"hash_rej_{uid}",
            original_filename="rej.pdf",
            file_path="dummy.pdf",
            file_size_bytes=1000,
            workflow_state=WorkflowState.NEEDS_REVIEW.value,
            invoice_number="INV-2026-9999",
            total_amount=12000.0,
            currency="INR",
        )
        db.add(inv)
        await db.commit()

    rejection_reason = "GST calculation rate is completely wrong and fraudulent"
    reviewer_id = "officer_tester_01"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "reviewer_id": reviewer_id,
            "action": "REJECT",
            "decision_reason": rejection_reason,
            "corrections": [],
        }
        res = await client.post(f"/api/v1/invoices/{pid}/review", json=payload)
        assert res.status_code == 200, res.text

        detail_res = await client.get(f"/api/v1/invoices/{pid}")
        assert detail_res.status_code == 200
        inv_data = detail_res.json()

        assert inv_data["workflow_state"] == "REJECTED"
        decision = inv_data["decision"]
        assert decision is not None
        assert decision["outcome"] == "REJECT"
        assert decision["reviewer_notes"] == rejection_reason
        assert decision["reviewed_by"] == reviewer_id
        assert rejection_reason in decision["summary"]
        assert reviewer_id in decision["summary"]


@pytest.mark.asyncio
async def test_manual_review_approval_reason_in_final_decision():
    await init_db()
    uid = uuid.uuid4().hex[:8]
    pid = f"INV-TEST-APP-{uid}"

    async with AsyncSessionLocal() as db:
        inv = InvoiceRecord(
            processing_id=pid,
            file_hash=f"hash_app_{uid}",
            original_filename="app.pdf",
            file_path="dummy.pdf",
            file_size_bytes=1000,
            workflow_state=WorkflowState.NEEDS_REVIEW.value,
            invoice_number="INV-2026-8888",
            total_amount=15000.0,
            currency="INR",
        )
        db.add(inv)
        await db.commit()

    approval_reason = "Verified physical goods delivery note signed by warehouse manager"
    reviewer_id = "officer_tester_02"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "reviewer_id": reviewer_id,
            "action": "APPROVE_OVERRIDE",
            "decision_reason": approval_reason,
            "corrections": [],
        }
        res = await client.post(f"/api/v1/invoices/{pid}/review", json=payload)
        assert res.status_code == 200, res.text

        detail_res = await client.get(f"/api/v1/invoices/{pid}")
        assert detail_res.status_code == 200
        inv_data = detail_res.json()

        assert inv_data["workflow_state"] == "APPROVED"
        decision = inv_data["decision"]
        assert decision is not None
        assert decision["outcome"] == "APPROVE"
        assert decision["reviewer_notes"] == approval_reason
        assert decision["reviewed_by"] == reviewer_id
        assert approval_reason in decision["summary"]
        assert reviewer_id in decision["summary"]


@pytest.mark.asyncio
async def test_manual_review_auto_resolve_resume_approves_and_deducts_po():
    import asyncio
    from datetime import timezone
    from sqlalchemy import select
    from backend.models.vendor import PurchaseOrder
    from backend.repositories.vendor_repo import seed_sample_data

    await init_db()
    uid = uuid.uuid4().hex[:8]
    pid = f"INV-TEST-RES-{uid}"
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    async with AsyncSessionLocal() as db:
        await seed_sample_data(db)
        po_before = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == "PO-2026-003"))
        initial_balance = float(po_before.remaining_balance)

        inv = InvoiceRecord(
            processing_id=pid,
            file_hash=f"hash_res_{uid}",
            original_filename="02_missing_invoice_number.pdf",
            file_path="dummy.pdf",
            file_size_bytes=1000,
            workflow_state=WorkflowState.NEEDS_REVIEW.value,
            invoice_number=None,
            total_amount=5900.0,
            currency="INR",
            extracted_vendor_name="Global Office Solutions",
            extracted_data={
                "invoice_number": {"value": None, "confidence": 0.0, "page_number": 1},
                "invoice_date": {"value": today_str, "confidence": 0.98, "page_number": 1},
                "vendor_name": {"value": "Global Office Solutions", "confidence": 0.98, "page_number": 1},
                "vendor_gstin": {"value": "07CCCCC9012C3Z7", "confidence": 0.95, "page_number": 1},
                "po_number": {"value": None, "confidence": 0.0, "page_number": 1},
                "currency": {"value": "INR", "confidence": 0.99, "page_number": 1},
                "subtotal": {"value": 5000.0, "confidence": 0.98, "page_number": 1},
                "tax_details": [{"tax_type": "GST", "tax_rate": 18.0, "tax_amount": 900.0}],
                "total_amount": {"value": 5900.0, "confidence": 0.98, "page_number": 1},
                "tax_inclusive": False,
                "line_items": [{"description": "Office Supplies", "quantity": 5, "unit_price": 1000.0, "line_total": 5000.0}],
            },
        )
        db.add(inv)
        await db.commit()

    inspection_notes = "Auto-resolved PO & supplied missing invoice number from scan"
    reviewer_id = "officer_tester_03"
    fixed_inv_num = f"GOS-RES-{uid}"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "reviewer_id": reviewer_id,
            "action": "RESUME",
            "selected_po_id": "PO-2026-003",
            "selected_vendor_id": "V003",
            "decision_reason": inspection_notes,
            "corrections": [
                {"field_name": "invoice_number", "corrected_value": fixed_inv_num, "correction_reason": "Entered from PDF"},
                {"field_name": "po_number", "corrected_value": "PO-2026-003", "correction_reason": "Auto-resolved using procurement PO registry"},
                {"field_name": "vendor_name", "corrected_value": "Global Office Solutions", "correction_reason": "Verified vendor name from PO"},
            ],
        }
        res = await client.post(f"/api/v1/invoices/{pid}/review", json=payload)
        assert res.status_code == 200, res.text

        # Wait briefly for background resume_after_review task to complete
        for _ in range(20):
            await asyncio.sleep(0.15)
            detail_res = await client.get(f"/api/v1/invoices/{pid}")
            inv_data = detail_res.json()
            if inv_data["workflow_state"] in ("APPROVED", "REJECTED", "NEEDS_REVIEW", "FAILED"):
                break

        assert inv_data["workflow_state"] == "APPROVED", inv_data
        decision = inv_data["decision"]
        assert decision is not None
        assert decision["outcome"] == "APPROVE"
        assert decision["reviewer_notes"] == inspection_notes
        assert decision["reviewed_by"] == reviewer_id
        assert inspection_notes in decision["summary"]

    async with AsyncSessionLocal() as db:
        po_after = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == "PO-2026-003"))
        assert float(po_after.remaining_balance) == pytest.approx(initial_balance - 5900.0, abs=0.01)

