"""Flow 01 orchestration; no medical generation or provider fallback."""

import asyncio
from dataclasses import replace
from pathlib import Path

from app.core.config import Settings
from app.schemas.educational import EducationalRequest
from app.schemas.questions import (
    AnswerResponse,
    QuestionReason,
    QuestionResponse,
    QuestionStatus,
)
from app.schemas.retrieval import RetrievalStatus
from app.services.dev_answers import DEV_SEARCH_LIMIT, compose_dev_answer
from app.services.dev_retrieval import DevIndex, DevLibraryError
from app.services.dev_typesense import (
    DevCollectionError,
    search_development_typesense,
)
from app.services.embeddings import EmbeddingUnavailable
from app.services.knowledge import APPROVED_PASSAGES_FILE, SOURCES_DIR
from app.services.knowledge_search import (
    load_approved_material,
    search_approved_knowledge,
)
from app.services.query_rewriter import OllamaRewriter
from app.services.query_understanding import (
    MAX_SEARCH_TERMS,
    QuestionUnderstanding,
    understand_question,
)
from app.services.question_safety import URGENT_GUIDANCE, screen_question
from app.services.typesense_store import (
    InvalidIndexedPassage,
    TypesenseKnowledgeStore,
    TypesenseUnavailable,
    create_typesense_client,
)

_OUTCOMES = {
    QuestionReason.URGENT_NOTICE: (
        QuestionStatus.URGENT_GUIDANCE,
        URGENT_GUIDANCE,
        "This conservative notice is not a diagnosis or a complete emergency screen.",
    ),
    QuestionReason.PERSONAL_ADVICE: (
        QuestionStatus.OUT_OF_SCOPE,
        "AfyaHer cannot decide whether you need supplements, tests or treatment, "
        "or assess your personal symptoms or outcomes.",
        "Personal decisions require a qualified clinician; approved evidence "
        "and a clinical assessment are not available through this prototype.",
    ),
    QuestionReason.UNSUPPORTED_TOPIC: (
        QuestionStatus.OUT_OF_SCOPE,
        "This prototype covers general education about PCOS, ovarian cysts, "
        "ovarian torsion and uterine fibroids only.",
        "No answer has been generated. Rephrase as a general question naming "
        "a supported condition, or discuss the question with a clinician.",
    ),
    QuestionReason.TOPIC_MISMATCH: (
        QuestionStatus.CLARIFICATION_NEEDED,
        "Choose the condition your question is about and submit it again.",
        "The named condition differs from your selected topic. "
        "AfyaHer has not interpreted your symptoms.",
    ),
    QuestionReason.CLARIFY_TOPIC: (
        QuestionStatus.CLARIFICATION_NEEDED,
        "Please name PCOS, ovarian cysts, ovarian torsion or uterine fibroids "
        "in your question.",
        "Each submission is independent; earlier questions are not sent as context.",
    ),
    QuestionReason.NO_APPROVED_EVIDENCE: (
        QuestionStatus.INSUFFICIENT_EVIDENCE,
        "There is not enough approved evidence here to answer this question.",
        "No eligible supporting passages were available for this question. "
        "Source metadata and unreviewed examples cannot substitute for evidence.",
    ),
    QuestionReason.RETRIEVAL_UNAVAILABLE: (
        QuestionStatus.SERVICE_UNAVAILABLE,
        "The evidence service is temporarily unavailable. No answer was generated.",
        "Evidence could not be checked. AfyaHer will not use unverified "
        "sources or a model's general knowledge as a fallback.",
    ),
    QuestionReason.VERIFICATION_UNAVAILABLE: (
        QuestionStatus.INSUFFICIENT_EVIDENCE,
        "A supported answer cannot be verified yet.",
        "Retrieved candidates do not establish claim support. Medical generation "
        "and independent claim-level verification are not enabled. No passage "
        "has been presented as supporting an answer.",
    ),
}


def _outcome(request: EducationalRequest, reason: QuestionReason) -> QuestionResponse:
    status, short_answer, uncertainty = _OUTCOMES[reason]
    urgent = reason is QuestionReason.URGENT_NOTICE
    return QuestionResponse(
        status=status,
        reason=reason,
        topic=request.topic,
        short_answer=short_answer,
        uncertainties=[uncertainty],
        next_steps=(
            ["Seek emergency medical care now. Do not wait for an online response."]
            if urgent
            else [
                "Discuss personal health decisions with a qualified clinician.",
                "Inspect source review status or prepare appointment questions.",
            ]
        ),
        suggested_clinician_questions=(
            [] if urgent else ["Could you explain what information applies to me?"]
        ),
    )


_dev_cache: dict[tuple[Path, int], DevIndex] = {}


def _dev_index(path: Path) -> DevIndex:
    """Load once per file version; a rebuilt library is picked up on next use."""
    try:
        key = (path, path.stat().st_mtime_ns)
    except OSError as error:
        raise DevLibraryError("development library missing") from error
    if key not in _dev_cache:
        _dev_cache.clear()
        _dev_cache[key] = DevIndex.load(path)
    return _dev_cache[key]


async def _with_rewrite(
    understanding: QuestionUnderstanding,
    request: EducationalRequest,
    settings: Settings,
) -> QuestionUnderstanding:
    """Add local-model search terms (and a type when rules found none).

    Rule-based terms stay first; model terms are appended within the search
    term budget. Any failure or timeout leaves the understanding unchanged.
    """
    if settings.query_rewriter != "ollama":
        return understanding
    try:
        rewriter = OllamaRewriter(
            settings.ollama_base_url,
            settings.rewrite_model,
            settings.rewrite_timeout_seconds,
        )
        async with asyncio.timeout(settings.rewrite_timeout_seconds + 1):
            rewrite = await asyncio.to_thread(
                rewriter.rewrite, request.question, request.topic
            )
    except (ValueError, TimeoutError):
        return understanding
    if rewrite is None:
        return understanding
    words = understanding.search_text.split()
    for term in rewrite.terms:
        for word in term.split():
            if word not in words and len(words) < 2 * MAX_SEARCH_TERMS:
                words.append(word)
    intents = understanding.intents
    if not intents and rewrite.intent is not None:
        intents = (rewrite.intent,)
    return replace(understanding, search_text=" ".join(words), intents=intents)


async def _dev_answer(
    request: EducationalRequest, settings: Settings
) -> AnswerResponse | QuestionResponse:
    """ADR-01 private development path: exact sentences, never reviewed.

    Retrieval follows ``dev_retrieval_strategy`` (ADR-03). Any failure of the
    experimental services fails closed; there is no silent fallback."""
    try:
        index = _dev_index(settings.dev_passages_path)
    except DevLibraryError:
        return _outcome(request, QuestionReason.RETRIEVAL_UNAVAILABLE)
    understanding = await _with_rewrite(understand_question(request), request, settings)
    search_text = understanding.search_text or request.question
    if settings.dev_retrieval_strategy == "memory":
        hits = index.search(
            request.question,
            search_text,
            request.topic,
            understanding.intents,
            DEV_SEARCH_LIMIT,
        )
    else:
        try:
            async with asyncio.timeout(settings.ollama_timeout_seconds + 4):
                hits = await search_development_typesense(
                    settings,
                    [d.passage for d in index.docs],
                    request.topic,
                    request.question,
                    search_text,
                    understanding.intents,
                    DEV_SEARCH_LIMIT,
                )
        except (
            TypesenseUnavailable,
            EmbeddingUnavailable,
            DevCollectionError,
            TimeoutError,
        ):
            return _outcome(request, QuestionReason.RETRIEVAL_UNAVAILABLE)
    answer = compose_dev_answer(understanding, request.question, hits, index)
    return answer or _outcome(request, QuestionReason.NO_APPROVED_EVIDENCE)


async def answer_question(
    request: EducationalRequest, settings: Settings
) -> AnswerResponse | QuestionResponse:
    reason = screen_question(request)
    if reason is not None:
        return _outcome(request, reason)

    client = None
    try:
        # No connection or key is needed to establish that the corpus is empty.
        sources, approved = load_approved_material(SOURCES_DIR, APPROVED_PASSAGES_FILE)
        if not any(p.topic is request.topic for p in approved.values()):
            if settings.dev_evidence_enabled:
                return await _dev_answer(request, settings)
            return _outcome(request, QuestionReason.NO_APPROVED_EVIDENCE)
        async with asyncio.timeout(4):
            client = create_typesense_client(settings)
            store = TypesenseKnowledgeStore(client, settings.typesense_collection)
            # Search with content words, not question framing: measured on the
            # synthetic set (evals/results/query_grid_synthetic_v1.json), raw
            # questions let Typesense keep only "how"/"what" after token dropping.
            search_text = understand_question(request).search_text or request.question
            retrieved = await search_approved_knowledge(
                search_text, request.topic, sources, approved, store, 5
            )
        if retrieved.status is RetrievalStatus.NO_MATCHING_EVIDENCE:
            return _outcome(request, QuestionReason.NO_APPROVED_EVIDENCE)
        if retrieved.status is not RetrievalStatus.CANDIDATES_FOUND:
            return _outcome(request, QuestionReason.RETRIEVAL_UNAVAILABLE)
        # Fail closed even for valid IDs: no claim-level verifier exists. Do not
        # call the synthetic-only research helper, an LLM or a second retriever.
        return _outcome(request, QuestionReason.VERIFICATION_UNAVAILABLE)
    except (
        TypesenseUnavailable,
        InvalidIndexedPassage,
        OSError,
        ValueError,
        TimeoutError,
    ):
        return _outcome(request, QuestionReason.RETRIEVAL_UNAVAILABLE)
    finally:
        if client is not None:
            try:
                async with asyncio.timeout(1):
                    await client.api_call.aclose()
            except (OSError, RuntimeError, TimeoutError):
                # A cleanup failure cannot leak credentials or replace an
                # already established safe outcome with a raw exception.
                pass
