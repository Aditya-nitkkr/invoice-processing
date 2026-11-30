"""
Tesseract OCR processor for scanned PDF pages.
Converts each page to an image, then runs OCR.
Gracefully degrades if Tesseract is not installed.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def _tesseract_available() -> bool:
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def ocr_pdf(pdf_path: Path, dpi: int = 300) -> list[dict]:
    """
    Run OCR on each page of a PDF.
    Returns list of {"page": n, "text": "...", "confidence": float}
    Returns empty list if Tesseract is not available.
    """
    if not _tesseract_available():
        logger.warning(
            "Tesseract not found. OCR skipped for %s. "
            "Install from https://github.com/UB-Mannheim/tesseract/wiki",
            pdf_path.name,
        )
        return []

    try:
        import fitz
        import pytesseract
        from PIL import Image
        import io

        from backend.config import get_settings
        settings = get_settings()
        if settings.tesseract_cmd and settings.tesseract_cmd != "tesseract":
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd

        doc = fitz.open(str(pdf_path))
        results = []

        for i, page in enumerate(doc):
            # Render page to image at specified DPI
            mat = fitz.Matrix(dpi / 72, dpi / 72)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img_data = pix.tobytes("png")
            img = Image.open(io.BytesIO(img_data))

            # Preprocess: convert to grayscale for better OCR
            img = img.convert("L")

            # Run OCR with confidence data
            ocr_data = pytesseract.image_to_data(
                img,
                output_type=pytesseract.Output.DICT,
                config="--psm 3",  # Fully automatic page segmentation
            )
            text = pytesseract.image_to_string(img, config="--psm 3")

            # Calculate average confidence for non-empty words
            confidences = [
                c for c, t in zip(ocr_data["conf"], ocr_data["text"])
                if t.strip() and c != -1
            ]
            avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

            results.append({
                "page": i + 1,
                "text": text.strip(),
                "confidence": round(avg_confidence / 100.0, 3),  # normalize to 0–1
            })

        doc.close()
        return results

    except Exception as e:
        logger.error("OCR failed for %s: %s", pdf_path.name, e)
        return []
