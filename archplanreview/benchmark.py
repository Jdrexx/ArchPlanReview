"""Generate a labeled synthetic plan set and measure search-to-citation performance."""

from __future__ import annotations

import argparse
import io
import json
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

import fitz
from PIL import Image, ImageDraw, ImageFont

from .extractors import extract_plan_pages
from .review import page_preview
from .search import SearchIndex

DATASET = Path(__file__).resolve().parent.parent / "benchmarks" / "plan_set.json"
PAGE_WIDTH = 612
PAGE_HEIGHT = 792


def _draw_scan(page: fitz.Page, callouts: list[dict]) -> None:
    with Image.new("L", (PAGE_WIDTH * 2, PAGE_HEIGHT * 2), color="white") as image:
        canvas = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=38)
        for callout in callouts:
            x, y = callout["baseline"]
            canvas.text(
                (x * 2, y * 2), callout["text"], font=font, fill="black", anchor="ls"
            )
        with io.BytesIO() as output:
            image.save(output, format="PNG")
            page.insert_image(page.rect, stream=output.getvalue())


def generate_fixtures(
    dataset: dict, target: Path, include_ocr: bool
) -> dict[str, Path]:
    target.mkdir(parents=True, exist_ok=True)
    fixtures = {}
    for plan in dataset["plans"]:
        scanned = plan.get("scanned", False)
        if scanned and not include_ocr:
            continue
        path = target / plan["file"]
        with fitz.open() as doc:
            for callouts in plan["pages"]:
                page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
                if scanned:
                    _draw_scan(page, callouts)
                else:
                    for callout in callouts:
                        page.insert_text(
                            tuple(callout["baseline"]), callout["text"], fontsize=14
                        )
            doc.save(path)
        fixtures[path.name] = path
    return fixtures


def _correct_region(preview: dict, anchor: list[int]) -> bool:
    x, y = anchor[0] / PAGE_WIDTH, anchor[1] / PAGE_HEIGHT
    tolerance = 0.006
    return any(
        x0 - tolerance <= x <= x1 + tolerance and y0 - tolerance <= y <= y1 + tolerance
        for x0, y0, x1, y1 in preview["regions"]
    )


def benchmark(
    dataset: dict, directory: Path, *, include_ocr: bool, top_k: int = 5
) -> dict:
    fixtures = generate_fixtures(dataset, directory / "plans", include_ocr)
    index = SearchIndex(directory / "benchmark.sqlite")
    for filename, path in fixtures.items():
        index.add_document(filename, extract_plan_pages(path), str(path))

    rows = [
        _run_query(case, index, fixtures, top_k)
        for case in dataset["queries"]
        if not case.get("scanned") or include_ocr
    ]
    expected = sum(row["expected"] for row in rows)
    retrieved = sum(row["retrieved"] for row in rows)
    correct = sum(row["correct"] for row in rows)
    times = [
        row["first_citation_ms"] for row in rows if row["first_citation_ms"] is not None
    ]
    return {
        "queries": len(rows),
        "top_k": top_k,
        "relevant_sheet_recall": retrieved / max(1, expected),
        "citation_accuracy": correct / max(1, retrieved),
        "correct_citation_recall": correct / max(1, expected),
        "median_first_citation_ms": round(statistics.median(times), 2)
        if times
        else None,
        "cases": rows,
    }


def _run_query(
    case: dict, index: SearchIndex, fixtures: dict[str, Path], top_k: int
) -> dict:
    labels = {(item["file"], item["page"]): item["anchor"] for item in case["expected"]}
    query = case["query"]
    started = perf_counter()
    results = index.search(query, limit=top_k)
    retrieved = correct = 0
    first = None
    for hit in results:
        anchor = labels.get((hit.filename, hit.page_number))
        if anchor is None:
            continue
        retrieved += 1
        preview = page_preview(fixtures[hit.filename], hit.page_number, query)
        if _correct_region(preview, anchor):
            correct += 1
            if first is None:
                first = round((perf_counter() - started) * 1000, 2)
    return {
        "query": query,
        "expected": len(labels),
        "retrieved": retrieved,
        "correct": correct,
        "other_results": len(results) - retrieved,
        "first_citation_ms": first,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--include-ocr",
        action="store_true",
        help="Include a rasterized plan; requires Tesseract.",
    )
    parser.add_argument(
        "--fixtures", type=Path, help="Write generated demo PDFs to this path and exit."
    )
    args = parser.parse_args()
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    if args.fixtures:
        print(
            "\n".join(
                str(path)
                for path in generate_fixtures(
                    dataset, args.fixtures, args.include_ocr
                ).values()
            )
        )
        return
    with tempfile.TemporaryDirectory(prefix="archplanreview-benchmark-") as directory:
        result = benchmark(dataset, Path(directory), include_ocr=args.include_ocr)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
