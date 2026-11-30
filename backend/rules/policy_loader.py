"""
Business policy loader.
All configurable rules live in rules/policy.yaml.
Services import get_policy() — never hardcode thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml


@dataclass
class AmountTolerance:
    percentage: float = 3.0
    absolute_max: float = 500.0


@dataclass
class DuplicatePolicy:
    exact_hash_match: Literal["reject", "review"] = "reject"
    business_level_match: Literal["reject", "review"] = "reject"
    potential_date_window_days: int = 7
    potential_amount_tolerance_pct: float = 5.0
    potential_action: Literal["reject", "review"] = "review"


@dataclass
class InvoiceDatePolicy:
    max_days_in_past: int = 90
    max_days_in_future: int = 7


@dataclass
class VendorPolicy:
    gstin_required: bool = False
    unapproved_vendor_action: Literal["reject", "review"] = "review"
    blocked_vendor_action: Literal["reject", "review"] = "reject"
    unregistered_vendor_action: Literal["reject", "review"] = "review"


@dataclass
class PoMatchingPolicy:
    require_po_reference: bool = False
    min_confidence_score: float = 0.75
    multi_match_action: Literal["reject", "review"] = "review"


@dataclass
class ExtractionPolicy:
    confidence_threshold: float = 0.70
    low_confidence_action: Literal["reject", "review"] = "review"
    critical_fields: list[str] = field(
        default_factory=lambda: ["invoice_number", "total_amount", "vendor_name"]
    )


@dataclass
class FilePolicy:
    max_size_mb: int = 25
    allowed_types: list[str] = field(default_factory=lambda: ["application/pdf"])


@dataclass
class Policy:
    version: str = "1.0.0"
    effective_date: str = "2026-01-01"
    amount_tolerance: AmountTolerance = field(default_factory=AmountTolerance)
    duplicate: DuplicatePolicy = field(default_factory=DuplicatePolicy)
    invoice_date: InvoiceDatePolicy = field(default_factory=InvoiceDatePolicy)
    vendor: VendorPolicy = field(default_factory=VendorPolicy)
    po_matching: PoMatchingPolicy = field(default_factory=PoMatchingPolicy)
    extraction: ExtractionPolicy = field(default_factory=ExtractionPolicy)
    file: FilePolicy = field(default_factory=FilePolicy)
    supported_currencies: list[str] = field(
        default_factory=lambda: ["INR", "USD", "EUR", "GBP"]
    )


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache
def get_policy() -> Policy:
    from backend.config import get_settings
    settings = get_settings()
    raw = _load_yaml(settings.policy_file)
    if not raw:
        return Policy()

    p = Policy()
    p.version = raw.get("version", p.version)
    p.effective_date = raw.get("effective_date", p.effective_date)
    p.supported_currencies = raw.get("supported_currencies", p.supported_currencies)

    if at := raw.get("amount_tolerance"):
        p.amount_tolerance = AmountTolerance(
            percentage=at.get("percentage", 3.0),
            absolute_max=at.get("absolute_max_inr", 500.0),
        )
    if dd := raw.get("duplicate_detection"):
        pot = dd.get("potential_duplicate", {})
        p.duplicate = DuplicatePolicy(
            exact_hash_match=dd.get("exact_hash_match", "reject"),
            business_level_match=dd.get("business_level_match", "reject"),
            potential_date_window_days=pot.get("date_window_days", 7),
            potential_amount_tolerance_pct=pot.get("amount_tolerance_pct", 5.0),
            potential_action=pot.get("action", "review"),
        )
    if idp := raw.get("invoice_date_policy"):
        p.invoice_date = InvoiceDatePolicy(
            max_days_in_past=idp.get("max_days_in_past", 90),
            max_days_in_future=idp.get("max_days_in_future", 7),
        )
    if vp := raw.get("vendor_policy"):
        p.vendor = VendorPolicy(
            gstin_required=vp.get("gstin_required", False),
            unapproved_vendor_action=vp.get("unapproved_vendor", "review"),
            blocked_vendor_action=vp.get("blocked_vendor", "reject"),
            unregistered_vendor_action=vp.get("unregistered_vendor", "review"),
        )
    if pm := raw.get("po_matching"):
        p.po_matching = PoMatchingPolicy(
            require_po_reference=pm.get("require_po_reference", False),
            min_confidence_score=pm.get("min_confidence_score", 0.75),
            multi_match_action=pm.get("multi_match_action", "review"),
        )
    if ex := raw.get("extraction"):
        p.extraction = ExtractionPolicy(
            confidence_threshold=ex.get("confidence_threshold", 0.70),
            low_confidence_action=ex.get("low_confidence_action", "review"),
            critical_fields=ex.get("critical_fields", ["invoice_number", "total_amount", "vendor_name"]),
        )
    if fl := raw.get("file_limits"):
        p.file = FilePolicy(
            max_size_mb=fl.get("max_size_mb", 25),
            allowed_types=fl.get("allowed_types", ["application/pdf"]),
        )
    return p
