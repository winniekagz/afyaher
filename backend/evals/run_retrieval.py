"""Measure retrieval on a synthetic dataset and write a JSON report.

From backend/:
    uv run python -m evals.run_retrieval --retriever keyword
    uv run python -m evals.run_retrieval --retriever typesense   # needs local Typesense

The keyword report is deterministic and is checked in CI against
evals/baselines/. The Typesense report needs a running server, so it is run and
committed manually; it rebuilds only an afyaher_eval_* collection.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from typesense.exceptions import TypesenseClientError

from app.core.config import Settings
from app.services.typesense_store import (
    TEXT_QUERY_BY,
    TypesenseUnavailable,
    create_typesense_client,
)
from evals.dataset import DATASETS_DIR, RetrievalDataset, load_dataset
from evals.metrics import QueryOutcome, summarise
from evals.retrievers import (
    DEFAULT_EVAL_COLLECTION,
    eval_documents,
    keyword_search,
    rebuild_eval_collection,
    typesense_search,
)

BASELINES_DIR = Path(__file__).parent / "baselines"
DEFAULT_KS = (1, 3, 5)


def build_report(
    dataset: RetrievalDataset,
    retriever: dict[str, object],
    ks: Sequence[int],
    outcomes: Sequence[QueryOutcome],
) -> dict[str, object]:
    return {
        "dataset": {
            "name": dataset.name,
            "fingerprint_sha256": dataset.fingerprint,
            "passages": len(dataset.passage_ids),
            "queries": len(dataset.queries),
        },
        "retriever": retriever,
        "k": sorted(set(ks)),
        "metrics": summarise(outcomes, ks),
        "queries": [
            {
                "id": o.query_id,
                "kind": o.kind,
                "retrieved": list(o.retrieved),
                "first_relevant_rank": o.first_relevant_rank,
            }
            for o in outcomes
        ],
    }


def _outcomes(
    dataset: RetrievalDataset, results: Sequence[tuple[str, ...]]
) -> list[QueryOutcome]:
    return [
        QueryOutcome(q.id, q.kind.value, q.relevant_ids, retrieved)
        for q, retrieved in zip(dataset.queries, results, strict=True)
    ]


def evaluate_keyword(
    dataset: RetrievalDataset, ks: Sequence[int] = DEFAULT_KS
) -> dict[str, object]:
    limit = max(ks)
    results = [keyword_search(dataset, q.query, limit) for q in dataset.queries]
    retriever = {"name": "keyword", "implementation": "app.services.retrieval.retrieve"}
    return build_report(dataset, retriever, ks, _outcomes(dataset, results))


async def evaluate_typesense(
    dataset: RetrievalDataset,
    settings: Settings,
    collection: str = DEFAULT_EVAL_COLLECTION,
    ks: Sequence[int] = DEFAULT_KS,
) -> dict[str, object]:
    limit = max(ks)
    client = create_typesense_client(settings)
    try:
        await rebuild_eval_collection(
            client, collection, settings.typesense_collection, eval_documents(dataset)
        )
        debug = await client.debug.retrieve()
        results = [
            await typesense_search(client, collection, q.query, limit)
            for q in dataset.queries
        ]
    finally:
        await client.api_call.aclose()
    retriever = {
        "name": "typesense",
        "collection": collection,
        "query_by": TEXT_QUERY_BY,
        "server_version": debug.get("version") if isinstance(debug, dict) else None,
    }
    return build_report(dataset, retriever, ks, _outcomes(dataset, results))


def write_report(report: dict[str, object], path: Path) -> None:
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def format_summary(report: dict[str, object]) -> str:
    metrics = report["metrics"]
    assert isinstance(metrics, dict)
    rows = [("overall", metrics["overall"]), *metrics["by_kind"].items()]
    columns = [c for c in rows[0][1] if c not in {"queries", "answerable", "no_answer"}]
    fmt: Callable[[object], str] = lambda v: "-" if v is None else f"{v:.3f}"  # noqa: E731
    lines = ["kind".ljust(16) + "n".rjust(4) + "".join(c.rjust(24) for c in columns)]
    for kind, values in rows:
        lines.append(
            kind.ljust(16)
            + str(values["queries"]).rjust(4)
            + "".join(fmt(values[c]).rjust(24) for c in columns)
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", default="synthetic_v1")
    parser.add_argument("--retriever", choices=["keyword", "typesense"], required=True)
    parser.add_argument("--k", type=int, nargs="+", default=list(DEFAULT_KS))
    parser.add_argument("--collection", default=DEFAULT_EVAL_COLLECTION)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    dataset = load_dataset(DATASETS_DIR / args.dataset)
    if args.retriever == "keyword":
        report = evaluate_keyword(dataset, args.k)
    else:
        try:
            report = asyncio.run(
                evaluate_typesense(dataset, Settings(), args.collection, args.k)
            )
        except (TypesenseUnavailable, TypesenseClientError, OSError) as exc:
            print(f"Typesense evaluation failed: {type(exc).__name__}", file=sys.stderr)
            return 1
    output = (
        args.output or BASELINES_DIR / f"retrieval_{args.retriever}_{args.dataset}.json"
    )
    write_report(report, output)
    print(format_summary(report))
    print(f"\nReport written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
