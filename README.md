# ArchPlanReview

![Python](https://img.shields.io/badge/Python-3.11+-blue?style=flat-square&logo=python)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite)
![PyMuPDF](https://img.shields.io/badge/PyMuPDF-FF6F00?style=flat-square)
![FTS5](https://img.shields.io/badge/FTS5-4A90D9?style=flat-square)

A local-first web app for searching architectural plan sets. Upload PDFs or image sheets, extract text, then search for rooms, notes, dimensions, sheet references, and construction keywords.

[PaperTrail](https://github.com/Jdrexx/papertrail#readme) combines ArchPlanReview, Knowledge Assistant, and ScanExcel in one local document app.

## Features

- Upload PDF, PNG, JPG, or TIFF plan files
- Extract text from digital PDFs with PyMuPDF
- Optional Tesseract OCR for scanned/image-only sheets
- SQLite FTS5 full-text search with prefix matching (handles OCR-imperfect terms)
- Background indexing with page progress
- Cited sheet viewer with highlights, zoom, and extracted text
- Side-by-side revisions with added and removed text lines
- FastAPI JSON endpoints for integration with AI/RAG workflows
- One-click launcher: `run.bat` (Windows)

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
uvicorn archplanreview.app:app --reload
```

Then open http://127.0.0.1:8000

Windows: double-click `run.bat`

## API

| Method | Path                            | Description             |
| ------ | ------------------------------- | ----------------------- |
| GET    | `/api/health`                   | App health              |
| POST   | `/api/documents`                | Upload a plan file      |
| GET    | `/api/documents`                | List indexed documents  |
| GET    | `/api/search?q=mechanical+room` | Search indexed plans    |
| GET    | `/api/documents/{id}/pages/{n}` | Get extracted page text |

## Tests

```bash
pytest -q
```

## Review demo and benchmark

```bash
python -m archplanreview.benchmark --fixtures ./data/demo-plans
python -m archplanreview.benchmark
```

Upload the generated revisions and search for `DOOR D-12 CLEAR WIDTH`. Open either result to see its highlighted callout. Compare page one of both revisions to see the width change. One background worker indexes plans. Job progress lives in the running process, and indexed documents persist in SQLite.

The synthetic benchmark reports top-five relevant-sheet recall, the share of retrieved citations whose highlight covers the labeled anchor, and median elapsed time from issuing a query to rendering the first correct citation. Add `--include-ocr` to evaluate a raster PDF with Tesseract installed.

## OCR Notes

Digital PDF text works immediately. To index image-only PDF pages or upload images, install the OCR extra and the Tesseract executable:

```bash
pip install -e '.[ocr]'
# Install Tesseract binary system-wide
```

PDFs still index their digital text without OCR. Uploads of standalone images require OCR.
