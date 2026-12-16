"""Builds the single process-wide conversation router from settings."""

from app.core.config import Settings
from app.services.conversation.evidence import MockEvidenceService
from app.services.conversation.intents import (
    DialogflowRecognizer,
    IntentRecognizer,
    LocalIntentRecognizer,
)
from app.services.conversation.router import ConversationRouter
from app.services.conversation.state import ConversationStore


def build_conversation_router(settings: Settings) -> ConversationRouter | None:
    if not (settings.conversation_enabled or settings.whatsapp_enabled):
        return None
    recognizer: IntentRecognizer = LocalIntentRecognizer()
    if settings.intent_recognizer == "dialogflow":
        # Misconfiguration fails at startup rather than silently changing behaviour.
        recognizer = DialogflowRecognizer(
            project_id=settings.dialogflow_project_id,
            access_token=settings.dialogflow_access_token.get_secret_value(),
            timeout_seconds=settings.dialogflow_timeout_seconds,
        )
    return ConversationRouter(
        store=ConversationStore(ttl_seconds=settings.conversation_session_ttl_seconds),
        # Mock only: replacing it with the AfyaHer evidence engine needs approval.
        evidence=MockEvidenceService(),
        recognizer=recognizer,
        evidence_timeout_seconds=settings.conversation_evidence_timeout_seconds,
    )
