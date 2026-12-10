import time

import fitz
from fastapi.testclient import TestClient

from archplanreview.app import create_app


def plan(text):
    with fitz.open() as document:
        document.new_page().insert_text((50, 80), text)
        return document.tobytes()


def test_background_upload_preview_and_revision_comparison(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        queued = client.post(
            "/api/index-jobs",
            files={"file": ("revision-a.pdf", plan("DUCT ABOVE GRID C3"))},
        )
        assert queued.status_code == 202
        for _ in range(100):
            status = client.get(f"/api/index-jobs/{queued.json()['id']}").json()
            if status["state"] in {"succeeded", "failed"}:
                break
            time.sleep(0.02)

        assert status["state"] == "succeeded"
        assert status["processed"] == status["total"] == 1
        original_id = status["document_id"]
        revision_id = client.post(
            "/api/documents",
            files={"file": ("revision-b.pdf", plan("DUCT ABOVE GRID C5"))},
        ).json()["id"]
        preview = client.get(
            f"/api/documents/{original_id}/pages/1/preview", params={"q": "GRID C3"}
        ).json()
        assert preview["image"].startswith("data:image/png;base64,")
        assert preview["citation_mode"] == "text"
        x0, y0, x1, y1 = preview["regions"][0]
        assert 0 < x0 < x1 < 1 and 0 < y0 < y1 < 1
        comparison = client.get(
            "/api/compare",
            params={
                "before": original_id,
                "after": revision_id,
                "before_page": 1,
                "after_page": 1,
            },
        ).json()
        assert comparison["changes"] == [
            {"kind": "removed", "text": "DUCT ABOVE GRID C3"},
            {"kind": "added", "text": "DUCT ABOVE GRID C5"},
        ]
