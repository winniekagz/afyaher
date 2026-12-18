"""The conversation router on the shared AfyaHer evidence engine (milestone 9).

Every library here is fictional text in a temporary folder (the same fixture as
the /questions tests); the real local library in backend/.local/ is never read.
"""

import asyncio

import pytest

from app.core.config import Settings
from app.schemas.conversation import (
    Channel,
    ConversationRequest,
    EvidenceLabel,
    ReplyKind,
)
from app.schemas.educational import Topic
from app.schemas.knowledge import ClinicalReviewStatus
from app.schemas.questions import (
    AnswerCitation,
    AnswerGrounding,
    AnswerKeyPoint,
    AnswerReason,
    AnswerResponse,
)
from app.services import questions
from app.services.conversation.evidence import (
    MAX_REPLY_CITATIONS,
    MAX_REPLY_POINTS,
    REPLY_TEXT_BUDGET,
    AfyaHerEvidenceService,
    EvidenceStatus,
    EvidenceUnavailable,
    reply_from_answer,
)
from app.services.conversation.factory import build_conversation_router
from app.services.conversation.router import ConversationRouter
from app.services.conversation.state import ConversationStore
from tests.test_dev_questions_api import write_library

CID = "conversation-0001"


@pytest.fixture(autouse=True)
def fresh_cache():
    questions._dev_cache.clear()
    yield
    questions._dev_cache.clear()


def settings_for(library, enabled=True, **extra):
    return Settings(
        _env_file=None,
        dev_evidence_enabled=enabled,
        dev_passages_path=library,
        **extra,
    )


def turn(router, channel, text, number):
    return asyncio.run(
        router.handle(
            ConversationRequest(
                channel=channel,
                conversation_id=CID,
                message_id=f"message-{number:04d}",
                text=text,
            )
        )
    )


def router_for(settings):
    return ConversationRouter(
        store=ConversationStore(),
        evidence=AfyaHerEvidenceService(settings),
        evidence_timeout_seconds=5,
    )


def test_running_app_always_uses_the_shared_engine():
    router = build_conversation_router(
        Settings(_env_file=None, conversation_enabled=True)
    )
    assert isinstance(router.evidence, AfyaHerEvidenceService)


def test_no_fiction_in_the_running_app():
    import app.services.conversation.evidence as runtime

    assert not hasattr(runtime, "MockEvidenceService")


def test_web_gets_cited_development_answer_from_shared_engine(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    router = router_for(settings_for(library))
    turn(router, Channel.WEB, "PCOS", 1)
    reply = turn(router, Channel.WEB, "What causes PCOS?", 2)
    assert reply.kind is ReplyKind.ANSWER
    assert reply.evidence is EvidenceLabel.DEVELOPMENT_UNREVIEWED
    assert "harbour winds" in reply.text
    assert "[1]" in reply.text
    assert reply.citations and reply.citations[0].url == "https://example.invalid/pcos"


def test_same_answer_as_questions_endpoint(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    settings = settings_for(library)
    direct = asyncio.run(
        questions.answer_question(
            questions.EducationalRequest(
                topic=Topic.PCOS, question="What causes PCOS?"
            ),
            settings,
        )
    )
    reply = asyncio.run(
        AfyaHerEvidenceService(settings).answer(Topic.PCOS, "What causes PCOS?")
    )
    assert reply.status is EvidenceStatus.ANSWERED
    for point in direct.key_points:
        assert point.text in reply.text


def test_whatsapp_never_shows_development_answer(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    router = router_for(settings_for(library))
    turn(router, Channel.WHATSAPP, "PCOS", 1)
    reply = turn(router, Channel.WHATSAPP, "What causes PCOS?", 2)
    assert reply.kind is ReplyKind.INSUFFICIENT_EVIDENCE
    assert reply.evidence is EvidenceLabel.NONE
    assert "harbour" not in reply.text
    assert reply.citations == []


def test_no_development_flag_abstains(tmp_path):
    router = router_for(settings_for(tmp_path / "missing.json", enabled=False))
    turn(router, Channel.WEB, "PCOS", 1)
    reply = turn(router, Channel.WEB, "What causes PCOS?", 2)
    assert reply.kind is ReplyKind.INSUFFICIENT_EVIDENCE


def test_missing_library_is_a_safe_limitation(tmp_path):
    router = router_for(settings_for(tmp_path / "missing.json"))
    turn(router, Channel.WEB, "PCOS", 1)
    reply = turn(router, Channel.WEB, "What causes PCOS?", 2)
    assert reply.kind is ReplyKind.UNAVAILABLE


def test_service_unavailable_raises(tmp_path):
    service = AfyaHerEvidenceService(settings_for(tmp_path / "missing.json"))
    with pytest.raises(EvidenceUnavailable):
        asyncio.run(service.answer(Topic.PCOS, "What causes PCOS?"))


def test_urgent_wording_never_reaches_the_engine(tmp_path, monkeypatch):
    async def boom(*args, **kwargs):
        raise AssertionError("engine called")

    monkeypatch.setattr("app.services.conversation.evidence.answer_question", boom)
    router = router_for(settings_for(tmp_path / "dev.json"))
    turn(router, Channel.WEB, "PCOS", 1)
    reply = turn(router, Channel.WEB, "Sudden severe pelvic pain and vomiting", 2)
    assert reply.kind is ReplyKind.URGENT


def _citation(n):
    return AnswerCitation(
        id=f"passage-{n}",
        source_id="fictional-source",
        title=f"Fictional source {n}",
        publisher="Fictional Press",
        url=f"https://example.invalid/{n}",
        section="Section",
        review_status=ClinicalReviewStatus.NOT_REVIEWED,
        approved_at=None,
    )


def _answer(texts, ids):
    return AnswerResponse(
        reason=AnswerReason.DEVELOPMENT_EVIDENCE_UNREVIEWED,
        topic=Topic.PCOS,
        short_answer=texts[0],
        key_points=tuple(
            AnswerKeyPoint(text=t, citation_ids=(f"passage-{i}",))
            for t, i in zip(texts, ids, strict=True)
        ),
        citations=tuple(_citation(i) for i in dict.fromkeys(ids)),
        uncertainties=(),
        next_steps=(),
        suggested_clinician_questions=(),
        grounding=AnswerGrounding.DEVELOPMENT_UNREVIEWED,
    )


def test_long_answers_keep_whole_points_only():
    texts = [f"Fictional claim {n}. " + "x" * 600 for n in range(1, 5)]
    result = reply_from_answer(_answer(texts, [1, 2, 3, 4]))
    assert len(result.text) <= REPLY_TEXT_BUDGET
    assert result.text.count("Fictional claim") == 2
    assert texts[0] in result.text and texts[1] in result.text
    assert [c.id for c in result.citations] == ["passage-1", "passage-2"]


def test_chat_reply_keeps_two_points_and_numbers_sources_once():
    texts = [f"Fictional claim {n}." for n in range(1, 7)]
    same = reply_from_answer(_answer(texts, [1, 1, 2, 3, 4, 5]))
    assert same.text.count("Fictional claim") == MAX_REPLY_POINTS
    assert same.text.count("[1]") == 2
    assert [c.id for c in same.citations] == ["passage-1"]
    distinct = reply_from_answer(_answer(texts, [1, 2, 3, 4, 5, 6]))
    assert [c.id for c in distinct.citations] == ["passage-1", "passage-2"]
    assert "Fictional claim 3." not in distinct.text
    assert MAX_REPLY_POINTS <= MAX_REPLY_CITATIONS


def test_first_point_too_long_is_insufficient():
    result = reply_from_answer(_answer(["y" * 1500], [1]))
    assert result.status is EvidenceStatus.INSUFFICIENT
