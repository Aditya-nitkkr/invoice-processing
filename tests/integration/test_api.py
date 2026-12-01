import pytest
import io
from httpx import AsyncClient, ASGITransport
from backend.main import app
from backend.database import init_db

@pytest.mark.asyncio
async def test_health_check():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/health")
        assert res.status_code == 200
        assert res.json() == {"status": "ok", "version": "1.0.0"}

@pytest.mark.asyncio
async def test_dashboard_stats():
    await init_db()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/v1/dashboard/stats")
        assert res.status_code == 200
        data = res.json()
        assert "total" in data
        assert "approved" in data
        assert "needs_review" in data

@pytest.mark.asyncio
async def test_upload_invoice_rejects_non_pdf():
    await init_db()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        files = {"file": ("test.txt", b"plain text invoice", "text/plain")}
        res = await client.post("/api/v1/invoices/upload", files=files)
        assert res.status_code == 400
        assert "Only PDF" in res.json()["detail"]

@pytest.mark.asyncio
async def test_upload_sample_pdf_and_query_status():
    from unittest.mock import AsyncMock, patch

    await init_db()
    transport = ASGITransport(app=app)
    with patch("backend.api.invoices.process_invoice", new=AsyncMock()):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Upload one of our generated sample PDFs (with unique suffix to avoid hash collision across runs)
            import time
            pdf_path = "sample_data/invoices/01_clean_valid_invoice.pdf"
            with open(pdf_path, "rb") as f:
                pdf_bytes = f.read() + f"\n% test-{time.time_ns()}".encode()

            files = {"file": ("01_clean_valid_invoice.pdf", pdf_bytes, "application/pdf")}
            res = await client.post("/api/v1/invoices/upload", files=files)
            assert res.status_code == 200
            data = res.json()
            processing_id = data["processing_id"]
            assert processing_id.startswith("INV-")

            # Query status
            status_res = await client.get(f"/api/v1/invoices/{processing_id}/status")
            assert status_res.status_code == 200
            status_data = status_res.json()
            assert status_data["processing_id"] == processing_id

            # Test invoice deletion
            del_res = await client.delete(f"/api/v1/invoices/{processing_id}")
            assert del_res.status_code == 200
            assert "deleted successfully" in del_res.json()["message"]

            # Confirm 404 after deletion
            status_after_del = await client.get(f"/api/v1/invoices/{processing_id}/status")
            assert status_after_del.status_code == 404


@pytest.mark.asyncio
async def test_procurement_po_and_vendor_crud():
    await init_db()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create Vendor
        v_res = await client.post(
            "/api/v1/procurement/vendors",
            json={
                "vendor_id": "VEND-TEST-PROC",
                "name": "Procurement Test Vendor Pvt Ltd",
                "gstin": "29BBBBB2222B2Z2",
                "payment_terms": "Net 45",
            },
        )
        assert v_res.status_code == 200

        # Create PO for this Vendor
        po_res = await client.post(
            "/api/v1/procurement/purchase-orders",
            json={
                "po_id": "PO-TEST-PROC-001",
                "vendor_id": "VEND-TEST-PROC",
                "approved_amount": 75000.0,
                "currency": "INR",
                "description": "Office IT Equipment",
            },
        )
        assert po_res.status_code == 200

        # Query POs
        get_pos = await client.get("/api/v1/purchase-orders?vendor_id=VEND-TEST-PROC")
        assert get_pos.status_code == 200
        po_list = get_pos.json()
        assert len(po_list) == 1
        assert po_list[0]["po_id"] == "PO-TEST-PROC-001"
        assert po_list[0]["approved_amount"] == 75000.0

        # Delete PO
        del_po = await client.delete("/api/v1/procurement/purchase-orders/PO-TEST-PROC-001")
        assert del_po.status_code == 200

        # Delete Vendor
        del_v = await client.delete("/api/v1/procurement/vendors/VEND-TEST-PROC")
        assert del_v.status_code == 200


@pytest.mark.asyncio
async def test_list_and_run_sample_invoice():
    from unittest.mock import AsyncMock, patch

    await init_db()
    transport = ASGITransport(app=app)
    with patch("backend.api.invoices.process_invoice", new=AsyncMock()):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            list_res = await client.get("/api/v1/invoices/samples")
            assert list_res.status_code == 200
            samples = list_res.json()["samples"]
            assert len(samples) >= 1
            sample_name = samples[-1]["filename"]

            pdf_res = await client.get(f"/api/v1/invoices/samples/{sample_name}/pdf")
            assert pdf_res.status_code == 200
            assert pdf_res.headers["content-type"] == "application/pdf"
            assert "inline" in pdf_res.headers.get("content-disposition", "")

            run_res = await client.post(f"/api/v1/invoices/samples/{sample_name}/run")
            assert run_res.status_code == 200, run_res.text
            pid = run_res.json()["processing_id"]

            # Clean up created record
            del_res = await client.delete(f"/api/v1/invoices/{pid}")
            assert del_res.status_code == 200

