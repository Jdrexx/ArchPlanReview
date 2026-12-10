from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .extractors import SUPPORTED_EXTENSIONS
from .jobs import PLAN_WORKER, IndexJobs, index_document
from .review import compare_text, page_preview
from .search import SearchIndex

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = Path.cwd() / "data"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB per plan upload
logger = logging.getLogger(__name__)


def _store_upload(file: UploadFile, stored_path: Path) -> None:
    bytes_written = 0
    with stored_path.open("wb") as out:
        while chunk := file.file.read(1024 * 1024):
            bytes_written += len(chunk)
            if bytes_written > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit",
                )
            out.write(chunk)


def _receive_upload(file: UploadFile, upload_dir: Path) -> tuple[str, Path]:
    filename = Path(file.filename or "plan.pdf").name
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format {ext}. Upload PDF, PNG, JPG, or TIFF.",
        )
    stored_path = upload_dir / f"{uuid.uuid4().hex}{ext}"
    try:
        _store_upload(file, stored_path)
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise
    return filename, stored_path


def _find_page(index: SearchIndex, document_id: int, page_number: int) -> str:
    text = index.get_page_text(document_id, page_number)
    if text is None:
        raise HTTPException(status_code=404, detail="Page not found")
    return text


def _source_path(index: SearchIndex, upload_dir: Path, document_id: int) -> Path:
    source = index.get_source(document_id)
    if source is None or not source[1]:
        raise HTTPException(status_code=404, detail="Source file not found")
    path = Path(source[1]).resolve()
    if not path.is_relative_to(upload_dir) or not path.is_file():
        raise HTTPException(status_code=404, detail="Source file not found")
    return path


def create_app(data_dir: str | Path = DEFAULT_DATA_DIR) -> FastAPI:
    data_dir = Path(data_dir)
    upload_dir = (data_dir / "uploads").resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    index = SearchIndex(data_dir / "archplanreview.sqlite")
    jobs = IndexJobs(index)

    app = FastAPI(
        title="ArchPlanReview",
        description="Local-first architectural plan upload, text extraction, and search.",
        version="0.1.0",
    )
    app.state.index = index
    app.state.upload_dir = upload_dir

    static_dir = PACKAGE_DIR / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    def home() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "app": "ArchPlanReview"}

    @app.get("/api/documents")
    def list_documents() -> dict:
        return {"documents": index.list_documents()}

    @app.post("/api/documents", status_code=201)
    async def upload_document(file: Annotated[UploadFile, File()]) -> dict:
        filename, stored = await run_in_threadpool(_receive_upload, file, upload_dir)
        future = PLAN_WORKER.submit(index_document, index, stored, filename)
        return await asyncio.shield(asyncio.wrap_future(future))

    @app.post("/api/index-jobs", status_code=202)
    async def start_job(file: Annotated[UploadFile, File()]) -> dict:
        filename, stored = await run_in_threadpool(_receive_upload, file, upload_dir)
        try:
            job = jobs.submit(stored, filename)
        except Exception:
            stored.unlink(missing_ok=True)
            raise
        return {"id": job.id, "state": job.state}

    @app.get("/api/index-jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        return jobs.get(job_id)

    @app.get("/api/search")
    def search(
        q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=100)
    ) -> dict:
        hits = index.search(q, limit=limit)
        return {"query": q, "results": [hit.__dict__ for hit in hits]}

    @app.get("/api/documents/{document_id}/pages/{page_number}")
    def get_page(document_id: int, page_number: int) -> dict:
        text = _find_page(index, document_id, page_number)
        return {"document_id": document_id, "page_number": page_number, "text": text}

    @app.get("/api/documents/{document_id}/pages/{page_number}/preview")
    async def preview(
        document_id: int,
        page_number: int,
        q: Annotated[str, Query(max_length=300)] = "",
    ) -> dict:
        await run_in_threadpool(_find_page, index, document_id, page_number)
        path = await run_in_threadpool(_source_path, index, upload_dir, document_id)
        try:
            future = PLAN_WORKER.submit(page_preview, path, page_number, q.strip())
            return await asyncio.wrap_future(future)
        except (OSError, ValueError, RuntimeError) as exc:
            logger.warning("Could not render plan %s", path.name, exc_info=True)
            raise HTTPException(
                status_code=422, detail="Could not render sheet."
            ) from exc

    @app.get("/api/compare")
    def compare(
        before: int, after: int, before_page: int = 1, after_page: int = 1
    ) -> dict:
        baseline = _find_page(index, before, before_page)
        revision = _find_page(index, after, after_page)
        return compare_text(baseline, revision)

    return app


app = create_app()
