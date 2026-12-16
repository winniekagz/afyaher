"""Evidence boundary for the conversation layer.

The router depends only on ``EvidenceService``. Today the only implementation is
``MockEvidenceService``: deliberately fictional text, so integration tests and a
sandbox can exercise the full path without any medical content. It is not a second
knowledge base and must never hold real health information.

Replacing it with the AfyaHer evidence engine (``app.services.questions``) needs an
owner decision first; see docs/engineering/CONVERSATION_EXPERIMENT.md.
"""

import asyncio
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from app.schemas.conversation import ConversationCitation, EvidenceLabel
from app.schemas.educational import Topic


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


MOCK_CITATION = ConversationCitation(
    id="mock-001",
    title="Fictional test source (not medical information)",
    url="https://example.invalid/mock-001",
)


class MockEvidenceService:
    """Returns fixed fiction; never reads or stores the question beyond the call.

    ``fail`` and ``delay_seconds`` let tests and the sandbox simulate an outage or a
    slow engine. Questions containing "zzz" get the insufficient-evidence outcome so
    that path can be exercised over a real channel.
    """

    def __init__(self, delay_seconds: float = 0.0, fail: bool = False):
        self.delay_seconds = delay_seconds
        self.fail = fail

    async def answer(self, topic: Topic, question: str) -> EvidenceResult:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        if self.fail:
            raise EvidenceUnavailable("mock failure")
        if "zzz" in question.casefold():
            return EvidenceResult(EvidenceStatus.INSUFFICIENT, EvidenceLabel.NONE)
        return EvidenceResult(
            status=EvidenceStatus.ANSWERED,
            label=EvidenceLabel.FICTIONAL_MOCK,
            text=(
                "[TEST REPLY - FICTIONAL] This is a placeholder answer from the mock "
                f"evidence service for the topic '{topic.value}'. It contains no "
                "medical information."
            ),
            citations=[MOCK_CITATION],
        )
