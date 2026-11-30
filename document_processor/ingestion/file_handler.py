"""
Raw text extraction from PDFs using PyMuPDF + pdfplumber.
Returns per-page text with bounding box information where available.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def extract_text_pymupdf(pdf_path: Path) -> list[dict]:
    """
    Extract text using PyMuPDF. Returns list of page dicts:
    [{"page": 1, "text": "...", "blocks": [...]}]
    """
    try:
        import fitz

        doc = fitz.open(str(pdf_path))
        pages = []
        for i, page in enumerate(doc):
            blocks = page.get_text("blocks")  # list of (x0, y0, x1, y1, text, block_no, block_type)
            text_blocks = [
                {
                    "bbox": [b[0], b[1], b[2], b[3]],
                    "text": b[4].strip(),
                    "block_no": b[5],
                }
                for b in blocks
                if b[4].strip()
            ]
            full_text = page.get_text("text").strip()
            pages.append({"page": i + 1, "text": full_text, "blocks": text_blocks})
        doc.close()
        return pages
    except Exception as e:
        logger.error("PyMuPDF extraction failed: %s", e)
        return []


def extract_text_pdfplumber(pdf_path: Path) -> list[dict]:
    """
    Extract text using pdfplumber — better for tables.
    Returns list of page dicts.
    """
    try:
        import pdfplumber

        pages = []
        with pdfplumber.open(str(pdf_path)) as pdf:
            for i, page in enumerate(pdf.pages):
                text = page.extract_text() or ""
                tables = page.extract_tables() or []
                pages.append({
                    "page": i + 1,
                    "text": text.strip(),
                    "tables": tables,
                })
        return pages
    except Exception as e:
        logger.error("pdfplumber extraction failed: %s", e)
        return []


def extract_text_best_effort(pdf_path: Path) -> tuple[str, list[dict]]:
    """
    Try PyMuPDF first (faster), fall back to pdfplumber for table-heavy PDFs.
    Returns (combined_text, page_details).
    """
    pages = extract_text_pymupdf(pdf_path)
    combined = "\n\n".join(p["text"] for p in pages if p["text"])

    if len(combined.strip()) < 100:
        # Very little text found — try pdfplumber
        pages = extract_text_pdfplumber(pdf_path)
        combined = "\n\n".join(p["text"] for p in pages if p["text"])

    return combined, pages
