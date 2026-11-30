"""Unit tests for local invoice extractor (regex-based primary path)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from document_processor.extraction.local_llm_extractor import (
    _extract_json_object,
    _to_float,
    regex_extract_invoice,
    extract_invoice_with_llm,
)


def test_extract_json_object_strips_fences_and_preamble():
    raw = 'Here is the JSON:\n```json\n{"invoice_number": "INV-1"}\n```\nDone.'
    assert _extract_json_object(raw) == '{"invoice_number": "INV-1"}'


def test_extract_json_object_bare():
    raw = '{"invoice_number": "INV-2", "total": 100}'
    assert _extract_json_object(raw) == raw


def test_to_float_handles_comma_separated():
    assert _to_float("1,23,456.78") == 123456.78


def test_to_float_handles_none():
    assert _to_float(None) is None


def test_to_float_handles_bool():
    assert _to_float(True) is None


def test_regex_extract_basic_invoice():
    text = """
Acme Supplies Pvt Ltd
12, Industrial Area, Bangalore - 560001
GSTIN: 29AAAAA1234A1Z5

Invoice Number: INV-2026-0001
Invoice Date: 15 Nov 2026
Purchase Order: PO-2026-001
Currency: INR

Bill To: TechCorp India Ltd
GSTIN: 27FFFFF1111F1Z1

Item: Executive Desk | Qty: 5 | Unit Price: 8000 | Line Total: 40000
Item: Office Chair | Qty: 10 | Unit Price: 3500 | Line Total: 35000

Subtotal: INR 75,000
CGST (9%): INR 6,750
SGST (9%): INR 6,750
Grand Total: INR 88,500
"""
    page_details = [{"page": 1, "text": text}]
    result = regex_extract_invoice(text, page_details)

    assert result.invoice_number.value == "INV-2026-0001"
    assert result.vendor_name.value is not None
    assert "Acme" in result.vendor_name.value
    assert result.po_number.value is not None
    assert "PO-2026-001" in result.po_number.value
    assert result.currency.value == "INR"
    assert result.total_amount.value == 88500.0
    assert result.subtotal.value == 75000.0
    # Tax details
    assert len(result.tax_details) >= 1


def test_regex_extract_gstin():
    text = "GSTIN: 29AAAAA1234A1Z5 | Invoice No: INV-001 | Total: INR 10,000"
    page_details = [{"page": 1, "text": text}]
    result = regex_extract_invoice(text, page_details)
    assert result.vendor_gstin.value == "29AAAAA1234A1Z5"


def test_regex_extract_currency_symbol():
    text = "Invoice Total: ₹ 50,000"
    page_details = [{"page": 1, "text": text}]
    result = regex_extract_invoice(text, page_details)
    assert result.currency.value == "INR"


def test_regex_extract_missing_fields_gives_warnings():
    text = "Some random text with no invoice fields at all."
    page_details = [{"page": 1, "text": text}]
    result = regex_extract_invoice(text, page_details)
    assert result.invoice_number.value is None
    assert len(result.extraction_warnings) > 0


@pytest.mark.asyncio
async def test_extract_invoice_with_llm_uses_regex():
    """extract_invoice_with_llm should use the regex path and not call LLM by default."""
    text = "Invoice Number: INV-TEST-001\nVendor: Test Co\nGrand Total: INR 5000\nINR currency"
    page_details = [{"page": 1, "text": text}]

    # Ensure USE_LLM_FALLBACK is not set
    import os
    os.environ.pop("USE_LLM_FALLBACK", None)

    result = await extract_invoice_with_llm(text, page_details, "MACHINE_READABLE")
    assert result.invoice_number.value == "INV-TEST-001"
    assert result.total_amount.value == 5000.0
    assert result.currency.value == "INR"


@pytest.mark.asyncio
async def test_extract_invoice_with_llm_fallback_on_llm_crash():
    """If LLM fallback is enabled but crashes, regex result should still be returned."""
    text = "Invoice Number: INV-CRASH-001\nGrand Total: INR 999\nCurrency: INR"
    page_details = [{"page": 1, "text": text}]

    import os
    os.environ["USE_LLM_FALLBACK"] = "1"
    try:
        with patch(
            "document_processor.extraction.local_llm_extractor._llm_extract",
            side_effect=RuntimeError("LLM crashed"),
        ):
            result = await extract_invoice_with_llm(text, page_details, "MACHINE_READABLE")
        # Should fall back to regex result
        assert result.invoice_number.value == "INV-CRASH-001"
        assert result.total_amount.value == 999.0
    finally:
        os.environ.pop("USE_LLM_FALLBACK", None)
