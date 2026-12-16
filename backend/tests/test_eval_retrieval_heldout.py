"""Held-out retrieval evaluation (M3). Typesense/Ollama strategies need local
services, so CI re-runs only the in-memory baseline and checks it against the
committed report; the other strategies' numbers are recorded, not re-run."""

import asyncio
import json

import pytest

from evals.run_retrieval_heldout import DATASET, REPORT, run, score_case


def strip_timing(summary: dict) -> dict:
    return {k: v for k, v in summary.items() if not k.startswith(("latency", "query_"))}


def test_memory_baseline_matches_committed_report():
    fresh = asyncio.run(run(("memory",)))["strategies"]["memory"]
    committed = json.loads(REPORT.read_text("utf-8"))["strategies"]["memory"]
    assert strip_timing(fresh["summary"]) == strip_timing(committed["summary"])
    assert fresh["cases"] == committed["cases"]


def test_committed_report_records_model_and_all_strategies():
    report = json.loads(REPORT.read_text("utf-8"))
    assert set(report["strategies"]) == {
        "memory",
        "typesense_keyword",
        "typesense_semantic",
        "typesense_hybrid",
    }
    assert report["embedding"]["dimensions"] == 768
    assert report["embedding"]["model"] == "nomic-embed-text"


def test_dataset_is_held_out_and_synthetic():
    library = json.loads((DATASET / "library.json").read_text("utf-8"))
    assert "Held out" in library["note"]
    assert all(s["source"]["id"].startswith("synthetic-") for s in library["sources"])


@pytest.mark.parametrize(
    ("relevant", "ranked", "expected"),
    [
        (
            [["s", "A"]],
            [("s", "A"), ("s", "B")],
            {"recall@5": 1.0, "mrr": 1.0, "irrelevant@1": 0.0},
        ),
        (
            [["s", "A"]],
            [("s", "B"), ("s", "A")],
            {"recall@5": 1.0, "mrr": 0.5, "irrelevant@1": 1.0},
        ),
        ([["s", "A"], ["s", "C"]], [("s", "A")], {"recall@5": 0.5}),
        ([["s", "A"]], [], {"recall@5": 0.0, "mrr": 0.0, "irrelevant@1": 0.0}),
    ],
)
def test_metric_definitions(relevant, ranked, expected):
    row = score_case({"id": "x", "category": "c", "relevant": relevant}, ranked)
    assert {k: row[k] for k in expected} == expected


def test_unsupported_questions_count_any_returned_result():
    case = {"id": "x", "category": "unsupported", "relevant": []}
    assert score_case(case, [("s", "A")])["returns_any"] is True
    assert score_case(case, [])["returns_any"] is False
