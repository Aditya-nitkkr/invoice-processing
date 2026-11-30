"""
PDF classifier: determines if a PDF is machine-readable or scanned.
Decision is based on the ratio of extractable text to page area.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Minimum characters per page to consider text machine-readable
TEXT_CHARS_PER_PAGE_THRESHOLD = 50


def classify_pdf(pdf_path: Path) -> str:
    """
    Returns: 'MACHINE_READABLE' | 'SCANNED' | 'MIXED' | 'UNKNOWN'
    Uses PyMuPDF to inspect text content on each page.
    """
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(str(pdf_path))
        total_pages = len(doc)
        if total_pages == 0:
            return "UNKNOWN"

        readable_pages = 0
        for page in doc:
            text = page.get_text("text").strip()
            if len(text) >= TEXT_CHARS_PER_PAGE_THRESHOLD:
                readable_pages += 1

        doc.close()

        ratio = readable_pages / total_pages
        if ratio >= 0.9:
            return "MACHINE_READABLE"
        elif ratio <= 0.1:
            return "SCANNED"
        elif ratio > 0.1:
            return "MIXED"
        return "UNKNOWN"

    except Exception as e:
        logger.warning("PDF classification failed: %s", e)
        return "UNKNOWN"
