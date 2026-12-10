from __future__ import annotations

import base64
import io
from difflib import SequenceMatcher
from pathlib import Path

import fitz
from PIL import Image

from .extractors import OCR_TIMEOUT_SECONDS
from .search import TOKEN_RE

PREVIEW_MAX_SIDE = 2400
MAX_REGIONS = 80
MAX_COMPARE_LINES = 2000


def _ocr_regions(image: Image.Image, query: str) -> list[list[float]]:
    try:
        import pytesseract  # type: ignore
    except ImportError:
        return []
    try:
        words = pytesseract.image_to_data(
            image, output_type=pytesseract.Output.DICT, timeout=OCR_TIMEOUT_SECONDS
        )
    except (pytesseract.TesseractNotFoundError, RuntimeError):
        return []
    terms = [term.casefold() for term in TOKEN_RE.findall(query)[:12]]
    matches = [
        index
        for index, text in enumerate(words["text"])
        if any(text.casefold().startswith(term) for term in terms)
    ][:MAX_REGIONS]
    return [
        list(
            (
                words["left"][index] / image.width,
                words["top"][index] / image.height,
                (words["left"][index] + words["width"][index]) / image.width,
                (words["top"][index] + words["height"][index]) / image.height,
            )
        )
        for index in matches
    ]


def _native_regions(page: fitz.Page, query: str) -> list[list[float]]:
    hits = page.search_for(query) or [
        rect for term in TOKEN_RE.findall(query)[:12] for rect in page.search_for(term)
    ]
    scale = (page.rect.width, page.rect.height, page.rect.width, page.rect.height)
    return [
        [
            max(0.0, min(1.0, value / extent))
            for value, extent in zip(rect, scale, strict=True)
        ]
        for hit in hits[:MAX_REGIONS]
        if (rect := hit * page.rotation_matrix)
    ]


def _open_preview(
    path: Path, page_number: int, query: str
) -> tuple[bytes, list, str | None]:
    if path.suffix.lower() == ".pdf":
        return _pdf_preview(path, page_number, query)
    with Image.open(path) as source:
        source.seek(page_number - 1)
        with source.convert("RGB") as image:
            image.thumbnail((PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE))
            regions = _ocr_regions(image, query) if query else []
            with io.BytesIO() as output:
                image.save(output, format="PNG")
                return output.getvalue(), regions, "ocr" if regions else None


def _pdf_preview(
    path: Path, page_number: int, query: str
) -> tuple[bytes, list, str | None]:
    with fitz.open(path) as document:
        page = document[page_number - 1]
        scale = min(2.0, PREVIEW_MAX_SIDE / max(page.rect.width, page.rect.height))
        pixmap = page.get_pixmap(
            matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB
        )
        regions = _native_regions(page, query) if query else []
        if regions or not query or page.get_text().strip():
            return pixmap.tobytes("png"), regions, "text" if regions else None
        with Image.frombytes(
            "RGB", (pixmap.width, pixmap.height), pixmap.samples
        ) as image:
            regions = _ocr_regions(image, query)
        return pixmap.tobytes("png"), regions, "ocr" if regions else None


def page_preview(path: Path, page_number: int, query: str) -> dict:
    image, regions, mode = _open_preview(path, page_number, query)
    encoded = base64.b64encode(image).decode("ascii")
    return {
        "image": f"data:image/png;base64,{encoded}",
        "regions": regions,
        "citation_mode": mode,
    }


def compare_text(before: str, after: str) -> dict:
    old_lines, new_lines = before.splitlines(), after.splitlines()
    truncated = max(len(old_lines), len(new_lines)) > MAX_COMPARE_LINES
    old_lines, new_lines = old_lines[:MAX_COMPARE_LINES], new_lines[:MAX_COMPARE_LINES]
    matcher = SequenceMatcher(None, old_lines, new_lines)
    changes = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            changes.extend(
                {"kind": "removed", "text": line} for line in old_lines[i1:i2]
            )
        if tag in {"replace", "insert"}:
            changes.extend({"kind": "added", "text": line} for line in new_lines[j1:j2])
    return {"changes": changes, "truncated": truncated}
