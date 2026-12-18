"""Explain one development answer: retrieval, sentence scores, rejections.

Local diagnostics only (ADR-01). Prints to the terminal and writes nothing:
no question, trace or answer is stored. Use synthetic questions.

    uv run --frozen python -m scripts.trace_dev_answer pcos "How is PCOS treated?"
"""

import sys
from collections import Counter

from app.schemas.educational import EducationalRequest
from app.services.dev_answers import (
    DEV_SEARCH_LIMIT,
    compose_dev_answer,
    trace_sentences,
)
from app.services.dev_retrieval import DevIndex
from app.services.dev_sources import DEV_PASSAGES_FILE
from app.services.query_understanding import understand_question


def main(topic: str, question: str, top: int = 12) -> None:
    index = DevIndex.load(DEV_PASSAGES_FILE)
    request = EducationalRequest(topic=topic, question=question)
    understanding = understand_question(request)
    print(f"intents: {[i.value for i in understanding.intents]}")
    print(f"search text: {understanding.search_text}\n")
    hits = index.search(
        question,
        understanding.search_text,
        request.topic,
        understanding.intents,
        DEV_SEARCH_LIMIT,
    )
    print("RETRIEVAL (top 10 passages)")
    for rank, hit in enumerate(hits[:10]):
        source = index.sources[hit.passage.source_id]
        print(
            f"  {rank:>2} {hit.score:6.2f} {'S' if hit.section_match else ' '} "
            f"{source.audience.value:<9} {hit.passage.id}  [{hit.passage.section}]"
        )
    traces = trace_sentences(understanding, question, hits, index)
    print(f"\nREJECTED: {dict(Counter(t.rejected for t in traces if t.rejected))}")
    kept = sorted(
        (t for t in traces if t.rejected is None), key=lambda t: (-t.score, t.rank)
    )
    print(f"\nTOP {top} OF {len(kept)} CANDIDATE SENTENCES")
    for t in kept[:top]:
        parts = " ".join(f"{k}={v:+g}" for k, v in t.parts)
        print(f"  {t.score:5.2f} r{t.rank:<2} {t.text[:110]}\n         {parts}")
    answer = compose_dev_answer(understanding, question, hits, index)
    print("\nANSWER")
    if answer is None:
        print("  (insufficient evidence)")
        return
    for point in answer.key_points:
        print(f"  - {point.text[:160]}  <{point.citation_ids[0]}>")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
