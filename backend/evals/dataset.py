"""Load and validate a retrieval evaluation dataset.

Datasets are fictional and non-medical. Every source must be a development-only
synthetic fixture, so evaluation data can never satisfy the production evidence
policy or be mistaken for approved content.
"""

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.schemas.educational import Topic
from app.schemas.knowledge import ContentScope, PassageSet, SourceRegistry
from app.services.knowledge import (
    is_eligible_for_production_retrieval,
    is_synthetic_fixture,
)
from app.services.retrieval import MAX_QUERY_CHARS, load_passage_sets

DATASETS_DIR = Path(__file__).parent / "datasets"


class DatasetError(ValueError):
    """The evaluation dataset is inconsistent or not safely synthetic."""


class QueryKind(StrEnum):
    KEYWORD = "keyword"
    NEAR_DUPLICATE = "near_duplicate"
    PARAPHRASE = "paraphrase"
    NO_ANSWER = "no_answer"


class EvalQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, StringConstraints(pattern=r"^q\d{2,}$")]
    kind: QueryKind
    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS
        ),
    ]
    relevant_ids: tuple[str, ...]

    @model_validator(mode="after")
    def check_relevance(self) -> "EvalQuery":
        if (self.kind is QueryKind.NO_ANSWER) != (not self.relevant_ids):
            raise ValueError("Only no_answer queries have no relevant passages")
        if len(set(self.relevant_ids)) != len(self.relevant_ids):
            raise ValueError("Duplicate relevant passage IDs")
        return self


class QuerySet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    description: str
    topic: Topic
    queries: tuple[EvalQuery, ...]

    @model_validator(mode="after")
    def check_queries(self) -> "QuerySet":
        if not self.queries:
            raise ValueError("A query set needs at least one query")
        ids = [q.id for q in self.queries]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate query IDs")
        return self


@dataclass(frozen=True)
class RetrievalDataset:
    name: str
    topic: Topic
    registry: SourceRegistry
    passage_sets: tuple[PassageSet, ...]
    queries: tuple[EvalQuery, ...]
    fingerprint: str

    @property
    def passage_ids(self) -> frozenset[str]:
        return frozenset(p.id for s in self.passage_sets for p in s.passages)


def fingerprint_files(root: Path) -> str:
    """SHA-256 over every file's relative path and bytes, in sorted order."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def load_dataset(path: Path) -> RetrievalDataset:
    try:
        registry = SourceRegistry.model_validate_json(
            (path / "registry.json").read_text(encoding="utf-8")
        )
        passage_sets = tuple(load_passage_sets(path / "passages"))
        query_set = QuerySet.model_validate_json(
            (path / "queries.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise DatasetError(f"Cannot load dataset at {path.name}: {exc}") from exc

    for source in registry.sources:
        if (
            not is_synthetic_fixture(source)
            or source.content_scope is not ContentScope.DEVELOPMENT_ONLY
            or is_eligible_for_production_retrieval(source)
        ):
            raise DatasetError(
                f"Source '{source.id}' is not a development-only synthetic fixture"
            )
    known_sources = {s.id for s in registry.sources}
    if any(s.source_id not in known_sources for s in passage_sets):
        raise DatasetError("Passage set references a source missing from the registry")
    if query_set.topic is not registry.topic:
        raise DatasetError("Query set topic does not match the registry topic")

    dataset = RetrievalDataset(
        name=query_set.name,
        topic=query_set.topic,
        registry=registry,
        passage_sets=passage_sets,
        queries=query_set.queries,
        fingerprint=fingerprint_files(path),
    )
    if not dataset.passage_ids:
        raise DatasetError("Dataset has no passages")
    unknown = sorted(
        {pid for q in dataset.queries for pid in q.relevant_ids} - dataset.passage_ids
    )
    if unknown:
        raise DatasetError(f"Relevant IDs are not in the corpus: {', '.join(unknown)}")
    return dataset
