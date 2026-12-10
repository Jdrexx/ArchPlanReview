import json

from archplanreview.benchmark import DATASET, benchmark


def test_labeled_plan_set_retrieves_cited_callouts(tmp_path):
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    result = benchmark(data, tmp_path, include_ocr=False)

    assert result["queries"] == 5
    assert result["relevant_sheet_recall"] == 1
    assert result["correct_citation_recall"] == 1
    assert result["median_first_citation_ms"] > 0
    assert result["cases"][-1]["other_results"] == 0
