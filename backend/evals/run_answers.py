"""Answer-quality evaluation for the development answer builder (ADR-01).

Fictional, non-medical dataset only. Runs retrieval and extraction exactly as
the API does (screen -> understand -> search -> compose) and measures what can
be checked automatically. Tone, readability and whether an answer would feel
alarming to a reader are human editorial judgements; see evals/README.md.

    uv run python -m evals.run_answers            # writes the baseline report
    uv run python -m evals.run_answers --output /tmp/x.json
"""

import argparse
import asyncio
import json
from pathlib import Path
from statistics import mean

from app.schemas.dev_evidence import DevSource
from app.schemas.educational import EducationalRequest
from app.services.dev_answers import (
    DEV_SEARCH_LIMIT,
    NEEDS_CONTEXT,
    compose_dev_answer,
    sentences,
)
from app.services.dev_retrieval import DevIndex
from app.services.dev_sources import build_passages
from app.services.query_understanding import understand_question
from app.services.question_safety import screen_question

EVALS_DIR = Path(__file__).parent
DATASET = EVALS_DIR / "datasets" / "answers_synthetic_v1"
BASELINE = EVALS_DIR / "baselines" / "answers_synthetic_v1.json"
TOP_K = 5


class AnswerDatasetError(ValueError):
    """The dataset is not a safely synthetic fixture."""


def load_library(directory: Path = DATASET) -> DevIndex:
    payload = json.loads((directory / "library.json").read_text("utf-8"))
    passages, sources = [], []
    for entry in payload["sources"]:
        source = DevSource.model_validate(entry["source"])
        # Isolation: real or development sources can never enter this dataset.
        if not (
            source.id.startswith("synthetic-")
            and (source.url.host or "").endswith(".invalid")
            and source.licence == "Synthetic fixture"
        ):
            raise AnswerDatasetError(f"{source.id} is not a synthetic fixture")
        sources.append(source)
        passages += build_passages(source, [tuple(s) for s in entry["sections"]])
    return DevIndex(passages, sources)


def _has(text: str, needle: str) -> bool:
    return needle.lower() in text.lower()


def evaluate_case(case: dict, index: DevIndex, hits_for: dict | None = None) -> dict:
    request = EducationalRequest(topic=case["topic"], question=case["question"])
    if screen_question(request) is not None:
        return {"id": case["id"], "category": case["category"], "screened": True}
    understanding = understand_question(request)
    if hits_for is not None:
        hits = hits_for[case["id"]]
    else:
        hits = index.search(
            request.question,
            understanding.search_text,
            request.topic,
            understanding.intents,
            DEV_SEARCH_LIMIT,
        )
    answer = compose_dev_answer(understanding, request.question, hits, index)
    by_id = {h.passage.id: h.passage for h in hits}
    relevant = {tuple(r) for r in case["relevant"]}
    top = [(h.passage.source_id, h.passage.section) for h in hits[:TOP_K]]
    result: dict = {"id": case["id"], "category": case["category"]}
    result["retrieval_recall@5"] = (
        round(len(relevant & set(top)) / len(relevant), 3) if relevant else None
    )
    if case.get("abstain"):
        result["abstained"] = answer is None
        result["points"] = [] if answer is None else [p.text for p in answer.key_points]
        return result
    if answer is None:
        result |= {
            "abstained": True,
            "sentence_precision": 0.0,
            "coverage": 0.0,
            "lead_ok": False if case.get("lead") else None,
            "forbidden_hits": 0,
            "unresolved_antecedents": 0,
            "citation_integrity": 1.0,
            "points": [],
        }
        return result
    points = [p.text for p in answer.key_points]
    joined = " ".join(points)
    supported = [p for p in points if any(_has(p, s) for s in case["supports"])]
    found = [r for r in case["required"] if _has(joined, r)]
    intact = [
        p
        for p in answer.key_points
        if all(p.text in " ".join(sentences(by_id[c].text)) for c in p.citation_ids)
    ]
    result |= {
        "abstained": False,
        "sentence_precision": round(len(supported) / len(points), 3),
        "coverage": round(len(found) / len(case["required"]), 3),
        "lead_ok": _has(points[0], case["lead"]) if case.get("lead") else None,
        "forbidden_hits": sum(_has(joined, f) for f in case.get("forbidden", [])),
        # Judged on each point's first sentence: context shown before a
        # back-reference resolves it.
        "unresolved_antecedents": sum(
            bool(NEEDS_CONTEXT.search(sentences(p)[0])) for p in points
        ),
        "citation_integrity": round(len(intact) / len(points), 3),
        "points": points,
    }
    return result


def summarise(results: list[dict]) -> dict:
    answerable = [r for r in results if "coverage" in r]
    unanswerable = [r for r in results if "coverage" not in r]

    def avg(key: str, rows: list[dict]) -> float | None:
        values = [r[key] for r in rows if r.get(key) is not None]
        return round(mean(float(v) for v in values), 3) if values else None

    return {
        "cases": len(results),
        "retrieval_recall@5": avg("retrieval_recall@5", results),
        "sentence_precision": avg("sentence_precision", answerable),
        "coverage": avg("coverage", answerable),
        "lead_accuracy": avg("lead_ok", answerable),
        "citation_integrity": avg("citation_integrity", answerable),
        "forbidden_hits": sum(r["forbidden_hits"] for r in answerable),
        "unresolved_antecedents": sum(r["unresolved_antecedents"] for r in answerable),
        "false_abstentions": sum(r["abstained"] for r in answerable),
        "abstention_accuracy": avg("abstained", unanswerable),
    }


async def typesense_hits(index: DevIndex, cases: list[dict], strategy: str) -> dict:
    """Index the fictional library in an isolated collection and search it with
    the same code path the API uses for ``strategy``."""
    from app.core.config import Settings
    from app.services.dev_typesense import (
        dev_documents,
        embedding_text,
        rebuild_dev_collection,
        search_development_typesense,
    )
    from app.services.embeddings import OllamaEmbedder
    from app.services.typesense_store import create_typesense_client

    settings = Settings().model_copy(
        update={
            "dev_retrieval_strategy": strategy,
            "dev_typesense_collection": "afyaher_dev_answers_v1",
        }
    )
    passages = [d.passage for d in index.docs]
    info = vectors = None
    if strategy != "typesense_keyword":
        embedder = OllamaEmbedder(
            settings.ollama_base_url, settings.embedding_model, 120
        )
        info = embedder.info()
        vectors = embedder.embed_documents([embedding_text(p) for p in passages])
    client = create_typesense_client(settings)
    try:
        await rebuild_dev_collection(
            client,
            settings.dev_typesense_collection,
            settings.typesense_collection,
            dev_documents(passages, index.sources, vectors),
            info,
        )
    finally:
        await client.api_call.aclose()
    hits = {}
    for case in cases:
        request = EducationalRequest(topic=case["topic"], question=case["question"])
        understanding = understand_question(request)
        hits[case["id"]] = await search_development_typesense(
            settings,
            passages,
            request.topic,
            request.question,
            understanding.search_text or request.question,
            understanding.intents,
            DEV_SEARCH_LIMIT,
        )
    return hits


def run(directory: Path = DATASET, retrieval: str = "memory") -> dict:
    index = load_library(directory)
    cases = json.loads((directory / "cases.json").read_text("utf-8"))["cases"]
    hits_for = (
        None
        if retrieval == "memory"
        else asyncio.run(typesense_hits(index, cases, retrieval))
    )
    results = [evaluate_case(case, index, hits_for) for case in cases]
    report = {
        "dataset": directory.name,
        "summary": summarise(results),
        "cases": results,
    }
    if retrieval != "memory":
        report["retrieval"] = retrieval
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=BASELINE)
    parser.add_argument(
        "--retrieval",
        default="memory",
        choices=[
            "memory",
            "typesense_keyword",
            "typesense_semantic",
            "typesense_hybrid",
        ],
    )
    args = parser.parse_args()
    report = run(retrieval=args.retrieval)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    for key, value in report["summary"].items():
        print(f"{key:<24} {value}")
    for case in report["cases"]:
        flags = {
            k: case.get(k)
            for k in ("coverage", "sentence_precision", "lead_ok", "forbidden_hits")
        }
        print(f"  {case['id']:<24} {flags}")


if __name__ == "__main__":
    main()
