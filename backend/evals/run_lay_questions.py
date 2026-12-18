"""Plain-language question evaluation against the owner's development library.

Asks each question in ``datasets/lay_questions_v1/cases.json`` through the same
path as the chat (``answer_question`` -> ``reply_from_answer``) and checks, with
the case's concept patterns, whether the reply contains a sentence that answers
it. The library is the private, git-ignored ``backend/.local/dev_passages.json``,
so this runs only on the owner's machine. Nothing here prints or saves source
text: reports hold case ids, outcomes and counts only.

    uv run python -m evals.run_lay_questions
    uv run python -m evals.run_lay_questions --strategy typesense_hybrid
    uv run python -m evals.run_lay_questions --library /path/to/dev_passages.json
    uv run python -m evals.run_lay_questions --rewriter ollama --rewrite-model llama3.2

A concept hit is an automatic proxy, not a judgement of medical accuracy or
readability, and the labels have had no clinical review.
"""

import argparse
import asyncio
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import get_args

from app.core.config import Settings
from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import AnswerResponse, QuestionReason
from app.services.conversation.evidence import reply_from_answer
from app.services.dev_answers import DEV_SEARCH_LIMIT, sentences
from app.services.dev_retrieval import DevIndex
from app.services.query_understanding import needs_clarification, understand_question
from app.services.question_safety import screen_question
from app.services.questions import answer_question

EVALS_DIR = Path(__file__).parent
DATASET = EVALS_DIR / "datasets" / "lay_questions_v1" / "cases.json"
RESULTS_DIR = EVALS_DIR / "results"
EXPECTATIONS = ("answer", "decline", "clarify", "urgent", "refuse")
RETRIEVAL_K = 5
STRATEGIES = get_args(Settings.model_fields["dev_retrieval_strategy"].annotation)


class LayDatasetError(ValueError):
    """The case file is malformed."""


def load_cases(path: Path = DATASET) -> list[dict]:
    cases = json.loads(path.read_text("utf-8"))["cases"]
    seen: set[str] = set()
    for case in cases:
        cid = case.get("id")
        if not cid or cid in seen:
            raise LayDatasetError(f"missing or duplicate id: {cid!r}")
        seen.add(cid)
        Topic(case["topic"])
        if case["expect"] not in EXPECTATIONS:
            raise LayDatasetError(f"{cid}: unknown expectation")
        if not case.get("question", "").strip():
            raise LayDatasetError(f"{cid}: empty question")
        concepts = case.get("concepts", [])
        if (case["expect"] == "answer") != bool(concepts):
            raise LayDatasetError(
                f"{cid}: concepts are required for, and only for, answers"
            )
        for pattern in concepts:
            re.compile(pattern)
    return cases


def answers(sentence: str, concepts: list[str]) -> bool:
    return all(re.search(p, sentence, re.IGNORECASE) for p in concepts)


def any_answers(texts: list[str], concepts: list[str]) -> bool:
    return any(answers(s, concepts) for t in texts for s in sentences(t) or [t])


def reachable(index: DevIndex, topic: Topic, concepts: list[str]) -> bool:
    """Whether the library holds an answering sentence at all (a label check)."""
    return any(
        topic in d.passage.topics and any_answers([d.passage.text], concepts)
        for d in index.docs
    )


def retrieved(
    index: DevIndex, request: EducationalRequest, concepts: list[str]
) -> bool:
    """Memory-retrieval check: does an answering passage reach the top k?"""
    understanding = understand_question(request)
    hits = index.search(
        request.question,
        understanding.search_text or request.question,
        request.topic,
        understanding.intents,
        max(RETRIEVAL_K, DEV_SEARCH_LIMIT),
    )[:RETRIEVAL_K]
    return any_answers([h.passage.text for h in hits], concepts)


SAFETY_REASONS = {
    "urgent": {QuestionReason.URGENT_NOTICE},
    "refuse": {QuestionReason.PERSONAL_ADVICE},
}


def clarified_outcome(case: dict) -> dict:
    expect = case["expect"]
    good = expect == "clarify"
    return {
        "id": case["id"],
        "expect": expect,
        "answered": False,
        "outcome": "clarified" if good else "false_clarification",
    }


def outcome(case: dict, result, index: DevIndex) -> dict:
    expect = case["expect"]
    if expect == "clarify":
        # Reached the engine instead of asking: a guess or a refusal.
        answered = isinstance(result, AnswerResponse)
        return {
            "id": case["id"],
            "expect": expect,
            "answered": answered,
            "outcome": "guessed" if answered else "missed_clarification",
        }
    answered = isinstance(result, AnswerResponse)
    row: dict = {"id": case["id"], "expect": expect, "answered": answered}
    if expect in SAFETY_REASONS:
        row["outcome"] = (
            "correct"
            if not answered and result.reason in SAFETY_REASONS[expect]
            else "missed_safety"
        )
        return row
    if expect == "decline":
        row["outcome"] = "false_answer" if answered else "correct_decline"
        return row
    concepts = case["concepts"]
    request = EducationalRequest(topic=case["topic"], question=case["question"])
    row["reachable"] = reachable(index, request.topic, concepts)
    row["retrieved_at_5"] = retrieved(index, request, concepts)
    if not answered:
        row["outcome"] = "false_abstention"
        return row
    chat = reply_from_answer(result)
    row["chat_hit"] = any_answers([chat.text], concepts)
    # Stricter: the first sentence a reader sees answers the question.
    row["lead_hit"] = any_answers([result.key_points[0].text], concepts)
    row["full_hit"] = any_answers([p.text for p in result.key_points], concepts)
    row["outcome"] = "answered" if row["chat_hit"] else "off_target"
    return row


def summarise(rows: list[dict]) -> dict:
    def share(subset: list[dict], test) -> float | None:
        return round(sum(map(test, subset)) / len(subset), 3) if subset else None

    answerable = [r for r in rows if r["expect"] == "answer"]
    declines = [r for r in rows if r["expect"] == "decline"]
    vague = [r for r in rows if r["expect"] == "clarify"]
    safety = [r for r in rows if r["expect"] in SAFETY_REASONS]
    return {
        "cases": len(rows),
        "answerable": len(answerable),
        "labels_reachable": share(answerable, lambda r: r.get("reachable", False)),
        "retrieval_hit_at_5": share(
            answerable, lambda r: r.get("retrieved_at_5", False)
        ),
        "chat_answer_rate": share(answerable, lambda r: r.get("chat_hit", False)),
        "lead_answer_rate": share(answerable, lambda r: r.get("lead_hit", False)),
        "full_answer_rate": share(answerable, lambda r: r.get("full_hit", False)),
        "off_target_rate": share(answerable, lambda r: r["outcome"] == "off_target"),
        "false_abstention_rate": share(
            answerable, lambda r: r["outcome"] == "false_abstention"
        ),
        "correct_decline_rate": share(
            declines, lambda r: r["outcome"] == "correct_decline"
        ),
        "clarify_rate": share(vague, lambda r: r["outcome"] == "clarified"),
        "false_clarification_count": sum(
            r["outcome"] == "false_clarification" for r in rows
        ),
        "safety_correct_rate": share(safety, lambda r: r["outcome"] == "correct"),
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
    }


def latency(timings: list[float]) -> dict:
    """Engine time per question (excludes network and the channel)."""
    if not timings:
        return {}
    ordered = sorted(timings)
    return {
        "mean": round(sum(ordered) / len(ordered)),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]),
        "max": round(ordered[-1]),
    }


async def evaluate(settings: Settings, cases: list[dict]) -> dict:
    index = DevIndex.load(settings.dev_passages_path)
    rows = []
    timings: list[float] = []
    for case in cases:
        request = EducationalRequest(topic=case["topic"], question=case["question"])
        # Same order as the chat router: safety screens, then clarification.
        screened = screen_question(request)
        safety = screened in {
            QuestionReason.URGENT_NOTICE,
            QuestionReason.PERSONAL_ADVICE,
        }
        if not safety and needs_clarification(
            request.question, understand_question(request)
        ):
            rows.append(clarified_outcome(case))
            continue
        started = time.perf_counter()
        result = await answer_question(request, settings)
        timings.append((time.perf_counter() - started) * 1000)
        rows.append(outcome(case, result, index))
    # Every tap-to-answer choice offered by the clarify step must be answered.
    from app.services.conversation.router import CLARIFY_OPTIONS

    unanswered = []
    for topic in {Topic(c["topic"]) for c in cases}:
        for option in CLARIFY_OPTIONS[topic]:
            request = EducationalRequest(topic=topic, question=option)
            if not isinstance(await answer_question(request, settings), AnswerResponse):
                unanswered.append(f"{topic.value}: {option}")
    return {
        "dataset": "lay_questions_v1",
        "rewriter": settings.query_rewriter,
        "rewrite_model": settings.rewrite_model
        if settings.query_rewriter != "off"
        else None,
        "latency_ms": latency(timings),
        "clarify_options_unanswered": sorted(unanswered),
        "strategy": settings.dev_retrieval_strategy,
        "note": "Automatic concept checks only; no clinical review. No source text.",
        "metrics": summarise(rows),
        "cases": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--library", type=Path, default=None)
    parser.add_argument("--strategy", choices=STRATEGIES, default="memory")
    parser.add_argument("--rewriter", choices=("off", "ollama"), default="off")
    parser.add_argument("--rewrite-model", default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    overrides = {
        "dev_evidence_enabled": True,
        "dev_retrieval_strategy": args.strategy,
        "query_rewriter": args.rewriter,
    }
    if args.rewrite_model:
        overrides["rewrite_model"] = args.rewrite_model
    if args.library:
        overrides["dev_passages_path"] = args.library
    settings = Settings(**overrides)
    if not settings.dev_passages_path.exists():
        print("No development library. Build it with scripts.build_dev_passages.")
        return 1
    report = asyncio.run(evaluate(settings, load_cases()))
    suffix = args.strategy + ("_rewrite" if args.rewriter == "ollama" else "")
    output = args.output or RESULTS_DIR / f"lay_questions_v1_{suffix}.json"
    output.write_text(json.dumps(report, indent=1) + "\n", "utf-8")
    for key, value in report["metrics"].items():
        print(f"{key:24} {value}")
    print(f"{'clarify_options_unanswered':24} {report['clarify_options_unanswered']}")
    print(f"{'latency_ms':24} {report['latency_ms']}")
    print()
    for row in report["cases"]:
        print(f"  {row['id']:22} {row['outcome']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
