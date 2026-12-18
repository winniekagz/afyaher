"""Evidence boundary for the conversation layer.

The router depends only on ``EvidenceService``. The running app always uses
``AfyaHerEvidenceService``, the adapter to the shared AfyaHer evidence engine
(``app.services.questions.answer_question``), the same path behind
``POST /api/v1/questions``. It adds no knowledge of its own: it maps the
engine's outcome and labels it by grounding, and the router's channel policy
decides what each channel may show. Test doubles live in
``tests/conversation_fakes.py`` and are never used at runtime. See
docs/engineering/CONVERSATION_EXPERIMENT.md (milestone 9).
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from app.core.config import Settings
from app.schemas.conversation import ConversationCitation, EvidenceLabel
from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import (
    AnswerGrounding,
    AnswerResponse,
    QuestionStatus,
)
from app.services.questions import answer_question


class EvidenceStatus(StrEnum):
    ANSWERED = "answered"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True)
class EvidenceResult:
    status: EvidenceStatus
    label: EvidenceLabel
    text: str = ""
    citations: list[ConversationCitation] = field(default_factory=list)


class EvidenceUnavailable(Exception):
    """The evidence service failed; the router answers with a safe limitation."""


class EvidenceService(Protocol):
    async def answer(self, topic: Topic, question: str) -> EvidenceResult: ...


# Room left for the router's footer inside the 1600-character channel limit.
REPLY_TEXT_BUDGET = 1500
MAX_REPLY_CITATIONS = 5
# Chat replies stay short: the engine's two best sentences. Sources remain one
# tap away; the full answer is still on the /questions page.
MAX_REPLY_POINTS = 2

_LABEL_FOR_GROUNDING = {
    AnswerGrounding.DEVELOPMENT_UNREVIEWED: EvidenceLabel.DEVELOPMENT_UNREVIEWED,
    AnswerGrounding.EXTRACTIVE_VERIFIED: EvidenceLabel.APPROVED,
}


def reply_from_answer(answer: AnswerResponse) -> EvidenceResult:
    """Render an engine answer as reply text with numbered references.

    At most ``MAX_REPLY_POINTS`` whole key points are kept, in the engine's
    order, stopping early when the next one
    would exceed the text budget or the citation limit. A point is never cut,
    so no claim is shown partially. Citations are only those the kept points use.
    """
    by_id = {c.id: c for c in answer.citations}
    numbers: dict[str, int] = {}
    paragraphs: list[str] = []
    for point in answer.key_points[:MAX_REPLY_POINTS]:
        new = [cid for cid in point.citation_ids if cid not in numbers]
        if len(numbers) + len(new) > MAX_REPLY_CITATIONS:
            break
        trial = dict(numbers)
        for cid in new:
            trial[cid] = len(trial) + 1
        refs = "".join(f"[{trial[cid]}]" for cid in point.citation_ids)
        paragraph = f"{point.text} {refs}"
        if len("\n\n".join([*paragraphs, paragraph])) > REPLY_TEXT_BUDGET:
            break
        numbers = trial
        paragraphs.append(paragraph)
    if not paragraphs:
        return EvidenceResult(EvidenceStatus.INSUFFICIENT, EvidenceLabel.NONE)
    citations = [
        ConversationCitation(id=cid, title=by_id[cid].title, url=str(by_id[cid].url))
        for cid in numbers  # insertion order matches the reference numbers
    ]
    return EvidenceResult(
        status=EvidenceStatus.ANSWERED,
        label=_LABEL_FOR_GROUNDING[answer.grounding],
        text="\n\n".join(paragraphs),
        citations=citations,
    )


class AfyaHerEvidenceService:
    """Adapter to the shared evidence engine; holds no state and no text."""

    def __init__(self, settings: Settings):
        self.settings = settings

    async def answer(self, topic: Topic, question: str) -> EvidenceResult:
        result = await answer_question(
            EducationalRequest(topic=topic, question=question), self.settings
        )
        if isinstance(result, AnswerResponse):
            return reply_from_answer(result)
        if result.status is QuestionStatus.SERVICE_UNAVAILABLE:
            raise EvidenceUnavailable(result.reason.value)
        # Every other abstention (no evidence, verification unavailable, or a
        # screen outcome the router already handled) means "not enough evidence".
        return EvidenceResult(EvidenceStatus.INSUFFICIENT, EvidenceLabel.NONE)
