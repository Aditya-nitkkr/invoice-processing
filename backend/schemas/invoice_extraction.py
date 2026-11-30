"""
Pydantic schemas for LLM-extracted invoice data.
These are the ONLY schemas the LLM is allowed to populate.
Validation and business decisions happen in separate services.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator


class ExtractedField(BaseModel):
    """Wraps every extracted value with provenance metadata."""
    value: Any = None
    page_number: int | None = None
    source_text: str | None = None
    bbox: list[float] | None = None  # [x0, y0, x1, y1] on page
    extraction_method: str = "llm"
    confidence: float | None = Field(None, ge=0.0, le=1.0)


class TaxDetail(BaseModel):
    tax_type: str | None = None       # e.g. "CGST", "SGST", "IGST", "VAT"
    tax_rate: float | None = None     # e.g. 18.0 (percent)
    tax_amount: float | None = None
    tax_inclusive: bool = False       # True if already included in line prices


class Charge(BaseModel):
    description: str | None = None
    amount: float | None = None


class LineItem(BaseModel):
    description: str | None = None
    hsn_sac: str | None = None        # HSN/SAC code for Indian invoices
    quantity: float | None = None
    unit: str | None = None           # e.g. "pcs", "kg", "hr"
    unit_price: float | None = None
    discount: float | None = None     # absolute discount amount
    discount_pct: float | None = None # discount as percentage
    line_total: float | None = None   # quantity * unit_price - discount
    tax_details: list[TaxDetail] = Field(default_factory=list)


class InvoiceExtraction(BaseModel):
    """
    Structured output schema for LLM invoice extraction.
    Every field uses ExtractedField to preserve source provenance.
    Missing values MUST be represented as null, never invented.
    """
    invoice_number: ExtractedField = Field(default_factory=ExtractedField)
    invoice_date: ExtractedField = Field(default_factory=ExtractedField)
    due_date: ExtractedField = Field(default_factory=ExtractedField)
    vendor_name: ExtractedField = Field(default_factory=ExtractedField)
    vendor_gstin: ExtractedField = Field(default_factory=ExtractedField)
    vendor_address: ExtractedField = Field(default_factory=ExtractedField)
    bill_to_name: ExtractedField = Field(default_factory=ExtractedField)
    bill_to_gstin: ExtractedField = Field(default_factory=ExtractedField)
    po_number: ExtractedField = Field(default_factory=ExtractedField)
    currency: ExtractedField = Field(default_factory=ExtractedField)

    line_items: list[LineItem] = Field(default_factory=list)

    subtotal: ExtractedField = Field(default_factory=ExtractedField)
    tax_details: list[TaxDetail] = Field(default_factory=list)
    additional_charges: list[Charge] = Field(default_factory=list)
    discount_total: ExtractedField = Field(default_factory=ExtractedField)
    total_amount: ExtractedField = Field(default_factory=ExtractedField)

    # Tax interpretation flag — extracted by LLM from invoice context
    tax_inclusive: bool | None = None  # True = tax embedded in line prices

    # LLM self-reported warnings about uncertain extractions
    extraction_warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def set_default_currency(self) -> "InvoiceExtraction":
        if self.currency.value is None:
            # Leave as null — do NOT default to INR
            pass
        return self
