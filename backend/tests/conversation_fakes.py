"""Test doubles for the conversation layer. Never imported by the running app.

``MockEvidenceService`` returns fixed fiction so routing, channel and failure
tests do not depend on any evidence library. It holds no health information.
"""

import asyncio

from app.schemas.conversation import ConversationCitation, EvidenceLabel
from app.schemas.educational import Topic
from app.services.conversation.evidence import (
    EvidenceResult,
    EvidenceStatus,
    EvidenceUnavailable,
)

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
