"""
Vendor verification service.
Matches extracted vendor info against the company vendor registry.
Never creates vendors automatically — only flags and suggests.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from backend.models.invoice import InvoiceRecord
from backend.models.vendor import Vendor
from backend.models.workflow import WorkflowTransition
from backend.schemas.invoice_extraction import InvoiceExtraction
from backend.workflow.states import WorkflowState
from backend.rules.policy_loader import get_policy
from backend.audit.logger import log_event
from backend.utils.text_normalization import normalize_vendor_name, fuzzy_match_score

logger = logging.getLogger(__name__)

EXACT_MATCH = "EXACT_MATCH"
ALIAS_MATCH = "ALIAS_MATCH"
FUZZY_MATCH = "FUZZY_MATCH"
NO_MATCH = "NO_MATCH"


async def verify_vendor(
    db: AsyncSession,
    processing_id: str,
) -> dict:
    """
    Attempt to match the extracted vendor against the vendor registry.

    Matching priority:
    1. GSTIN exact match
    2. Vendor ID match (from PO reference or prior context)
    3. Exact name match
    4. Alias match
    5. Fuzzy name match (normalized Levenshtein)

    Returns a result dict with match_type, matched_vendor, candidates, etc.
    """
    start_time = datetime.utcnow()
    policy = get_policy()

    invoice = await db.scalar(
        select(InvoiceRecord).where(InvoiceRecord.processing_id == processing_id)
    )
    if not invoice or not invoice.extracted_data:
        raise ValueError(f"No extraction data for {processing_id}")

    extraction = InvoiceExtraction.model_validate(invoice.extracted_data)
    extracted_name = extraction.vendor_name.value
    extracted_gstin = extraction.vendor_gstin.value

    matched_vendor: Vendor | None = None
    match_type = NO_MATCH
    match_evidence: list[str] = []
    candidates: list[dict] = []

    # ── 0. Pre-selected vendor by human reviewer ─────────────────────────────
    if invoice.matched_vendor_id:
        v = await db.scalar(
            select(Vendor).where(Vendor.vendor_id == invoice.matched_vendor_id)
        )
        if v:
            matched_vendor = v
            match_type = EXACT_MATCH
            match_evidence.append(f"Human reviewer verified vendor: {v.name} ({v.vendor_id})")

    # ── 1. GSTIN exact match ─────────────────────────────────────────────────
    if not matched_vendor and extracted_gstin:
        gstin_clean = str(extracted_gstin).upper().strip()
        vendor = await db.scalar(
            select(Vendor).where(Vendor.gstin == gstin_clean)
        )
        if vendor:
            matched_vendor = vendor
            match_type = EXACT_MATCH
            match_evidence.append(f"GSTIN match: {gstin_clean}")

    # ── 2. Exact name match ──────────────────────────────────────────────────
    if not matched_vendor and extracted_name:
        vendor = await db.scalar(
            select(Vendor).where(
                Vendor.name.ilike(str(extracted_name).strip())
            )
        )
        if vendor:
            matched_vendor = vendor
            match_type = EXACT_MATCH
            match_evidence.append(f"Exact name match: {extracted_name}")

    # ── 3. Alias match ───────────────────────────────────────────────────────
    if not matched_vendor and extracted_name:
        all_vendors = (await db.execute(select(Vendor))).scalars().all()
        for v in all_vendors:
            aliases = v.aliases or []
            for alias in aliases:
                if str(alias).lower().strip() == str(extracted_name).lower().strip():
                    matched_vendor = v
                    match_type = ALIAS_MATCH
                    match_evidence.append(f"Alias match: '{alias}' → vendor '{v.name}'")
                    break
            if matched_vendor:
                break

    # ── 4. Fuzzy name match ──────────────────────────────────────────────────
    if not matched_vendor and extracted_name:
        all_vendors = all_vendors if 'all_vendors' in dir() else (await db.execute(select(Vendor))).scalars().all()  # noqa
        fuzzy_hits = []
        for v in all_vendors:
            score = fuzzy_match_score(str(extracted_name), v.name)
            # Also check aliases
            alias_score = max(
                (fuzzy_match_score(str(extracted_name), str(a)) for a in (v.aliases or [])),
                default=0.0,
            )
            best_score = max(score, alias_score)
            if best_score >= 0.75:
                fuzzy_hits.append((best_score, v))

        fuzzy_hits.sort(key=lambda x: x[0], reverse=True)

        if len(fuzzy_hits) == 1:
            score, v = fuzzy_hits[0]
            matched_vendor = v
            match_type = FUZZY_MATCH
            match_evidence.append(
                f"Fuzzy name match: '{extracted_name}' ≈ '{v.name}' (score: {score:.2f})"
            )
        elif len(fuzzy_hits) > 1:
            # Multiple close matches → ambiguous
            candidates = [
                {
                    "vendor_id": v.vendor_id,
                    "name": v.name,
                    "gstin": v.gstin,
                    "approval_status": v.approval_status,
                    "similarity_score": round(score, 3),
                }
                for score, v in fuzzy_hits[:5]
            ]
            match_evidence.append(
                f"Multiple fuzzy vendor matches ({len(fuzzy_hits)} candidates). Human selection required."
            )

    # ── Build result ─────────────────────────────────────────────────────────
    result: dict = {
        "match_type": match_type,
        "matched_vendor_id": matched_vendor.vendor_id if matched_vendor else None,
        "matched_vendor_name": matched_vendor.name if matched_vendor else None,
        "matched_vendor_gstin": matched_vendor.gstin if matched_vendor else None,
        "approval_status": matched_vendor.approval_status if matched_vendor else None,
        "registration_status": matched_vendor.registration_status if matched_vendor else None,
        "payment_terms": matched_vendor.payment_terms if matched_vendor else None,
        "match_evidence": match_evidence,
        "candidates": candidates,
        "extracted_vendor_name": extracted_name,
        "extracted_gstin": extracted_gstin,
        "needs_review": False,
        "review_reason": None,
    }

    # ── Policy checks on matched vendor ──────────────────────────────────────
    if matched_vendor:
        if matched_vendor.approval_status == "BLOCKED":
            result["needs_review"] = True
            result["review_reason"] = f"Vendor '{matched_vendor.name}' is BLOCKED."
        elif matched_vendor.approval_status in ("UNAPPROVED", "PENDING"):
            result["needs_review"] = True
            result["review_reason"] = (
                f"Vendor '{matched_vendor.name}' has status '{matched_vendor.approval_status}'. "
                "Requires authorized approval."
            )
        # Update invoice matched vendor
        invoice.matched_vendor_id = matched_vendor.vendor_id
    else:
        result["needs_review"] = True
        if candidates:
            result["review_reason"] = (
                f"Vendor '{extracted_name}' could not be uniquely identified. "
                f"{len(candidates)} candidates found. Human must select the correct vendor."
            )
        else:
            result["review_reason"] = (
                f"Vendor '{extracted_name}' not found in the registry. "
                "A vendor registration request may need to be created."
            )

    # ── Persist ───────────────────────────────────────────────────────────────
    # Store vendor result in validation_results (create a new dict copy so SQLAlchemy detects mutation)
    from sqlalchemy.orm.attributes import flag_modified
    existing_validation = dict(invoice.validation_results or {})
    existing_validation["vendor_verification"] = result
    invoice.validation_results = existing_validation
    flag_modified(invoice, "validation_results")
    invoice.updated_at = datetime.utcnow()

    end_time = datetime.utcnow()
    db.add(WorkflowTransition(
        processing_id=processing_id,
        from_state=invoice.workflow_state,
        to_state=invoice.workflow_state,  # Vendor check doesn't change state by itself
        stage_name="VENDOR_VERIFICATION",
        status="SUCCESS",
        stage_result=result,
        duration_ms=int((end_time - start_time).total_seconds() * 1000),
        started_at=start_time,
        completed_at=end_time,
    ))

    await log_event(db, event_type="VENDOR_VERIFICATION", processing_id=processing_id,
        event_data=result)
    await db.commit()

    logger.info(
        "Vendor verification: %s → match_type=%s vendor=%s needs_review=%s",
        processing_id, match_type,
        result["matched_vendor_name"],
        result["needs_review"],
    )
    return result
