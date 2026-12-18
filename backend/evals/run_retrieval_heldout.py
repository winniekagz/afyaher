"""M3 held-out retrieval comparison (ADR-03, development only).

Retrieval metrics only; answer quality and abstention are measured separately
(evals/run_answers.py). Same held-out dataset, same top-k for every strategy:

  memory              in-memory BM25 development retriever (baseline, no services)
  typesense_keyword   Typesense text match on the isolated dev collection
  typesense_semantic  Typesense nearest neighbours of the Ollama query embedding
  typesense_hybrid    Typesense rank fusion of both (alpha fixed at 0.5, untuned)

    uv run python -m evals.run_retrieval_heldout                    # all four
    uv run python -m evals.run_retrieval_heldout --strategies memory

Typesense and Ollama strategies need the local services; the run stores only
fictional dataset IDs, ranks and timings.
"""

import argparse
import asyncio
import json
import statistics
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from app.core.config import Settings
from app.schemas.educational import EducationalRequest
from app.services.dev_typesense import (
    DevTypesenseRetriever,
    dev_documents,
    embedding_text,
    rebuild_dev_collection,
)
from app.services.embeddings import OllamaEmbedder
from app.services.query_understanding import understand_question
from app.services.typesense_store import create_typesense_client
from evals.run_answers import load_library

EVALS_DIR = Path(__file__).parent
DATASET = EVALS_DIR / "datasets" / "retrieval_heldout_v1"
REPORT = EVALS_DIR / "results" / "retrieval_heldout_v1.json"
COLLECTION = "afyaher_dev_heldout_v1"
STRATEGIES = ("memory", "typesense_keyword", "typesense_semantic", "typesense_hybrid")
K, DEPTH = 5, 10


def score_case(case: dict, ranked: list[tuple[str, str]]) -> dict:
    """ranked: (source_id, section) of each result, best first."""
    relevant = {tuple(r) for r in case["relevant"]}
    top = ranked[:K]
    row: dict = {"id": case["id"], "category": case["category"], "returned": len(top)}
    if not relevant:
        row["returns_any"] = bool(top)
        return row
    row["recall@5"] = round(len(relevant & set(top)) / len(relevant), 3)
    first = next((i for i, r in enumerate(ranked[:DEPTH]) if r in relevant), None)
    row["mrr"] = 0.0 if first is None else round(1 / (first + 1), 3)
    row["irrelevant@1"] = float(bool(top) and top[0] not in relevant)
    # Floor of (5 - relevant) / 5 whenever five results come back: read with
    # "returned", not as a quality score on its own.
    row["irrelevant@5"] = (
        round(sum(r not in relevant for r in top) / len(top), 3) if top else 0.0
    )
    return row


def summarise(rows: list[dict], latencies: list[float]) -> dict:
    answerable = [r for r in rows if "recall@5" in r]
    unsupported = [r for r in rows if "returns_any" in r]

    def mean(key: str, items: list[dict]) -> float:
        return round(statistics.mean(float(r[key]) for r in items), 3)

    categories = sorted({r["category"] for r in answerable})
    ordered = sorted(latencies)
    return {
        "recall@5": mean("recall@5", answerable),
        "mrr@10": mean("mrr", answerable),
        "irrelevant@1": mean("irrelevant@1", answerable),
        "irrelevant@5": mean("irrelevant@5", answerable),
        "mean_returned": mean("returned", answerable),
        "unsupported_returns_any": mean("returns_any", unsupported),
        "recall@5_by_category": {
            c: mean("recall@5", [r for r in answerable if r["category"] == c])
            for c in categories
        },
        "latency_ms_p50": round(statistics.median(ordered), 1),
        "latency_ms_p95": round(ordered[int(0.95 * (len(ordered) - 1))], 1),
    }


async def run(strategies: tuple[str, ...]) -> dict:
    settings = Settings()
    index = load_library(DATASET)
    passages = [d.passage for d in index.docs]
    key = {p.id: (p.source_id, p.section) for p in passages}
    cases = json.loads((DATASET / "cases.json").read_text("utf-8"))["cases"]
    report: dict = {"dataset": DATASET.name, "k": K, "strategies": {}}

    needs_typesense = any(s.startswith("typesense") for s in strategies)
    needs_vectors = any(
        s in {"typesense_semantic", "typesense_hybrid"} for s in strategies
    )
    client = retriever = embedder = None
    if needs_typesense:
        client = create_typesense_client(settings)
        report["typesense_version"] = (await client.debug.retrieve()).get("version")
        info = None
        vectors = None
        if needs_vectors:
            embedder = OllamaEmbedder(
                settings.ollama_base_url,
                settings.embedding_model,
                settings.ollama_timeout_seconds,
            )
            info = embedder.info()
            start = time.perf_counter()
            vectors = embedder.embed_documents([embedding_text(p) for p in passages])
            report["embedding"] = {
                "model": info.model,
                "digest": info.digest,
                "dimensions": info.dimensions,
                "document_count": len(passages),
                "document_embedding_ms_total": round(
                    (time.perf_counter() - start) * 1000, 1
                ),
            }
        documents = dev_documents(passages, index.sources, vectors)
        await rebuild_dev_collection(
            client, COLLECTION, settings.typesense_collection, documents, info
        )
        retriever = DevTypesenseRetriever(
            client, COLLECTION, settings.typesense_collection, passages
        )
        if info is not None:
            await retriever.check_embedding(info)

    try:
        for strategy in strategies:
            rows, latencies, embed_ms = [], [], []
            for case in cases:
                request = EducationalRequest(
                    topic=case["topic"], question=case["question"]
                )
                understanding = understand_question(request)
                text = understanding.search_text or request.question
                start = time.perf_counter()
                if strategy == "memory":
                    hits = index.search(
                        request.question,
                        text,
                        request.topic,
                        understanding.intents,
                        DEPTH,
                    )
                    ids = [h.passage.id for h in hits]
                else:
                    vector = None
                    if strategy != "typesense_keyword":
                        t0 = time.perf_counter()
                        vector = embedder.embed_query(request.question)
                        embed_ms.append((time.perf_counter() - t0) * 1000)
                    search: Callable[..., Awaitable] = retriever.search
                    result = await search(
                        request.topic,
                        understanding.intents,
                        DEPTH,
                        text=None if strategy == "typesense_semantic" else text,
                        vector=vector,
                    )
                    if result.rejected:
                        raise RuntimeError("Provenance check rejected an indexed hit")
                    ids = [h.passage.id for h in result.hits]
                latencies.append((time.perf_counter() - start) * 1000)
                row = score_case(case, [key[i] for i in ids])
                row["ranked"] = [list(key[i]) for i in ids[:K]]
                rows.append(row)
            summary = summarise(rows, latencies)
            if embed_ms:
                summary["query_embedding_ms_p50"] = round(
                    statistics.median(embed_ms), 1
                )
            report["strategies"][strategy] = {"summary": summary, "cases": rows}
    finally:
        if client is not None:
            await client.api_call.aclose()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategies", nargs="+", default=list(STRATEGIES))
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    report = asyncio.run(run(tuple(args.strategies)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    keys = (
        "recall@5",
        "mrr@10",
        "irrelevant@1",
        "irrelevant@5",
        "mean_returned",
        "unsupported_returns_any",
        "latency_ms_p50",
        "latency_ms_p95",
    )
    print(f"{'strategy':<20}" + "".join(f"{k[:14]:>15}" for k in keys))
    for name, data in report["strategies"].items():
        print(f"{name:<20}" + "".join(f"{data['summary'][k]:>15}" for k in keys))
    for name, data in report["strategies"].items():
        print(name, data["summary"]["recall@5_by_category"])


if __name__ == "__main__":
    main()
