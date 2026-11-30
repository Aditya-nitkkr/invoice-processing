"""
Sample data seeding — vendors, POs, and test scenarios.
Only seeds if the DB is empty to avoid duplicate data on restart.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from backend.models.vendor import Vendor, PurchaseOrder

logger = logging.getLogger(__name__)


async def seed_sample_data(db: AsyncSession) -> None:
    """Seed vendors and purchase orders if the database is empty."""
    count = await db.scalar(select(func.count()).select_from(Vendor))
    if count and count > 0:
        logger.info("Database already seeded (%d vendors). Skipping.", count)
        return

    logger.info("Seeding sample data...")

    # ── VENDORS ──────────────────────────────────────────────────────────────
    vendors = [
        Vendor(
            vendor_id="V001",
            name="Acme Supplies Pvt Ltd",
            aliases=["Acme Supplies", "ACME", "Acme Supply Company"],
            gstin="29AAAAA1234A1Z5",
            approval_status="APPROVED",
            registration_status="ACTIVE",
            payment_terms="Net 30",
            contact_email="billing@acmesupplies.com",
            address="12, Industrial Area, Bangalore - 560001",
        ),
        Vendor(
            vendor_id="V002",
            name="TechParts India Ltd",
            aliases=["TechParts", "Tech Parts India"],
            gstin="27BBBBB5678B2Z6",
            approval_status="APPROVED",
            registration_status="ACTIVE",
            payment_terms="Net 45",
            contact_email="accounts@techparts.in",
            address="45, Tech Park, Pune - 411001",
        ),
        Vendor(
            vendor_id="V003",
            name="Global Office Solutions",
            aliases=["GOS", "Global Office", "Global Solutions"],
            gstin="07CCCCC9012C3Z7",
            approval_status="APPROVED",
            registration_status="ACTIVE",
            payment_terms="Net 30",
            contact_email="finance@globaloffice.com",
            address="8, Connaught Place, New Delhi - 110001",
        ),
        Vendor(
            vendor_id="V004",
            name="Sunrise Electronics",
            aliases=["Sunrise Elec", "SE Electronics"],
            gstin=None,
            approval_status="UNAPPROVED",
            registration_status="PENDING",
            payment_terms="Net 60",
            contact_email="info@sunriseelec.com",
            address="22, Electronics Hub, Chennai - 600001",
        ),
        Vendor(
            vendor_id="V005",
            name="Shadow Vendors Co",
            aliases=["Shadow Co"],
            gstin=None,
            approval_status="BLOCKED",
            registration_status="INACTIVE",
            payment_terms=None,
            contact_email=None,
            address=None,
        ),
        Vendor(
            vendor_id="V006",
            name="QuickPrint Services",
            aliases=["Quick Print", "QuickPrint"],
            gstin="33DDDDD3456D4Z8",
            approval_status="APPROVED",
            registration_status="ACTIVE",
            payment_terms="Net 15",
            contact_email="billing@quickprint.in",
            address="5, Print House, Mumbai - 400001",
        ),
    ]

    for v in vendors:
        db.add(v)
    await db.flush()

    # ── PURCHASE ORDERS ──────────────────────────────────────────────────────
    now = datetime.utcnow()
    pos = [
        # Clean PO with full balance
        PurchaseOrder(
            po_id="PO-2026-001",
            vendor_id="V001",
            status="OPEN",
            approved_amount=150000.00,
            currency="INR",
            remaining_balance=150000.00,
            tax_amount=27000.00,
            tax_rate=18.0,
            description="Office furniture and equipment Q1 2026",
            line_items=[
                {"description": "Executive Desk", "quantity": 10, "unit_price": 8000.0, "unit": "pcs"},
                {"description": "Office Chair", "quantity": 20, "unit_price": 3500.0, "unit": "pcs"},
            ],
            po_date=now - timedelta(days=30),
            expiry_date=now + timedelta(days=180),
        ),
        # Partially invoiced PO
        PurchaseOrder(
            po_id="PO-2026-002",
            vendor_id="V002",
            status="PARTIALLY_INVOICED",
            approved_amount=500000.00,
            currency="INR",
            remaining_balance=325000.00,
            previously_invoiced=175000.00,
            previously_approved=175000.00,
            tax_amount=45000.00,
            tax_rate=18.0,
            description="Server hardware and networking equipment",
            line_items=[
                {"description": "Network Switch 24-port", "quantity": 5, "unit_price": 25000.0, "unit": "pcs"},
                {"description": "Rack Server 2U", "quantity": 3, "unit_price": 110000.0, "unit": "pcs"},
            ],
            po_date=now - timedelta(days=60),
            expiry_date=now + timedelta(days=120),
        ),
        # Small PO for stationery
        PurchaseOrder(
            po_id="PO-2026-003",
            vendor_id="V003",
            status="OPEN",
            approved_amount=25000.00,
            currency="INR",
            remaining_balance=25000.00,
            tax_amount=4500.00,
            tax_rate=18.0,
            description="Office stationery and supplies Q1 2026",
            line_items=[
                {"description": "A4 Paper (500 sheets)", "quantity": 50, "unit_price": 300.0, "unit": "reams"},
                {"description": "Ballpoint Pens (box)", "quantity": 20, "unit_price": 150.0, "unit": "boxes"},
            ],
            po_date=now - timedelta(days=10),
            expiry_date=now + timedelta(days=90),
        ),
        # USD PO
        PurchaseOrder(
            po_id="PO-2026-004",
            vendor_id="V002",
            status="OPEN",
            approved_amount=10000.00,
            currency="USD",
            remaining_balance=10000.00,
            tax_amount=0.00,
            description="Software licenses (annual)",
            line_items=[
                {"description": "Enterprise CRM License", "quantity": 50, "unit_price": 200.0, "unit": "seats"},
            ],
            po_date=now - timedelta(days=5),
            expiry_date=now + timedelta(days=365),
        ),
        # Nearly depleted PO
        PurchaseOrder(
            po_id="PO-2026-005",
            vendor_id="V006",
            status="PARTIALLY_INVOICED",
            approved_amount=10000.00,
            currency="INR",
            remaining_balance=1200.00,
            previously_invoiced=8800.00,
            previously_approved=8800.00,
            tax_amount=1800.00,
            tax_rate=18.0,
            description="Monthly printing services",
            line_items=[
                {"description": "A4 Colour Print", "quantity": 1000, "unit_price": 10.0, "unit": "pages"},
            ],
            po_date=now - timedelta(days=90),
            expiry_date=now + timedelta(days=30),
        ),
    ]

    for po in pos:
        db.add(po)

    await db.commit()
    logger.info("Sample data seeded: %d vendors, %d POs", len(vendors), len(pos))
