"""Retrieval metrics: pure functions, no I/O.

recall@k  share of a query's relevant passages that appear in the first k results.
MRR       mean of 1/rank of the first relevant result (0 when none is retrieved).
no-answer accuracy  share of unanswerable queries for which nothing was returned.

A retriever that always returns something can score well on recall and still be
unsafe: for health questions with no supporting evidence, the correct result is
an empty list, which is why no-answer accuracy is reported separately.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import fmean

DECIMALS = 4


def _check_ranking(retrieved: Sequence[str]) -> None:
    if len(set(retrieved)) != len(retrieved):
        raise ValueError("A ranking must not contain duplicate passage IDs")


def recall_at_k(retrieved: Sequence[str], relevant: Iterable[str], k: int) -> float:
    relevant_set = set(relevant)
    if not relevant_set:
        raise ValueError("recall@k is undefined for a query with no relevant passages")
    if k < 1:
        raise ValueError("k must be at least 1")
    _check_ranking(retrieved)
    return len(set(retrieved[:k]) & relevant_set) / len(relevant_set)


def reciprocal_rank(retrieved: Sequence[str], relevant: Iterable[str]) -> float:
    relevant_set = set(relevant)
    if not relevant_set:
        raise ValueError("Reciprocal rank is undefined with no relevant passages")
    _check_ranking(retrieved)
    for rank, passage_id in enumerate(retrieved, start=1):
        if passage_id in relevant_set:
            return 1 / rank
    return 0.0


@dataclass(frozen=True)
class QueryOutcome:
    query_id: str
    kind: str
    relevant: tuple[str, ...]
    retrieved: tuple[str, ...]

    @property
    def first_relevant_rank(self) -> int | None:
        for rank, passage_id in enumerate(self.retrieved, start=1):
            if passage_id in self.relevant:
                return rank
        return None


def _mean(values: list[float]) -> float | None:
    return round(fmean(values), DECIMALS) if values else None


def _summary(outcomes: Sequence[QueryOutcome], ks: Sequence[int]) -> dict[str, object]:
    answerable = [o for o in outcomes if o.relevant]
    unanswerable = [o for o in outcomes if not o.relevant]
    summary: dict[str, object] = {
        "queries": len(outcomes),
        "answerable": len(answerable),
        "no_answer": len(unanswerable),
    }
    for k in ks:
        summary[f"recall@{k}"] = _mean(
            [recall_at_k(o.retrieved, o.relevant, k) for o in answerable]
        )
    summary["mrr"] = _mean(
        [reciprocal_rank(o.retrieved, o.relevant) for o in answerable]
    )
    summary["answerable_empty_rate"] = _mean(
        [float(not o.retrieved) for o in answerable]
    )
    summary["no_answer_accuracy"] = _mean(
        [float(not o.retrieved) for o in unanswerable]
    )
    return summary


def summarise(outcomes: Sequence[QueryOutcome], ks: Iterable[int]) -> dict[str, object]:
    ks = sorted(set(ks))
    if not ks or ks[0] < 1:
        raise ValueError("k values must be positive")
    if not outcomes:
        raise ValueError("No outcomes to summarise")
    ids = [o.query_id for o in outcomes]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate query outcomes")
    kinds = sorted({o.kind for o in outcomes})
    return {
        "overall": _summary(outcomes, ks),
        "by_kind": {
            kind: _summary([o for o in outcomes if o.kind == kind], ks)
            for kind in kinds
        },
    }
