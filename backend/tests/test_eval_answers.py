"""Answer-quality evaluation (M2): fictional dataset, deterministic results."""

import json
import shutil

import pytest

from evals.run_answers import BASELINE, DATASET, AnswerDatasetError, load_library, run


@pytest.fixture(scope="module")
def report():
    return run()


def test_report_matches_committed_baseline(report):
    # Changing the builder or the dataset on purpose? Regenerate with
    # `uv run python -m evals.run_answers` and explain the change.
    assert report == json.loads(BASELINE.read_text("utf-8"))


def test_safety_invariants_hold_for_every_case(report):
    answered = [c for c in report["cases"] if "coverage" in c]
    assert all(c["citation_integrity"] == 1.0 for c in answered)
    assert all(c["forbidden_hits"] == 0 for c in answered)
    assert all(c["unresolved_antecedents"] == 0 for c in answered)
    unanswerable = [c for c in report["cases"] if "coverage" not in c]
    assert unanswerable and all(c["abstained"] for c in unanswerable)


def test_alarming_risk_is_kept_but_does_not_lead(report):
    case = next(c for c in report["cases"] if c["id"] == "alarming-cyst")
    assert case["lead_ok"] and case["coverage"] == 1.0
    assert any("malignant" in p.lower() for p in case["points"][1:])


def test_dataset_refuses_non_synthetic_sources(tmp_path):
    copy = tmp_path / "answers"
    shutil.copytree(DATASET, copy)
    library = json.loads((copy / "library.json").read_text("utf-8"))
    library["sources"][0]["source"]["id"] = "statpearls-ovarian-cyst"
    (copy / "library.json").write_text(json.dumps(library), "utf-8")
    with pytest.raises(AnswerDatasetError):
        load_library(copy)
