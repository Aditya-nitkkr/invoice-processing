"""
Hybrid invoice extractor: regex-first for machine-readable PDFs,
with optional HuggingFace GGUF LLM fallback for complex/scanned documents.

For machine-readable PDFs (which PyMuPDF extracts cleanly), fast regex
heuristics give accurate structured output with no model download required.
The LLM path is kept as opt-in fallback — set USE_LLM_FALLBACK=1 env var.

The extractor ONLY extracts data — it never makes business decisions.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime
from decimal import Decimal
from typing import Any

from backend.schemas.invoice_extraction import (
    Charge,
    ExtractedField,
    InvoiceExtraction,
    LineItem,
    TaxDetail,
)
from backend.utils.retry import with_retry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        # Remove currency symbols, commas, whitespace
        cleaned = re.sub(r"[^\d.\-]", "", val.replace(",", ""))
        if not cleaned or cleaned in ("-", "."):
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _build_field(
    raw_val: Any,
    page_details: list[dict],
    numeric: bool = False,
    method: str = "regex",
) -> ExtractedField:
    if isinstance(raw_val, dict) and "value" in raw_val:
        raw_val = raw_val["value"]

    val = _to_float(raw_val) if numeric else raw_val
    if isinstance(val, str) and val.strip().lower() in ("null", "none", "n/a", ""):
        val = None

    # Provenance: find which page contains this value
    page_num, source_line = _find_provenance(val, page_details)
    confidence = (0.92 if source_line else 0.78) if val is not None else None
    return ExtractedField(
        value=val,
        page_number=page_num,
        source_text=source_line,
        extraction_method=method,
        confidence=confidence,
    )


def _find_provenance(value: Any, page_details: list[dict]) -> tuple[int | None, str | None]:
    if value is None:
        return None, None
    needle = str(value).strip()
    if not needle or len(needle) < 2:
        return None, None
    for p in page_details:
        text = p.get("text") or ""
        for line in text.splitlines():
            if needle.lower() in line.lower():
                return p.get("page"), line.strip()[:200]
    return (page_details[0].get("page") if page_details else 1), None


# ---------------------------------------------------------------------------
# Regex-based extractor (primary path — fast, no model download)
# ---------------------------------------------------------------------------

# Common date formats found on invoices
_DATE_PATTERNS = [
    # DD Mon YYYY  or  D Mon YYYY
    r"\b(\d{1,2}[\s/-](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s/-]\d{4})\b",
    # YYYY-MM-DD
    r"\b(\d{4}-\d{2}-\d{2})\b",
    # DD/MM/YYYY or DD-MM-YYYY
    r"\b(\d{1,2}[/\-]\d{1,2}[/\-]\d{4})\b",
    # Month DD, YYYY
    r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},?\s+\d{4})\b",
]

_AMOUNT_PATTERN = r"[\d,]+(?:\.\d{1,2})?"

# Field patterns: (label regex, value capture group)
_INVOICE_NUM_PATTERNS = [
    r"(?:invoice\s*(?:no|number|#|num)[\s:.-]*[:#]\s*)([\w/-]+)",
    r"(?:bill\s*(?:no|number|#)[\s:.-]*[:#]\s*)([\w/-]+)",
    r"(?:tax\s*invoice\s*(?:no|#)?[\s:.-]*[:#]\s*)([\w/-]+)",
    r"\b(INV[-/]\d[\w/-]*)\b",
    r"\b(BILL[-/]\d[\w/-]*)\b",
]

_PO_PATTERNS = [
    r"(?:purchase\s*order\s*(?:no|number|#)?[\s:.-]*[:#]\s*)([\w/-]+)",
    r"(?:p\.?o\.?\s*(?:no|number|#)?[\s:.-]*[:#]\s*)([\w/-]+)",
    r"\b(PO[-/]\d[\w/-]*)\b",
]

_VENDOR_NAME_PATTERNS = [
    # "From:" or "Vendor:" labeled lines
    r"(?:^|\n)[ \t]*(?:from|vendor|supplier|sold\s*by)[\s:.-]*([^\r\n]{3,60})",
    # Specific company name with legal suffix (on a single line)
    r"(?:^|\n)[ \t]*([A-Z][A-Za-z0-9 .,&()'-]+?(?:Pvt\.?\s*Ltd|Ltd\.?|LLC|Inc\.?|Corp\.?|LLP))[^\r\n]*",
]

_GSTIN_PATTERN = re.compile(
    r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1})\b",
    re.IGNORECASE,
)

_CURRENCY_PATTERNS = [
    (r"\bINR\b", "INR"),
    (r"\bUSD\b", "USD"),
    (r"\bEUR\b", "EUR"),
    (r"\bGBP\b", "GBP"),
    (r"\bAED\b", "AED"),
    (r"₹|Rs\.?\s", "INR"),
    (r"\$", "USD"),
    (r"€", "EUR"),
    (r"£", "GBP"),
]

_TAX_PATTERNS = [
    r"\b(?:CGST|cgst)\b[\s@]*\(?([\d.]+)\s*%?\)?[\s:.-]*(?:INR\s*)?([\d,]+(?:\.\d{1,2})?)",
    r"\b(?:SGST|sgst)\b[\s@]*\(?([\d.]+)\s*%?\)?[\s:.-]*(?:INR\s*)?([\d,]+(?:\.\d{1,2})?)",
    r"\b(?:IGST|igst)\b[\s@]*\(?([\d.]+)\s*%?\)?[\s:.-]*(?:INR\s*)?([\d,]+(?:\.\d{1,2})?)",
    r"\b(?:GST|gst)\b[\s@]*\(?([\d.]+)\s*%?\)?[\s:.-]*(?:INR\s*)?([\d,]+(?:\.\d{1,2})?)",
    r"\b(?:VAT|vat)\b[\s@]*\(?([\d.]+)\s*%?\)?[\s:.-]*(?:INR\s*)?([\d,]+(?:\.\d{1,2})?)",
    r"\b(?:Tax|TAX|tax)\b[\s@]*\(?([\d.]+)\s*%?\)?[\s:.-]*(?:INR\s*)?([\d,]+(?:\.\d{1,2})?)",
]

_TAX_NAMES = ["CGST", "SGST", "IGST", "GST", "VAT", "Tax"]


_INVALID_IDENTIFIERS = {
    "field", "blank", "missing", "none", "null", "n/a", "na", "not",
    "date", "no", "number", "left", "intentionally", "true", "false",
}


def _first_match(text: str, patterns: list[str], flags: int = re.IGNORECASE) -> str | None:
    for pat in patterns:
        m = re.search(pat, text, flags)
        if m:
            val = m.group(1).strip().rstrip(".,;:")
            if len(val) >= 2 and val.lower() not in _INVALID_IDENTIFIERS:
                return val
    return None


def _extract_amounts_near_label(text: str, labels: list[str]) -> float | None:
    """Find the first monetary amount that follows one of the given labels."""
    for label in labels:
        pat = rf"(?:{re.escape(label)})[\s:.-]*(?:INR\s*|Rs\.?\s*|₹\s*)?([\d,]+(?:\.\d{{1,2}})?)"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = _to_float(m.group(1))
            if val and val > 0:
                return val
    return None


def _extract_dates(text: str) -> list[str]:
    """Extract all date strings from the text."""
    found = []
    for pat in _DATE_PATTERNS:
        for m in re.finditer(pat, text, re.IGNORECASE):
            found.append(m.group(1))
    return found


def _parse_line_items_regex(text: str) -> list[LineItem]:
    """
    Heuristic line item parsing.
    Looks for rows like: "Description | Qty | Unit Price | Total"
    or "Item: X | Qty: N | Unit Price: M | Line Total: T"
    """
    items: list[LineItem] = []

    # Pattern: "Item: Description | Qty: N | Unit Price: M | Line Total: T"
    item_pat = re.compile(
        r"[Ii]tem[:\s]+(.+?)\s*[\|,]?\s*[Qq]ty[:\s]+([\d.]+)\s*[\|,]?\s*"
        r"[Uu]nit\s*[Pp]rice[:\s]+(?:INR\s*|Rs\.?\s*|₹\s*)?([\d,]+(?:\.\d{1,2})?)"
        r"(?:\s*[\|,]?\s*(?:Line\s*)?[Tt]otal[:\s]+(?:INR\s*|Rs\.?\s*|₹\s*)?([\d,]+(?:\.\d{1,2})?))?",
        re.IGNORECASE,
    )
    for m in item_pat.finditer(text):
        desc = m.group(1).strip().rstrip(".,|")
        qty = _to_float(m.group(2))
        unit_price = _to_float(m.group(3))
        line_total = _to_float(m.group(4)) if m.group(4) else None
        if desc and (qty or unit_price):
            if line_total is None and qty and unit_price:
                line_total = round(qty * unit_price, 2)
            items.append(LineItem(description=desc, quantity=qty, unit_price=unit_price, line_total=line_total))

    if items:
        return items

    # Pattern: tabular — lines where there's a description followed by numbers
    table_pat = re.compile(
        r"^(.{3,40}?)\s{2,}(\d+)\s+([\d,]+(?:\.\d{1,2})?)\s+([\d,]+(?:\.\d{1,2})?)$",
        re.MULTILINE,
    )
    for m in table_pat.finditer(text):
        desc = m.group(1).strip()
        qty = _to_float(m.group(2))
        unit_price = _to_float(m.group(3))
        line_total = _to_float(m.group(4))
        # Sanity check: skip if description looks like a label
        if any(kw in desc.lower() for kw in ("total", "subtotal", "tax", "grand", "amount due", "balance")):
            continue
        if desc and qty and unit_price:
            items.append(LineItem(description=desc, quantity=qty, unit_price=unit_price, line_total=line_total))

    return items


def _extract_vendor_name(text: str) -> str | None:
    """Extract vendor name: try known patterns, then first company-like heading."""
    for pat in _VENDOR_NAME_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
        if m:
            name = m.group(1).strip().rstrip(".,|:")
            # Filter out "Bill To", "Invoice To" etc.
            if not any(kw in name.lower() for kw in ("bill to", "invoice to", "ship to", "buyer")):
                return name
    # Fallback: first line of text that looks like a company name
    for line in text.splitlines():
        line = line.strip()
        if 5 <= len(line) <= 80 and re.search(r"[A-Z][a-z]", line):
            if not any(kw in line.lower() for kw in ("invoice", "tax", "bill", "date", "gstin", "pan")):
                return line
    return None


def regex_extract_invoice(text: str, page_details: list[dict]) -> InvoiceExtraction:
    """
    Extract invoice fields using regex heuristics.
    Fast, offline, no model download required.
    Works well for machine-readable PDFs generated by accounting software.
    """
    method = "regex"

    # --- Invoice Number ---
    invoice_num = _first_match(text, _INVOICE_NUM_PATTERNS)

    # --- Dates ---
    all_dates = _extract_dates(text)
    invoice_date_val: str | None = None
    due_date_val: str | None = None

    # Try to match labeled dates first
    inv_date_m = re.search(
        r"(?:invoice\s*date|bill\s*date|date\s*of\s*invoice)[\s:.-]*"
        r"(\d{1,2}[\s/-](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s/-]\d{4}"
        r"|\d{4}-\d{2}-\d{2}|\d{1,2}[/\-]\d{1,2}[/\-]\d{4})",
        text, re.IGNORECASE,
    )
    if inv_date_m:
        invoice_date_val = inv_date_m.group(1)
    elif all_dates:
        invoice_date_val = all_dates[0]

    due_date_m = re.search(
        r"(?:due\s*date|payment\s*due|pay\s*by|due\s*by)[\s:.-]*"
        r"(\d{1,2}[\s/-](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s/-]\d{4}"
        r"|\d{4}-\d{2}-\d{2}|\d{1,2}[/\-]\d{1,2}[/\-]\d{4})",
        text, re.IGNORECASE,
    )
    if due_date_m:
        due_date_val = due_date_m.group(1)
    elif len(all_dates) >= 2:
        due_date_val = all_dates[1]

    # --- Vendor Name ---
    vendor_name = _extract_vendor_name(text)

    # --- GSTIN ---
    gstins = _GSTIN_PATTERN.findall(text)
    vendor_gstin = gstins[0].upper() if gstins else None
    bill_to_gstin = gstins[1].upper() if len(gstins) >= 2 else None

    # --- PO Number ---
    po_number = _first_match(text, _PO_PATTERNS)

    # --- Currency ---
    currency = None
    for pat, code in _CURRENCY_PATTERNS:
        if re.search(pat, text):
            currency = code
            break

    # --- Amounts ---
    subtotal = _extract_amounts_near_label(
        text, ["Subtotal", "Sub total", "Sub-total", "Net Amount", "Net Total", "Basic Amount"]
    )
    total_amount = _extract_amounts_near_label(
        text, ["Grand Total", "Total Amount", "Invoice Total", "Amount Due", "Total Due",
               "Total Payable", "Net Payable", "TOTAL", "Total"]
    )

    # --- Tax Details ---
    # Parse individual taxes first: CGST, SGST, IGST, VAT, GST
    tax_details: list[TaxDetail] = []
    has_specific_taxes = False

    for i, pat in enumerate(_TAX_PATTERNS[:4]):  # CGST, SGST, IGST, GST
        for m in re.finditer(pat, text, re.IGNORECASE):
            rate = _to_float(m.group(1))
            amount = _to_float(m.group(2))
            if amount and amount > 0:
                name = _TAX_NAMES[i]
                tax_details.append(TaxDetail(tax_type=name, tax_rate=rate, tax_amount=amount))
                has_specific_taxes = True

    # If no specific taxes found, try generic Tax / VAT
    if not has_specific_taxes:
        for i in range(4, len(_TAX_PATTERNS)):
            pat = _TAX_PATTERNS[i]
            for m in re.finditer(pat, text, re.IGNORECASE):
                # Avoid capturing "Total Tax" if it's an aggregate
                matched_line = m.group(0).lower()
                if "total tax" in matched_line:
                    continue
                rate = _to_float(m.group(1))
                amount = _to_float(m.group(2))
                if amount and amount > 0:
                    name = _TAX_NAMES[i]
                    tax_details.append(TaxDetail(tax_type=name, tax_rate=rate, tax_amount=amount))

    # Also check if there's a simple "Total Tax: INR X" or "Tax: INR X" with no percentage
    if not tax_details:
        total_tax_m = re.search(
            r"(?:Total\s*Tax|Tax\s*Amount|VAT\s*Amount|GST\s*Amount)[\s:.-]*(?:INR\s*|Rs\.?\s*|₹\s*)?([\d,]+(?:\.\d{1,2})?)",
            text, re.IGNORECASE
        )
        if total_tax_m:
            amt = _to_float(total_tax_m.group(1))
            if amt and amt > 0:
                tax_details.append(TaxDetail(tax_type="Tax", tax_rate=None, tax_amount=amt))

    # Remove duplicate tax entries (same type+rate)
    seen_tax = set()
    unique_taxes: list[TaxDetail] = []
    for t in tax_details:
        key = (t.tax_type, t.tax_rate, t.tax_amount)
        if key not in seen_tax:
            seen_tax.add(key)
            unique_taxes.append(t)
    tax_details = unique_taxes

    # --- Line Items ---
    line_items = _parse_line_items_regex(text)

    # --- Additional Charges ---
    additional_charges: list[Charge] = []
    for label in ["Shipping", "Freight", "Handling", "Delivery Charge", "Service Charge"]:
        amt = _extract_amounts_near_label(text, [label])
        if amt and amt > 0:
            additional_charges.append(Charge(description=label, amount=amt))

    # --- Discount ---
    discount_total = _extract_amounts_near_label(text, ["Discount", "Total Discount"])

    # --- Tax inclusive guess ---
    tax_inclusive: bool | None = None
    if re.search(r"tax\s*inclusive|incl\.\s*tax|including\s*tax", text, re.IGNORECASE):
        tax_inclusive = True
    elif re.search(r"tax\s*exclusive|excl\.\s*tax|excluding\s*tax|tax\s*added", text, re.IGNORECASE):
        tax_inclusive = False

    # --- Bill To ---
    bill_to_m = re.search(
        r"(?:bill\s*to|sold\s*to|invoice\s*to|customer)[\s:.-]*\n?\s*([^\n]{3,80})",
        text, re.IGNORECASE,
    )
    bill_to_name = bill_to_m.group(1).strip().rstrip(".,|") if bill_to_m else None

    # --- Vendor Address ---
    addr_m = re.search(
        r"(?:address|from)[\s:.-]*\n?\s*([^\n]{5,100})",
        text, re.IGNORECASE,
    )
    vendor_address = addr_m.group(1).strip() if addr_m else None

    warnings = []
    if not invoice_num:
        warnings.append("Invoice number not found — may require manual entry")
    if not total_amount:
        warnings.append("Total amount not found — may require manual entry")
    if not vendor_name:
        warnings.append("Vendor name not found — may require manual entry")

    return InvoiceExtraction(
        invoice_number=_build_field(invoice_num, page_details, method=method),
        invoice_date=_build_field(invoice_date_val, page_details, method=method),
        due_date=_build_field(due_date_val, page_details, method=method),
        vendor_name=_build_field(vendor_name, page_details, method=method),
        vendor_gstin=_build_field(vendor_gstin, page_details, method=method),
        vendor_address=_build_field(vendor_address, page_details, method=method),
        bill_to_name=_build_field(bill_to_name, page_details, method=method),
        bill_to_gstin=_build_field(bill_to_gstin, page_details, method=method),
        po_number=_build_field(po_number, page_details, method=method),
        currency=_build_field(currency, page_details, method=method),
        line_items=line_items,
        subtotal=_build_field(subtotal, page_details, numeric=True, method=method),
        tax_details=tax_details,
        additional_charges=additional_charges,
        discount_total=_build_field(discount_total, page_details, numeric=True, method=method),
        total_amount=_build_field(total_amount, page_details, numeric=True, method=method),
        tax_inclusive=tax_inclusive,
        extraction_warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Optional GGUF LLM path (kept for reference, opt-in via env var)
# ---------------------------------------------------------------------------

EXTRACTION_SYSTEM_PROMPT = """You are an invoice data extractor. Extract ONLY facts visible in the invoice text.
Rules:
1. Never invent missing fields — use null if not present.
2. Copy numbers as plain floats/ints without currency symbols or commas.
3. Set tax_inclusive to true only if line prices already include tax, false if tax is added separately, or null if unclear.
4. Output ONLY valid JSON matching the requested structure."""

COMPACT_JSON_TEMPLATE = """{
  "invoice_number": "string or null",
  "invoice_date": "string or null",
  "due_date": "string or null",
  "vendor_name": "string or null",
  "vendor_gstin": "string or null",
  "po_number": "string or null",
  "currency": "3-letter code like INR, USD or null",
  "line_items": [{"description": "string", "quantity": 0, "unit_price": 0, "discount": null, "line_total": 0}],
  "subtotal": 0,
  "tax_details": [{"tax_type": "CGST/SGST/IGST/GST", "tax_rate": 0, "tax_amount": 0}],
  "additional_charges": [{"description": "string", "amount": 0}],
  "discount_total": null,
  "total_amount": 0,
  "tax_inclusive": false,
  "extraction_warnings": []
}"""

_model_lock = asyncio.Lock()
_cached_llm: Any = None
_cached_key: tuple[str, str] | None = None


def _extract_json_object(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _compact_to_invoice_extraction(data: dict, page_details: list[dict]) -> InvoiceExtraction:
    line_items = []
    for item in data.get("line_items") or []:
        if not isinstance(item, dict):
            continue
        line_items.append(
            LineItem(
                description=item.get("description"),
                hsn_sac=item.get("hsn_sac"),
                quantity=_to_float(item.get("quantity")),
                unit=item.get("unit"),
                unit_price=_to_float(item.get("unit_price")),
                discount=_to_float(item.get("discount")),
                discount_pct=_to_float(item.get("discount_pct")),
                line_total=_to_float(item.get("line_total")),
            )
        )
    tax_details = []
    for t in data.get("tax_details") or []:
        if not isinstance(t, dict):
            continue
        tax_details.append(
            TaxDetail(
                tax_type=t.get("tax_type"),
                tax_rate=_to_float(t.get("tax_rate")),
                tax_amount=_to_float(t.get("tax_amount")),
                tax_inclusive=bool(t.get("tax_inclusive", data.get("tax_inclusive") or False)),
            )
        )
    charges = []
    for c in data.get("additional_charges") or []:
        if not isinstance(c, dict):
            continue
        charges.append(Charge(description=c.get("description"), amount=_to_float(c.get("amount"))))

    tax_inc = data.get("tax_inclusive")
    if not isinstance(tax_inc, bool):
        tax_inc = None

    warnings = [str(w) for w in (data.get("extraction_warnings") or []) if w]

    return InvoiceExtraction(
        invoice_number=_build_field(data.get("invoice_number"), page_details, method="gguf_llm"),
        invoice_date=_build_field(data.get("invoice_date"), page_details, method="gguf_llm"),
        due_date=_build_field(data.get("due_date"), page_details, method="gguf_llm"),
        vendor_name=_build_field(data.get("vendor_name"), page_details, method="gguf_llm"),
        vendor_gstin=_build_field(data.get("vendor_gstin"), page_details, method="gguf_llm"),
        vendor_address=_build_field(data.get("vendor_address"), page_details, method="gguf_llm"),
        bill_to_name=_build_field(data.get("bill_to_name"), page_details, method="gguf_llm"),
        bill_to_gstin=_build_field(data.get("bill_to_gstin"), page_details, method="gguf_llm"),
        po_number=_build_field(data.get("po_number"), page_details, method="gguf_llm"),
        currency=_build_field(data.get("currency"), page_details, method="gguf_llm"),
        line_items=line_items,
        subtotal=_build_field(data.get("subtotal"), page_details, numeric=True, method="gguf_llm"),
        tax_details=tax_details,
        additional_charges=charges,
        discount_total=_build_field(data.get("discount_total"), page_details, numeric=True, method="gguf_llm"),
        total_amount=_build_field(data.get("total_amount"), page_details, numeric=True, method="gguf_llm"),
        tax_inclusive=tax_inc,
        extraction_warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Public API — called by extraction service
# ---------------------------------------------------------------------------

@with_retry(max_attempts=2, min_wait=1.0, max_wait=5.0)
async def extract_invoice_with_llm(
    text: str,
    page_details: list[dict],
    doc_type: str,
) -> InvoiceExtraction:
    """
    Extract structured invoice data.

    Strategy:
    1. Always run fast regex extractor first.
    2. If USE_LLM_FALLBACK=1 env var is set AND llama-cpp-python is working,
       try the GGUF LLM as a fallback for low-confidence regex results.
    3. The regex result is used if LLM is unavailable or crashes.

    The extractor ONLY extracts — it never makes business decisions.
    """
    logger.info("Running regex extraction for %s doc (%d chars)", doc_type, len(text))

    # Primary: fast regex extractor (always works, no downloads needed)
    extraction = await asyncio.to_thread(regex_extract_invoice, text, page_details)

    logger.info(
        "Regex extraction complete: invoice_number=%s vendor=%s total=%s currency=%s",
        extraction.invoice_number.value,
        extraction.vendor_name.value,
        extraction.total_amount.value,
        extraction.currency.value,
    )

    # Optional LLM fallback (only if explicitly enabled via env var)
    use_llm = os.environ.get("USE_LLM_FALLBACK", "0").strip() == "1"
    if use_llm:
        try:
            logger.info("USE_LLM_FALLBACK=1 — attempting GGUF LLM extraction...")
            extraction = await _llm_extract(text, page_details, doc_type)
        except Exception as e:
            logger.warning(
                "GGUF LLM extraction failed (%s) — using regex result instead.", e
            )

    return extraction


async def _llm_extract(
    text: str,
    page_details: list[dict],
    doc_type: str,
) -> InvoiceExtraction:
    """GGUF LLM extraction (optional fallback, requires llama-cpp-python)."""
    from backend.config import get_settings
    settings = get_settings()

    page_summary = "\n".join(
        f"=== PAGE {p['page']} ===\n{p['text'][:3000]}"
        for p in page_details
        if p.get("text")
    )
    if not page_summary:
        page_summary = text[:6000]

    user_prompt = f"""Extract fields from this {doc_type} invoice into the JSON template.

JSON Template:
{COMPACT_JSON_TEMPLATE}

Invoice Text:
{page_summary[:5000]}

Return ONLY the JSON object."""

    raw_output = await asyncio.to_thread(
        _generate_sync_gguf,
        settings.hf_model_id,
        settings.hf_gguf_filename,
        EXTRACTION_SYSTEM_PROMPT,
        user_prompt,
        settings.hf_max_new_tokens,
    )

    if not raw_output:
        raise ValueError("GGUF model returned empty response")

    raw_json = _extract_json_object(raw_output)
    data = json.loads(raw_json)
    return _compact_to_invoice_extraction(data, page_details)


def _generate_sync_gguf(
    repo_id: str,
    filename: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
) -> str:
    """Synchronous llama.cpp inference — may crash on incompatible CPUs."""
    global _cached_llm, _cached_key

    key = (repo_id, filename)
    if _cached_key != key or _cached_llm is None:
        from llama_cpp import Llama
        threads = max(2, (os.cpu_count() or 4) - 1)
        logger.info("Loading GGUF model '%s/%s' (threads=%d)...", repo_id, filename, threads)
        _cached_llm = Llama.from_pretrained(
            repo_id=repo_id,
            filename=filename,
            n_ctx=4096,
            n_threads=threads,
            verbose=False,
        )
        _cached_key = key
        logger.info("GGUF model loaded.")

    response = _cached_llm.create_chat_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.0,
        max_tokens=max_tokens,
    )
    return response["choices"][0]["message"]["content"] or ""
