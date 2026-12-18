"""One conversation router for every channel.

Order for each message (cheapest and safest first):
1. duplicate delivery check (message id already processed -> no reply);
2. urgent-wording screen, before any third-party intent service sees the text;
3. intent recognition (local rules, or Dialogflow with local fallback);
4. guided flows (greeting, help, menu, topic choice) answered with fixed copy;
5. open questions: the existing AfyaHer question screen, then the evidence service
   with a timeout, then the channel's evidence policy.

Nothing here stores or logs message text. Logs carry only channel, intent and reply
kind. All copy is provisional and needs clinical and product review.
"""

import asyncio
import logging

from pydantic import ValidationError

from app.schemas.conversation import (
    Channel,
    ConversationReply,
    ConversationRequest,
    EvidenceLabel,
    IntentName,
    ReplyKind,
)
from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import QuestionReason
from app.services.conversation.evidence import (
    EvidenceService,
    EvidenceStatus,
)
from app.services.conversation.intents import (
    MENU_TOPICS,
    Intent,
    IntentRecognizer,
    LocalIntentRecognizer,
)
from app.services.conversation.state import ConversationStore, Step
from app.services.query_understanding import (
    EMOTION,
    needs_clarification,
    understand_question,
)
from app.services.question_safety import (
    URGENT_GUIDANCE,
    is_self_assessment,
    is_urgent,
    screen_question,
)

logger = logging.getLogger("afyaher.conversation")

TOPIC_NAMES = {
    Topic.PCOS: "PCOS",
    Topic.OVARIAN_CYSTS: "Ovarian cysts",
    Topic.OVARIAN_TORSION: "Ovarian torsion",
    Topic.UTERINE_FIBROIDS: "Uterine fibroids",
}
MENU_REPLIES = [TOPIC_NAMES[topic] for topic in MENU_TOPICS]
MENU_TEXT = "Choose a topic:\n" + "\n".join(
    f"{number}. {name}" for number, name in enumerate(MENU_REPLIES, start=1)
)
SAFETY_LINE = (
    "If you have sudden severe pain or very heavy bleeding, seek urgent medical "
    "care now."
)
LIMITS = (
    "I share general education for adults. I can't diagnose, check symptoms or "
    "give personal treatment advice."
)
WELCOME = f"Hello, this is AfyaHer, a private test service. {LIMITS} {SAFETY_LINE}"
HELP = (
    f"{LIMITS}\n\nPick a topic, then ask a general question about it, for example "
    "'What is it?' or 'How is it treated?'. Reply MENU to change topic. "
    f"{SAFETY_LINE}"
)
ANSWER_FOOTER = "Education only, not medical advice."

# Tap-to-answer choices for an open question ("Is it bad?", "I was just
# diagnosed"). Each must be answered by the library: the clarify-option check in
# evals/run_lay_questions.py fails any choice that gets no answer.
CLARIFY_OPTIONS: dict[Topic, list[str]] = {
    Topic.PCOS: [
        "What is PCOS?",
        "What are the signs?",
        "How is it treated?",
        "Does PCOS affect fertility?",
    ],
    Topic.OVARIAN_CYSTS: [
        "What is an ovarian cyst?",
        "Are cysts cancer?",
        "Do cysts go away?",
        "How are cysts treated?",
    ],
    # "Is it an emergency?" and fertility after torsion are not yet answered
    # well by the library (17 Dec 2026 evaluation), so they are not offered.
    Topic.OVARIAN_TORSION: [
        "What is ovarian torsion?",
        "How is it treated?",
        "Can it happen again?",
        "How is it diagnosed?",
    ],
    Topic.UTERINE_FIBROIDS: [
        "What are fibroids?",
        "What are the signs?",
        "How are they treated?",
        "Can I get pregnant?",
    ],
}

# Evidence that each channel may show. WhatsApp never shows unreviewed material.
CHANNEL_EVIDENCE: dict[Channel, frozenset[EvidenceLabel]] = {
    Channel.WEB: frozenset(
        {
            EvidenceLabel.FICTIONAL_MOCK,
            EvidenceLabel.DEVELOPMENT_UNREVIEWED,
            EvidenceLabel.APPROVED,
        }
    ),
    Channel.MOBILE: frozenset(
        {
            EvidenceLabel.FICTIONAL_MOCK,
            EvidenceLabel.DEVELOPMENT_UNREVIEWED,
            EvidenceLabel.APPROVED,
        }
    ),
    Channel.WHATSAPP: frozenset({EvidenceLabel.FICTIONAL_MOCK, EvidenceLabel.APPROVED}),
}


class ConversationRouter:
    def __init__(
        self,
        store: ConversationStore,
        evidence: EvidenceService,
        recognizer: IntentRecognizer | None = None,
        evidence_timeout_seconds: float = 8.0,
        intent_timeout_seconds: float = 4.0,
    ):
        self.store = store
        self.evidence = evidence
        self.recognizer = recognizer or LocalIntentRecognizer()
        self.local = LocalIntentRecognizer()
        self.evidence_timeout_seconds = evidence_timeout_seconds
        self.intent_timeout_seconds = intent_timeout_seconds

    async def handle(self, request: ConversationRequest) -> ConversationReply:
        reply, intent = await self._handle(request)
        logger.info(
            "conversation_reply",
            extra={
                "channel": request.channel.value,
                "intent": intent.value if intent else None,
                "reply_kind": reply.kind.value,
            },
        )
        return reply

    async def _handle(
        self, request: ConversationRequest
    ) -> tuple[ConversationReply, IntentName | None]:
        cid = request.conversation_id
        if not self.store.claim(cid, request.message_id):
            return self._reply(cid, ReplyKind.DUPLICATE, ""), None
        state = self.store.get(cid)
        if state.topic is None and request.topic is not None:
            state.topic = request.topic
            state.step = Step.AWAITING_QUESTION

        if is_urgent(request.text):
            self.store.save(cid, state)
            return self._reply(cid, ReplyKind.URGENT, URGENT_GUIDANCE), None

        if is_self_assessment(request.text):
            self.store.save(cid, state)
            return self._personal_refusal(cid, state.topic), None

        intent = await self._recognize(request.text, state.step, cid)
        name = intent.name
        if name == IntentName.GREETING:
            state.step = Step.AWAITING_TOPIC
            reply = self._reply(
                cid, ReplyKind.GREETING, f"{WELCOME}\n\n{MENU_TEXT}", MENU_REPLIES
            )
        elif name == IntentName.HELP:
            reply = self._reply(cid, ReplyKind.HELP, HELP, ["Menu"], state.topic)
        elif name == IntentName.MENU:
            state.step = Step.AWAITING_TOPIC
            state.topic = None
            reply = self._reply(cid, ReplyKind.MENU, MENU_TEXT, MENU_REPLIES)
        elif name == IntentName.SELECT_TOPIC and intent.topic:
            state.topic = intent.topic
            state.step = Step.AWAITING_QUESTION
            reply = self._reply(
                cid,
                ReplyKind.TOPIC_SELECTED,
                f"You chose {TOPIC_NAMES[intent.topic]}. Ask a general question "
                "about it. Reply MENU to change topic.",
                ["What is it?", "Menu"],
                intent.topic,
            )
        elif name == IntentName.GOODBYE:
            self.store.forget(cid)
            # Keep the duplicate record so a retried goodbye is not re-processed.
            self.store.claim(cid, request.message_id)
            return (
                self._reply(
                    cid,
                    ReplyKind.GOODBYE,
                    f"Goodbye. Nothing from this chat is saved. {SAFETY_LINE}",
                ),
                name,
            )
        elif name == IntentName.ASK_QUESTION:
            reply = await self._question(request, state.topic or intent.topic)
            if reply.kind == ReplyKind.CLARIFICATION and reply.topic is None:
                state.step = Step.AWAITING_TOPIC
        elif state.topic is not None:
            # A short open message ("I'm scared", "Explain") with a topic chosen.
            reply = self._clarify(cid, state.topic, request.text)
        else:
            reply = self._reply(
                cid,
                ReplyKind.CLARIFICATION,
                "Sorry, I didn't understand. Reply HELP, MENU or ask a question.",
                ["Help", "Menu"],
                state.topic,
            )
        self.store.save(cid, state)
        return reply, name

    async def _recognize(self, text: str, step: Step, cid: str) -> Intent:
        try:
            return await asyncio.wait_for(
                self.recognizer.recognize(text, step, cid),
                timeout=self.intent_timeout_seconds,
            )
        except Exception as error:  # noqa: BLE001 - any recognizer fault
            logger.warning(
                "intent_fallback", extra={"error_type": type(error).__name__}
            )
            return self.local.recognize_sync(text, step)

    def _personal_refusal(self, cid: str, topic: Topic | None) -> ConversationReply:
        return self._reply(
            cid,
            ReplyKind.OUT_OF_SCOPE,
            f"I can't answer questions about your own health or what you "
            f"should do. A clinician can help with that. {SAFETY_LINE}",
            ["Menu"],
            topic,
        )

    async def _question(
        self, request: ConversationRequest, topic: Topic | None
    ) -> ConversationReply:
        cid = request.conversation_id
        if topic is None:
            # The question is not kept; the user asks again after choosing.
            return self._reply(
                cid,
                ReplyKind.CLARIFICATION,
                f"Which topic is your question about? {MENU_TEXT}\n\nThen ask "
                "your question again.",
                MENU_REPLIES,
            )
        try:
            screened = EducationalRequest(topic=topic, question=request.text)
        except ValidationError:
            return self._reply(
                cid,
                ReplyKind.CLARIFICATION,
                "Please ask a slightly longer question.",
                topic=topic,
            )
        reason = screen_question(screened)
        if reason == QuestionReason.URGENT_NOTICE:
            return self._reply(cid, ReplyKind.URGENT, URGENT_GUIDANCE, topic=topic)
        if reason == QuestionReason.PERSONAL_ADVICE:
            return self._personal_refusal(cid, topic)
        # After the safety screens, before any guess or scope refusal.
        if needs_clarification(request.text, understand_question(screened)):
            return self._clarify(cid, topic, request.text)
        if reason == QuestionReason.UNSUPPORTED_TOPIC:
            return self._reply(
                cid,
                ReplyKind.OUT_OF_SCOPE,
                "That's outside the topics I cover. Reply MENU to see them.",
                ["Menu"],
                topic,
            )
        if reason in {QuestionReason.TOPIC_MISMATCH, QuestionReason.CLARIFY_TOPIC}:
            return self._reply(
                cid,
                ReplyKind.CLARIFICATION,
                f"Your question may not be about {TOPIC_NAMES[topic]}. Reply MENU "
                "to change topic, or rephrase your question.",
                ["Menu"],
                topic,
            )

        try:
            result = await asyncio.wait_for(
                self.evidence.answer(topic, request.text),
                timeout=self.evidence_timeout_seconds,
            )
        except Exception as error:  # noqa: BLE001 - timeouts and service faults
            logger.warning(
                "evidence_unavailable", extra={"error_type": type(error).__name__}
            )
            return self._reply(
                cid,
                ReplyKind.UNAVAILABLE,
                f"Sorry, I can't answer right now. Please try again later. "
                f"{SAFETY_LINE}",
                topic=topic,
            )
        if result.status != EvidenceStatus.ANSWERED or not result.text:
            return self._reply(
                cid,
                ReplyKind.INSUFFICIENT_EVIDENCE,
                "I don't have enough checked information to answer that. A "
                "clinician can help.",
                ["Menu"],
                topic,
            )
        if result.label not in CHANNEL_EVIDENCE[request.channel]:
            return self._reply(
                cid,
                ReplyKind.INSUFFICIENT_EVIDENCE,
                "Answers on this channel are limited to reviewed information, and "
                "none is available for that question yet.",
                ["Menu"],
                topic,
            )
        text = f"{result.text}\n\n{ANSWER_FOOTER}"
        if len(text) > 1600:
            # Never cut an answer mid-claim; a partial claim can mislead.
            return self._reply(
                cid,
                ReplyKind.INSUFFICIENT_EVIDENCE,
                "That answer is too long for this channel.",
                ["Menu"],
                topic,
            )
        return ConversationReply(
            conversation_id=cid,
            kind=ReplyKind.ANSWER,
            text=text,
            quick_replies=["Menu"],
            topic=topic,
            evidence=result.label,
            citations=result.citations[:5],
        )

    def _clarify(self, cid: str, topic: Topic, text: str) -> ConversationReply:
        feeling = (
            "It's understandable to feel that way. "
            if EMOTION.search(text.casefold())
            else ""
        )
        return self._reply(
            cid,
            ReplyKind.CLARIFICATION,
            f"{feeling}I can help with a few things about {TOPIC_NAMES[topic]}. "
            f"Which would you like to know? {SAFETY_LINE}",
            CLARIFY_OPTIONS[topic],
            topic,
        )

    @staticmethod
    def _reply(
        cid: str,
        kind: ReplyKind,
        text: str,
        quick_replies: list[str] | None = None,
        topic: Topic | None = None,
    ) -> ConversationReply:
        return ConversationReply(
            conversation_id=cid,
            kind=kind,
            text=text,
            quick_replies=quick_replies or [],
            topic=topic,
        )
