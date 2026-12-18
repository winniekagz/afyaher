"""Channel-independent conversation contract (experimental, disabled by default).

Web, a future mobile app and WhatsApp all send a ``ConversationRequest`` to the same
router and receive a ``ConversationReply``. Channel adapters translate to and from
their own wire formats (JSON, Twilio form posts and TwiML); they hold no logic.

Privacy: ``conversation_id`` is opaque. For WhatsApp it is an HMAC of the sender,
never the phone number. Replies never echo the user's message.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.schemas.educational import Topic


class Channel(StrEnum):
    WEB = "web"
    MOBILE = "mobile"
    WHATSAPP = "whatsapp"


class IntentName(StrEnum):
    GREETING = "greeting"
    HELP = "help"
    MENU = "menu"
    SELECT_TOPIC = "select_topic"
    ASK_QUESTION = "ask_question"
    GOODBYE = "goodbye"
    FALLBACK = "fallback"


class ReplyKind(StrEnum):
    GREETING = "greeting"
    HELP = "help"
    MENU = "menu"
    TOPIC_SELECTED = "topic_selected"
    ANSWER = "answer"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    URGENT = "urgent"
    OUT_OF_SCOPE = "out_of_scope"
    CLARIFICATION = "clarification"
    GOODBYE = "goodbye"
    DUPLICATE = "duplicate"
    UNAVAILABLE = "unavailable"


class EvidenceLabel(StrEnum):
    """Where an answer's text came from. Only ``approved`` is clinical content."""

    NONE = "none"  # fixed product copy, no evidence used
    FICTIONAL_MOCK = "fictional_mock"  # integration-test fiction, not medical
    DEVELOPMENT_UNREVIEWED = "development_unreviewed"
    APPROVED = "approved"


Identifier = Annotated[
    str,
    StringConstraints(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
]


class ConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Channel
    conversation_id: Identifier
    message_id: Identifier
    text: str = Field(max_length=2000)
    # Client-held context (ADR-06): web and app send the topic they last saw, so
    # a server restart or expiry does not lose it. WhatsApp cannot; it relies on
    # the short-lived server state. Never message text.
    topic: Topic | None = None

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("empty message")
        return value


class ConversationCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    url: str


class ConversationReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    kind: ReplyKind
    # 1600 characters is the WhatsApp-via-Twilio body limit; other channels share it
    # so every channel can show the same reply.
    text: str = Field(max_length=1600)
    quick_replies: list[str] = Field(default_factory=list, max_length=4)
    topic: Topic | None = None
    evidence: EvidenceLabel = EvidenceLabel.NONE
    citations: list[ConversationCitation] = Field(default_factory=list, max_length=5)
