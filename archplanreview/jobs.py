from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from threading import Lock

from fastapi import HTTPException

from .extractors import OCRUnavailable, Progress, extract_plan_pages
from .search import SearchIndex

# PyMuPDF operations share one worker, so extraction, rendering, and OCR do not
# run concurrently across Python threads in the same process.
PLAN_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plan")
logger = logging.getLogger(__name__)
HISTORY_LIMIT = 80
PENDING_LIMIT = 8


def index_document(
    index: SearchIndex, path: Path, filename: str, progress: Progress | None = None
) -> dict:
    try:
        try:
            pages = extract_plan_pages(path, progress)
        except OCRUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail="Image OCR requires the OCR extra and the Tesseract executable.",
            ) from exc
        except Exception as exc:
            logger.warning("Could not extract plan %s", path.name, exc_info=True)
            raise HTTPException(
                status_code=422, detail="Could not process plan."
            ) from exc
        document_id = index.add_document(filename, pages, str(path))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"id": document_id, "filename": filename, "page_count": len(pages)}


@dataclass(frozen=True)
class Job:
    id: str
    filename: str
    state: str = "queued"
    processed: int = 0
    total: int = 0
    document_id: int | None = None
    error: str | None = None


class IndexJobs:
    def __init__(self, index: SearchIndex):
        self._index = index
        self._jobs: dict[str, Job] = {}
        self._lock = Lock()

    def submit(self, stored_path: Path, filename: str) -> Job:
        with self._lock:
            pending = sum(
                j.state in {"queued", "processing"} for j in self._jobs.values()
            )
            if pending >= PENDING_LIMIT:
                raise HTTPException(
                    status_code=429,
                    detail="The indexing queue is full. Try again later.",
                )
            if len(self._jobs) >= HISTORY_LIMIT:
                oldest = next(
                    j.id
                    for j in self._jobs.values()
                    if j.state in {"succeeded", "failed"}
                )
                del self._jobs[oldest]
            job = Job(uuid.uuid4().hex, filename)
            self._jobs[job.id] = job
            PLAN_WORKER.submit(self._process, job.id, stored_path, filename)
            return job

    def get(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Indexing job not found.")
        return asdict(job)

    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            self._jobs[job_id] = replace(self._jobs[job_id], **fields)

    def _process(self, job_id: str, path: Path, filename: str) -> None:
        self._update(job_id, state="processing")

        def report(processed: int, total: int) -> None:
            self._update(job_id, processed=processed, total=total)

        try:
            result = index_document(self._index, path, filename, report)
        except HTTPException as exc:
            self._update(job_id, state="failed", error=str(exc.detail))
        except Exception:
            logger.exception("Could not index stored plan %s", path.name)
            self._update(job_id, state="failed", error="Could not index plan.")
        else:
            count = result["page_count"]
            self._update(
                job_id,
                state="succeeded",
                document_id=result["id"],
                processed=count,
                total=count,
            )
