"""Compare query rewriting and Typesense token-dropping settings (T-23a).

From backend/ with local Typesense running:
    uv run python -m evals.compare_queries

Query modes:
  raw             the question as typed (current production behaviour)
  content         question framing and stopwords removed (query_understanding)
  content_intent  content words plus question-kind words ("cause", "symptoms")

Topic words are not added: the synthetic corpus is not about any condition.
Only the isolated afyaher_eval_* collection is rebuilt.
"""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

from app.core.config import Settings
from app.schemas.educational import Topic
from app.services.query_understanding import (
    build_search_text,
    detect_intents,
    normalise,
)
from app.services.typesense_store import create_typesense_client
from evals.dataset import DATASETS_DIR, RetrievalDataset, load_dataset
from evals.metrics import QueryOutcome, summarise
from evals.retrievers import (
    DEFAULT_EVAL_COLLECTION,
    eval_documents,
    keyword_search,
    rebuild_eval_collection,
    typesense_search,
)

RESULTS = Path(__file__).parent / "results" / "query_grid_synthetic_v1.json"
KS = (1, 3, 5)
DROP_MODES = (
    "right_to_left",
    "left_to_right",
    "both:1",
)  # plain "both" is rejected by 30.2


def _content(question: str, with_intents: bool) -> str:
    text = normalise(question)
    intents = detect_intents(text) if with_intents else ()
    return build_search_text(text, Topic.PCOS, None, intents) or question


QUERY_MODES: dict[str, Callable[[str], str]] = {
    "raw": lambda q: q,
    "content": lambda q: _content(q, False),
    "content_intent": lambda q: _content(q, True),
}


def _row(dataset: RetrievalDataset, results: list[tuple[str, ...]]) -> dict:
    outcomes = [
        QueryOutcome(q.id, q.kind.value, q.relevant_ids, r)
        for q, r in zip(dataset.queries, results, strict=True)
    ]
    report = summarise(outcomes, KS)
    overall = report["overall"]
    return {
        "recall@1": overall["recall@1"],
        "recall@5": overall["recall@5"],
        "mrr": overall["mrr"],
        "paraphrase_recall@5": report["by_kind"]["paraphrase"]["recall@5"],
        "no_answer_accuracy": overall["no_answer_accuracy"],
    }


async def run(dataset: RetrievalDataset, settings: Settings) -> list[dict]:
    rows = []
    for mode, transform in QUERY_MODES.items():
        results = [
            keyword_search(dataset, transform(q.query), max(KS))
            for q in dataset.queries
        ]
        rows.append({"retriever": "keyword", "query": mode, **_row(dataset, results)})
    client = create_typesense_client(settings)
    try:
        await rebuild_eval_collection(
            client,
            DEFAULT_EVAL_COLLECTION,
            settings.typesense_collection,
            eval_documents(dataset),
        )
        for drop in DROP_MODES:
            for mode, transform in QUERY_MODES.items():
                results = [
                    await typesense_search(
                        client,
                        DEFAULT_EVAL_COLLECTION,
                        transform(q.query),
                        max(KS),
                        {"drop_tokens_mode": drop},
                    )
                    for q in dataset.queries
                ]
                rows.append(
                    {
                        "retriever": f"typesense/{drop}",
                        "query": mode,
                        **_row(dataset, results),
                    }
                )
    finally:
        await client.api_call.aclose()
    return rows


def main() -> int:
    dataset = load_dataset(DATASETS_DIR / "synthetic_v1")
    rows = asyncio.run(run(dataset, Settings()))
    RESULTS.write_text(
        json.dumps(
            {"dataset_fingerprint_sha256": dataset.fingerprint, "rows": rows}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    columns = list(rows[0])
    print("".join(c.ljust(24) for c in columns))
    for row in rows:
        print("".join(str(row[c]).ljust(24) for c in columns))
    print(f"\nWritten to {RESULTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
