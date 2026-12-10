from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import fitz
from PIL import Image, ImageSequence

from .models import ExtractedPage

SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
OCR_DPI = 200
OCR_MAX_SIDE = 4000
OCR_TIMEOUT_SECONDS = 30
Progress = Callable[[int, int], None]


class OCRUnavailable(RuntimeError):
    """The optional OCR engine is missing."""


def extract_pdf_pages(
    path: str | Path, progress: Progress | None = None
) -> list[ExtractedPage]:
    """Extract native PDF text and use OCR on image-only pages when available."""
    path = Path(path)
    pages: list[ExtractedPage] = []
    ocr_available = True
    with fitz.open(path) as doc:
        if progress is not None:
            progress(0, len(doc))
        for idx, page in enumerate(doc, start=1):
            text = normalize_plan_text(page.get_text("text") or "")
            if not text and ocr_available and page.get_image_info():
                try:
                    text = _ocr_pdf_page(page)
                except OCRUnavailable:
                    ocr_available = False
            pages.append(ExtractedPage(page_number=idx, text=text))
            if progress is not None:
                progress(idx, len(doc))
    return pages


def _ocr_pdf_page(page: fitz.Page) -> str:
    scale = min(OCR_DPI / 72, OCR_MAX_SIDE / max(page.rect.width, page.rect.height))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    with Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples) as image:
        return _ocr_image(image)


def _ocr_image(image: Image.Image) -> str:
    try:
        import pytesseract  # type: ignore
    except ImportError as exc:
        raise OCRUnavailable from exc
    try:
        text = pytesseract.image_to_string(image, timeout=OCR_TIMEOUT_SECONDS)
    except pytesseract.TesseractNotFoundError as exc:
        raise OCRUnavailable from exc
    return normalize_plan_text(text)


def extract_plan_pages(
    path: str | Path, progress: Progress | None = None
) -> list[ExtractedPage]:
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        return extract_pdf_pages(path, progress)
    if ext in SUPPORTED_EXTENSIONS:
        with Image.open(path) as image:
            total = getattr(image, "n_frames", 1)
            if progress is not None:
                progress(0, total)
            pages = []
            for number, frame in enumerate(ImageSequence.Iterator(image), start=1):
                pages.append(ExtractedPage(page_number=number, text=_ocr_image(frame)))
                if progress is not None:
                    progress(number, total)
            return pages
    raise ValueError(
        f"Unsupported plan format: {ext}. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
    )


def normalize_plan_text(text: str) -> str:
    lines = (line.strip() for line in text.replace("\x00", " ").splitlines())
    return "\n".join(line for line in lines if line)
