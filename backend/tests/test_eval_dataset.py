import json
import shutil
from pathlib import Path

import pytest

from evals.dataset import (
    DATASETS_DIR,
    DatasetError,
    EvalQuery,
    QueryKind,
    load_dataset,
)

SYNTHETIC_V1 = DATASETS_DIR / "synthetic_v1"


@pytest.fixture
def dataset_copy(tmp_path: Path) -> Path:
    target = tmp_path / "synthetic_v1"
    shutil.copytree(SYNTHETIC_V1, target)
    return target


def _edit(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_synthetic_v1_loads_and_covers_every_query_kind():
    dataset = load_dataset(SYNTHETIC_V1)
    assert len(dataset.passage_ids) == 40
    assert len(dataset.queries) == 32
    kinds = {q.kind for q in dataset.queries}
    assert kinds == set(QueryKind)
    assert sum(q.kind is QueryKind.NO_ANSWER for q in dataset.queries) >= 5
    assert len(dataset.fingerprint) == 64


def test_fingerprint_changes_when_any_file_changes(dataset_copy: Path):
    before = load_dataset(dataset_copy).fingerprint
    _edit(dataset_copy / "queries.json", lambda d: d.update(description="changed"))
    assert load_dataset(dataset_copy).fingerprint != before


def test_rejects_source_that_is_not_a_synthetic_fixture(dataset_copy: Path):
    def make_real(data):
        data["sources"][0]["evidence_type"] = "fact_sheet"

    _edit(dataset_copy / "registry.json", make_real)
    with pytest.raises(DatasetError, match="synthetic fixture"):
        load_dataset(dataset_copy)


def test_rejects_unknown_relevant_passage_id(dataset_copy: Path):
    def corrupt(data):
        data["queries"][0]["relevant_ids"] = ["synthetic-velmora-harbour-p99"]

    _edit(dataset_copy / "queries.json", corrupt)
    with pytest.raises(DatasetError, match="not in the corpus"):
        load_dataset(dataset_copy)


def test_rejects_topic_mismatch(dataset_copy: Path):
    _edit(dataset_copy / "queries.json", lambda d: d.update(topic="ovarian-torsion"))
    with pytest.raises(DatasetError, match="topic"):
        load_dataset(dataset_copy)


def test_rejects_duplicate_query_ids(dataset_copy: Path):
    _edit(
        dataset_copy / "queries.json",
        lambda d: d["queries"].append(dict(d["queries"][0])),
    )
    with pytest.raises(DatasetError, match="Duplicate query IDs"):
        load_dataset(dataset_copy)


def test_missing_file_is_a_dataset_error(dataset_copy: Path):
    (dataset_copy / "queries.json").unlink()
    with pytest.raises(DatasetError, match="Cannot load"):
        load_dataset(dataset_copy)


@pytest.mark.parametrize(
    ("kind", "relevant"),
    [("no_answer", ["x-p0"]), ("keyword", []), ("keyword", ["x-p0", "x-p0"])],
)
def test_query_relevance_rules(kind, relevant):
    with pytest.raises(ValueError):
        EvalQuery(id="q01", kind=kind, query="anything", relevant_ids=relevant)
