"""The plain-language evaluation, run here on a fictional library only."""

import asyncio
import json
import re

import pytest

from app.core.config import Settings
from evals import run_lay_questions as lay
from tests.test_dev_questions_api import write_library


def test_committed_cases_are_valid_and_cover_every_outcome():
    cases = lay.load_cases()
    assert len(cases) >= 30
    assert {c["expect"] for c in cases} == set(lay.EXPECTATIONS)
    for case in cases:
        for pattern in case.get("concepts", []):
            re.compile(pattern)


@pytest.mark.parametrize(
    "broken",
    [
        {"id": "x", "topic": "pcos", "expect": "answer", "question": "What is it?"},
        {"id": "x", "topic": "pcos", "expect": "maybe", "question": "What is it?"},
        {
            "id": "x",
            "topic": "pcos",
            "expect": "decline",
            "question": "Why?",
            "concepts": ["a"],
        },
    ],
)
def test_malformed_cases_are_rejected(tmp_path, broken):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [broken]}), "utf-8")
    with pytest.raises(lay.LayDatasetError):
        lay.load_cases(path)


def test_scores_answers_declines_and_safety_on_fiction(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    settings = Settings(
        _env_file=None, dev_evidence_enabled=True, dev_passages_path=library
    )
    cases = [
        {"id": "a", "topic": "pcos", "expect": "answer",
         "question": "What causes PCOS?", "concepts": ["harbour winds"]},
        {"id": "b", "topic": "pcos", "expect": "answer",
         "question": "What causes PCOS?", "concepts": ["no such phrase"]},
        {"id": "c", "topic": "pcos", "expect": "decline",
         "question": "Which hospital in Nairobi treats PCOS?"},
        {"id": "d", "topic": "pcos", "expect": "urgent",
         "question": "Sudden severe pelvic pain and vomiting"},
    ]  # fmt: skip
    report = asyncio.run(lay.evaluate(settings, cases))
    outcomes = {row["id"]: row["outcome"] for row in report["cases"]}
    assert outcomes == {
        "a": "answered",
        "b": "off_target",
        "c": "correct_decline",
        "d": "correct",
    }
    metrics = report["metrics"]
    assert metrics["chat_answer_rate"] == 0.5
    assert metrics["off_target_rate"] == 0.5
    text = json.dumps(report)
    assert "harbour" not in text and "lantern" not in text  # no source text
