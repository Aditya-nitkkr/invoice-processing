"""Vendor and Purchase Order endpoints, including procurement PDF upload."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Optional, List

from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete

from backend.database import get_db
from backend.models.vendor import Vendor, PurchaseOrder
from backend.services.po_parser import parse_po_pdf

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Vendors & POs"])


class POCreateRequest(BaseModel):
    po_id: str
    vendor_id: str
    approved_amount: float
    currency: str = "INR"
    status: str = "OPEN"
    description: Optional[str] = None
    line_items: list[dict] = []
    po_date: Optional[str] = None
    expiry_date: Optional[str] = None


class VendorCreateRequest(BaseModel):
    vendor_id: str
    name: str
    gstin: Optional[str] = None
    aliases: list[str] = []
    payment_terms: Optional[str] = "Net 30"
    approval_status: str = "APPROVED"
    registration_status: str = "ACTIVE"
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    address: Optional[str] = None


@router.get("/vendors")
async def list_vendors(
    q: str = Query("", description="Search by name or GSTIN"),
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
):
    query = select(Vendor).order_by(Vendor.name)
    if q:
        query = query.where(
            Vendor.name.ilike(f"%{q}%") | Vendor.gstin.ilike(f"%{q}%")
        )
    vendors = (await db.execute(query.limit(limit))).scalars().all()
    return [
        {
            "vendor_id": v.vendor_id,
            "name": v.name,
            "aliases": v.aliases,
            "gstin": v.gstin,
            "approval_status": v.approval_status,
            "registration_status": v.registration_status,
            "payment_terms": v.payment_terms,
        }
        for v in vendors
    ]


@router.get("/purchase-orders")
async def list_pos(
    vendor_id: str = Query("", description="Filter by vendor ID"),
    status: str = Query("", description="Filter by PO status"),
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
):
    query = select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc())
    if vendor_id:
        query = query.where(PurchaseOrder.vendor_id == vendor_id)
    if status:
        query = query.where(PurchaseOrder.status == status.upper())
    pos = (await db.execute(query.limit(limit))).scalars().all()
    return [
        {
            "po_id": p.po_id,
            "vendor_id": p.vendor_id,
            "status": p.status,
            "approved_amount": float(p.approved_amount),
            "remaining_balance": float(p.remaining_balance),
            "currency": p.currency,
            "description": p.description,
        }
        for p in pos
    ]


@router.get("/purchase-orders/{po_id}")
async def get_po(po_id: str, db: AsyncSession = Depends(get_db)):
    po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == po_id))
    if not po:
        raise HTTPException(404, f"PO {po_id} not found.")
    return {
        "po_id": po.po_id,
        "vendor_id": po.vendor_id,
        "status": po.status,
        "approved_amount": float(po.approved_amount),
        "tax_amount": float(po.tax_amount),
        "previously_invoiced": float(po.previously_invoiced),
        "previously_approved": float(po.previously_approved),
        "remaining_balance": float(po.remaining_balance),
        "currency": po.currency,
        "description": po.description,
        "line_items": po.line_items,
        "po_date": po.po_date.isoformat() if po.po_date else None,
    }


# ── Procurement Management & PO PDF Upload ────────────────────────────────────

@router.post("/procurement/po/upload-pdf")
async def upload_procurement_po_pdf(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a Purchase Order PDF form.
    Parses PO details (PO#, vendor, amount, currency, line items)
    and registers them into the procurement database.
    """
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Please upload a valid PDF file.")

    content = await file.read()
    if len(content) < 100:
        raise HTTPException(400, "The PDF file is empty or corrupted.")

    try:
        parsed = parse_po_pdf(content)
    except Exception as e:
        logger.exception("Failed to parse PO PDF: %s", e)
        raise HTTPException(500, f"Failed to extract procurement data from PDF: {e}")

    # Find or create vendor
    vendor_name = parsed["vendor_name"]
    vendor_gstin = parsed.get("vendor_gstin")

    vendor = None
    if vendor_gstin:
        vendor = await db.scalar(select(Vendor).where(Vendor.gstin == vendor_gstin))
    if not vendor and vendor_name:
        vendor = await db.scalar(select(Vendor).where(Vendor.name.ilike(vendor_name.strip())))

    if not vendor:
        # Create new vendor from PO data
        import uuid
        slug = re.sub(r"[^A-Za-z0-9]", "", vendor_name)[:10].upper()
        new_vendor_id = f"VEND-{slug or uuid.uuid4().hex[:6].upper()}"
        vendor = Vendor(
            vendor_id=new_vendor_id,
            name=vendor_name,
            gstin=vendor_gstin,
            aliases=[],
            approval_status="APPROVED",
            registration_status="ACTIVE",
            payment_terms="Net 30",
        )
        db.add(vendor)
        await db.flush()

    # Create or update Purchase Order
    po_id = parsed["po_id"]
    existing_po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == po_id))

    from dateutil import parser as dp
    po_dt = None
    if parsed.get("po_date"):
        try:
            po_dt = dp.parse(parsed["po_date"])
        except Exception:
            pass

    if existing_po:
        existing_po.approved_amount = parsed["approved_amount"]
        existing_po.remaining_balance = parsed["approved_amount"]
        existing_po.currency = parsed["currency"]
        existing_po.line_items = parsed["line_items"]
        existing_po.description = parsed["description"]
        if po_dt:
            existing_po.po_date = po_dt
        po_record = existing_po
    else:
        po_record = PurchaseOrder(
            po_id=po_id,
            vendor_id=vendor.vendor_id,
            status="OPEN",
            approved_amount=parsed["approved_amount"],
            currency=parsed["currency"],
            remaining_balance=parsed["approved_amount"],
            line_items=parsed["line_items"],
            description=parsed["description"],
            po_date=po_dt or datetime.utcnow(),
        )
        db.add(po_record)

    await db.commit()

    return {
        "message": f"Procurement data successfully registered for PO {po_id}",
        "po": {
            "po_id": po_record.po_id,
            "vendor_id": vendor.vendor_id,
            "vendor_name": vendor.name,
            "vendor_gstin": vendor.gstin,
            "approved_amount": float(po_record.approved_amount),
            "remaining_balance": float(po_record.remaining_balance),
            "currency": po_record.currency,
            "status": po_record.status,
            "line_items_count": len(po_record.line_items or []),
            "line_items": po_record.line_items,
        },
    }


@router.post("/procurement/purchase-orders")
async def create_purchase_order(
    req: POCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Create or update a Purchase Order directly."""
    # Ensure vendor exists
    vendor = await db.scalar(select(Vendor).where(Vendor.vendor_id == req.vendor_id))
    if not vendor:
        raise HTTPException(400, f"Vendor with ID '{req.vendor_id}' does not exist.")

    from dateutil import parser as dp
    po_dt = None
    if req.po_date:
        try:
            po_dt = dp.parse(req.po_date)
        except Exception:
            pass

    exp_dt = None
    if req.expiry_date:
        try:
            exp_dt = dp.parse(req.expiry_date)
        except Exception:
            pass

    existing = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == req.po_id))
    if existing:
        existing.vendor_id = req.vendor_id
        existing.approved_amount = req.approved_amount
        existing.remaining_balance = req.approved_amount
        existing.currency = req.currency
        existing.status = req.status
        existing.description = req.description
        existing.line_items = req.line_items
        if po_dt:
            existing.po_date = po_dt
        if exp_dt:
            existing.expiry_date = exp_dt
    else:
        new_po = PurchaseOrder(
            po_id=req.po_id,
            vendor_id=req.vendor_id,
            approved_amount=req.approved_amount,
            remaining_balance=req.approved_amount,
            currency=req.currency,
            status=req.status,
            description=req.description,
            line_items=req.line_items,
            po_date=po_dt or datetime.utcnow(),
            expiry_date=exp_dt,
        )
        db.add(new_po)

    await db.commit()
    return {"message": f"PO {req.po_id} saved successfully.", "po_id": req.po_id}


@router.delete("/procurement/purchase-orders/{po_id}")
async def delete_purchase_order(
    po_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Delete a purchase order."""
    po = await db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_id == po_id))
    if not po:
        raise HTTPException(404, f"PO {po_id} not found.")

    await db.delete(po)
    await db.commit()
    return {"message": f"Purchase order {po_id} deleted successfully."}


@router.post("/procurement/vendors")
async def create_vendor(
    req: VendorCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Create or update a Vendor."""
    existing = await db.scalar(select(Vendor).where(Vendor.vendor_id == req.vendor_id))
    if existing:
        existing.name = req.name
        existing.gstin = req.gstin
        existing.aliases = req.aliases
        existing.payment_terms = req.payment_terms
        existing.approval_status = req.approval_status
        existing.registration_status = req.registration_status
        existing.contact_email = req.contact_email
        existing.contact_phone = req.contact_phone
        existing.address = req.address
    else:
        new_v = Vendor(
            vendor_id=req.vendor_id,
            name=req.name,
            gstin=req.gstin,
            aliases=req.aliases,
            payment_terms=req.payment_terms,
            approval_status=req.approval_status,
            registration_status=req.registration_status,
            contact_email=req.contact_email,
            contact_phone=req.contact_phone,
            address=req.address,
        )
        db.add(new_v)

    await db.commit()
    return {"message": f"Vendor {req.vendor_id} saved successfully.", "vendor_id": req.vendor_id}


@router.delete("/procurement/vendors/{vendor_id}")
async def delete_vendor(
    vendor_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Delete a vendor (if no POs or invoices depend on it)."""
    vendor = await db.scalar(select(Vendor).where(Vendor.vendor_id == vendor_id))
    if not vendor:
        raise HTTPException(404, f"Vendor {vendor_id} not found.")

    pos_count = await db.scalar(
        select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.vendor_id == vendor_id)
    )
    if pos_count and pos_count > 0:
        raise HTTPException(400, f"Cannot delete vendor with {pos_count} existing purchase order(s).")

    await db.delete(vendor)
    await db.commit()
    return {"message": f"Vendor {vendor_id} deleted successfully."}

