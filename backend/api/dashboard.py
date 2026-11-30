"""Dashboard and vendor API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from backend.database import get_db
from backend.models.invoice import InvoiceRecord
from backend.models.vendor import Vendor, PurchaseOrder
from backend.schemas.decision import DashboardStats

router = APIRouter(tags=["Dashboard"])


@router.get("/dashboard/stats", response_model=DashboardStats)
async def dashboard_stats(db: AsyncSession = Depends(get_db)):
    total = await db.scalar(select(func.count()).select_from(InvoiceRecord)) or 0

    async def count_state(states):
        return await db.scalar(
            select(func.count()).select_from(InvoiceRecord).where(
                InvoiceRecord.workflow_state.in_(states)
            )
        ) or 0

    return DashboardStats(
        total=total,
        received=await count_state(["RECEIVED", "EXTRACTING", "EXTRACTED",
                                    "VALIDATING", "MATCHING_PO", "DUPLICATE_CHECKED",
                                    "DECISION_PENDING"]),
        processing=await count_state(["EXTRACTING", "VALIDATING", "MATCHING_PO",
                                      "DUPLICATE_CHECKED", "DECISION_PENDING"]),
        approved=await count_state(["APPROVED"]),
        rejected=await count_state(["REJECTED"]),
        needs_review=await count_state(["NEEDS_REVIEW"]),
        failed=await count_state(["FAILED"]),
    )
