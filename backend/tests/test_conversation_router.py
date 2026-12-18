"""Conversation router: multi-turn flows, safety order, failures and state.

All messages are synthetic and evidence is fictional.
"""

import asyncio
import logging

import pytest

from app.schemas.conversation import (
    Channel,
    ConversationRequest,
    EvidenceLabel,
    IntentName,
    ReplyKind,
)
from app.schemas.educational import Topic
from app.services.conversation.evidence import (
    EvidenceResult,
    EvidenceStatus,
)
from app.services.conversation.intents import Intent
from app.services.conversation.router import CLARIFY_OPTIONS, ConversationRouter
from app.services.conversation.state import ConversationStore, Step
from app.services.question_safety import URGENT_GUIDANCE
from tests.conversation_fakes import MockEvidenceService

CID = "test-conversation-1"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class SpyRecognizer:
    """Records calls; used to prove urgent text never reaches intent services."""

    def __init__(self, inner=None, error: Exception | None = None, delay=0.0):
        from app.services.conversation.intents import LocalIntentRecognizer

        self.inner = inner or LocalIntentRecognizer()
        self.error = error
        self.delay = delay
        self.calls = 0

    async def recognize(self, text, step, conversation_id):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return await self.inner.recognize(text, step, conversation_id)


class LabelledEvidence:
    def __init__(self, label: EvidenceLabel, text: str = "Fictional reply."):
        self.label = label
        self.text = text

    async def answer(self, topic, question):
        return EvidenceResult(EvidenceStatus.ANSWERED, self.label, self.text)


def make_router(evidence=None, recognizer=None, store=None, timeout=1.0):
    return ConversationRouter(
        store=ConversationStore() if store is None else store,
        evidence=evidence or MockEvidenceService(),
        recognizer=recognizer,
        evidence_timeout_seconds=timeout,
        intent_timeout_seconds=timeout,
    )


class Session:
    def __init__(self, router, channel=Channel.WEB, cid=CID):
        self.router = router
        self.channel = channel
        self.cid = cid
        self.count = 0

    def send(self, text: str, message_id: str | None = None):
        self.count += 1
        request = ConversationRequest(
            channel=self.channel,
            conversation_id=self.cid,
            message_id=message_id or f"message-{self.count:04d}",
            text=text,
        )
        return asyncio.run(self.router.handle(request))


def test_guided_multi_turn_flow():
    router = make_router()
    chat = Session(router)

    greeting = chat.send("Hello")
    assert greeting.kind == ReplyKind.GREETING
    assert "1. PCOS" in greeting.text and "urgent" in greeting.text
    assert greeting.quick_replies == ["PCOS", "Ovarian cysts", "Ovarian torsion"]

    chosen = chat.send("1")
    assert chosen.kind == ReplyKind.TOPIC_SELECTED
    assert chosen.topic == Topic.PCOS

    answer = chat.send("What is it?")
    assert answer.kind == ReplyKind.ANSWER
    assert answer.evidence == EvidenceLabel.FICTIONAL_MOCK
    assert "FICTIONAL" in answer.text and "pcos" in answer.text
    assert answer.citations[0].url.endswith(".invalid/mock-001")
    assert answer.text.endswith("Education only, not medical advice.")

    assert chat.send("help").kind == ReplyKind.HELP
    menu = chat.send("menu")
    assert menu.kind == ReplyKind.MENU and menu.topic is None
    assert router.store.get(CID).topic is None
    assert chat.send("Ovarian torsion").topic == Topic.OVARIAN_TORSION


def test_topic_named_in_question_without_menu():
    chat = Session(make_router())
    reply = chat.send("What causes PCOS?")
    assert reply.kind == ReplyKind.ANSWER
    assert reply.topic == Topic.PCOS


def test_question_without_topic_asks_for_one_and_does_not_keep_text():
    router = make_router()
    chat = Session(router)
    reply = chat.send("How is it usually treated?")
    assert reply.kind == ReplyKind.CLARIFICATION
    assert "ask your question again" in reply.text
    state = router.store.get(CID)
    assert state.step == Step.AWAITING_TOPIC
    assert "treated" not in repr(state)


def test_urgent_text_is_answered_before_any_intent_service_sees_it():
    spy = SpyRecognizer()
    chat = Session(make_router(recognizer=spy))
    reply = chat.send("Sudden severe pelvic pain and vomiting")
    assert reply.kind == ReplyKind.URGENT
    assert reply.text == URGENT_GUIDANCE
    assert spy.calls == 0


def test_urgent_interrupts_mid_conversation_and_keeps_topic():
    router = make_router()
    chat = Session(router)
    chat.send("PCOS")
    reply = chat.send("Heavy bleeding and I feel faint")
    assert reply.kind == ReplyKind.URGENT
    assert router.store.get(CID).topic == Topic.PCOS


def test_personal_advice_is_refused():
    chat = Session(make_router())
    chat.send("PCOS")
    reply = chat.send("Do I have PCOS?")
    assert reply.kind == ReplyKind.OUT_OF_SCOPE
    assert reply.evidence == EvidenceLabel.NONE


def test_other_condition_is_out_of_scope():
    chat = Session(make_router())
    chat.send("PCOS")
    assert chat.send("What is malaria?").kind == ReplyKind.OUT_OF_SCOPE


def test_duplicate_message_id_is_processed_once():
    calls = []

    class Counting(MockEvidenceService):
        async def answer(self, topic, question):
            calls.append(topic)
            return await super().answer(topic, question)

    chat = Session(make_router(evidence=Counting()))
    chat.send("PCOS")
    first = chat.send("What is it?", message_id="SMduplicate0001")
    again = chat.send("What is it?", message_id="SMduplicate0001")
    assert first.kind == ReplyKind.ANSWER
    assert again.kind == ReplyKind.DUPLICATE and again.text == ""
    assert len(calls) == 1


def test_concurrent_duplicate_delivery_is_processed_once():
    router = make_router(evidence=MockEvidenceService(delay_seconds=0.05))
    router.store.save(CID, router.store.get(CID))

    async def both():
        request = ConversationRequest(
            channel=Channel.WEB,
            conversation_id=CID,
            message_id="SMconcurrent001",
            text="What causes PCOS?",
        )
        return await asyncio.gather(router.handle(request), router.handle(request))

    kinds = sorted(reply.kind for reply in asyncio.run(both()))
    assert kinds == sorted([ReplyKind.ANSWER, ReplyKind.DUPLICATE])


def test_evidence_failure_returns_safe_limitation():
    chat = Session(make_router(evidence=MockEvidenceService(fail=True)))
    reply = chat.send("What causes PCOS?")
    assert reply.kind == ReplyKind.UNAVAILABLE
    assert "urgent" in reply.text and reply.citations == []


def test_evidence_timeout_returns_safe_limitation():
    slow = MockEvidenceService(delay_seconds=1.0)
    chat = Session(make_router(evidence=slow, timeout=0.05))
    assert chat.send("What causes PCOS?").kind == ReplyKind.UNAVAILABLE


def test_insufficient_evidence():
    chat = Session(make_router())
    reply = chat.send("What causes PCOS zzz?")
    assert reply.kind == ReplyKind.INSUFFICIENT_EVIDENCE
    assert reply.citations == []


@pytest.mark.parametrize(
    "channel, label, kind",
    [
        (Channel.WHATSAPP, EvidenceLabel.DEVELOPMENT_UNREVIEWED, "insufficient"),
        (Channel.WHATSAPP, EvidenceLabel.NONE, "insufficient"),
        (Channel.WHATSAPP, EvidenceLabel.FICTIONAL_MOCK, "answer"),
        (Channel.WEB, EvidenceLabel.DEVELOPMENT_UNREVIEWED, "answer"),
    ],
)
def test_channel_evidence_policy(channel, label, kind):
    chat = Session(make_router(evidence=LabelledEvidence(label)), channel=channel)
    reply = chat.send("What causes PCOS?")
    expected = ReplyKind.ANSWER if kind == "answer" else ReplyKind.INSUFFICIENT_EVIDENCE
    assert reply.kind == expected
    if kind != "answer":
        assert "Fictional reply" not in reply.text


def test_overlong_evidence_is_not_truncated_mid_answer():
    long = LabelledEvidence(EvidenceLabel.FICTIONAL_MOCK, "word " * 400)
    reply = Session(make_router(evidence=long)).send("What causes PCOS?")
    assert reply.kind == ReplyKind.INSUFFICIENT_EVIDENCE


def test_recognizer_failure_and_timeout_fall_back_to_local_rules():
    failing = SpyRecognizer(error=RuntimeError("boom"))
    assert Session(make_router(recognizer=failing)).send("hello").kind == (
        ReplyKind.GREETING
    )
    slow = SpyRecognizer(delay=1.0)
    reply = Session(make_router(recognizer=slow, timeout=0.05)).send("hello")
    assert reply.kind == ReplyKind.GREETING


def test_goodbye_forgets_state_but_still_rejects_a_retry():
    router = make_router()
    chat = Session(router)
    chat.send("PCOS")
    bye = chat.send("bye", message_id="SMgoodbye000001")
    assert (
        bye.kind == ReplyKind.GOODBYE and "Nothing from this chat is saved" in bye.text
    )
    assert router.store.get(CID).topic is None
    assert chat.send("bye", message_id="SMgoodbye000001").kind == ReplyKind.DUPLICATE


def test_unrecognised_short_message_asks_for_clarification():
    assert Session(make_router()).send("hmm").kind == ReplyKind.CLARIFICATION


def test_state_expires_after_ttl():
    clock = Clock()
    store = ConversationStore(ttl_seconds=60, clock=clock)
    chat = Session(make_router(store=store))
    chat.send("PCOS")
    assert store.get(CID).topic == Topic.PCOS
    clock.now += 61
    assert store.get(CID).topic is None
    assert len(store) == 0


def test_store_is_bounded_and_evicts_oldest():
    store = ConversationStore(max_conversations=2)
    for number in range(3):
        store.claim(f"conversation-{number}", "message-0001")
    assert len(store) == 2
    assert store.get("conversation-0").message_ids == type(
        store.get("conversation-0").message_ids
    )(maxlen=50)


def test_state_never_holds_message_text():
    router = make_router()
    chat = Session(router)
    chat.send("PCOS")
    chat.send("What is the synthetic marker question qwertyuiop?")
    assert "qwertyuiop" not in repr(router.store._states)


def test_logs_carry_no_message_text(caplog):
    caplog.set_level(logging.DEBUG)
    chat = Session(make_router(evidence=MockEvidenceService(fail=True)))
    chat.send("What causes PCOS synthetic-marker-zebra?")
    assert caplog.records, "router should log reply kinds"
    for record in caplog.records:
        assert "zebra" not in record.getMessage()
        assert "zebra" not in repr(record.__dict__)
    assert any(getattr(r, "reply_kind", None) == "unavailable" for r in caplog.records)


def test_intent_is_reported_in_logs_without_text(caplog):
    caplog.set_level(logging.INFO)
    Session(make_router()).send("hello")
    record = next(r for r in caplog.records if r.getMessage() == "conversation_reply")
    assert record.intent == IntentName.GREETING.value


def test_select_topic_intent_without_topic_is_not_trusted():
    class NoTopic:
        async def recognize(self, text, step, conversation_id):
            return Intent(IntentName.SELECT_TOPIC, None, "fake")

    reply = Session(make_router(recognizer=NoTopic())).send("something")
    assert reply.kind == ReplyKind.CLARIFICATION


@pytest.mark.parametrize(
    "text",
    [
        "how do I know if I have pcos",
        "Could I have ovarian cysts?",
        "Can you tell whether I have PCOS?",
        "I think I might have PCOS",
        "Can I self-diagnose PCOS?",
        "Do I have PCOS?",
    ],
)
def test_self_assessment_refused_before_intent(text):
    spy = SpyRecognizer()
    chat = Session(make_router(recognizer=spy), Channel.WHATSAPP)
    assert chat.send(text).kind == ReplyKind.OUT_OF_SCOPE
    assert spy.calls == 0


def test_urgent_screen_still_precedes_self_assessment():
    chat = Session(make_router(), Channel.WHATSAPP)
    assert (
        chat.send("Could I have PCOS? Sudden severe pelvic pain").kind
        == ReplyKind.URGENT
    )


def test_diagnosis_education_is_still_routed():
    chat = Session(make_router(), Channel.WHATSAPP)
    assert chat.send("How is PCOS diagnosed?").kind == ReplyKind.ANSWER


def test_duplicate_window_is_bounded():
    store = ConversationStore()
    for i in range(51):
        assert store.claim(CID, str(i))
    assert not store.claim(CID, "50")
    assert store.claim(CID, "0")


def test_client_held_topic_survives_lost_server_state():
    router = make_router(evidence=MockEvidenceService())
    request = ConversationRequest(
        channel=Channel.WEB,
        conversation_id=CID,
        message_id="message-9001",
        text="What is it?",
        topic=Topic.PCOS,
    )
    reply = asyncio.run(router.handle(request))
    assert reply.kind == ReplyKind.ANSWER
    assert reply.topic == Topic.PCOS


def test_server_topic_wins_over_a_stale_client_topic():
    chat = Session(make_router())
    chat.send("Ovarian cysts")
    request = ConversationRequest(
        channel=Channel.WEB,
        conversation_id=CID,
        message_id="message-9002",
        text="What is it?",
        topic=Topic.PCOS,
    )
    assert asyncio.run(chat.router.handle(request)).topic == Topic.OVARIAN_CYSTS


@pytest.mark.parametrize(
    "text",
    ["Is it bad?", "I was just diagnosed with PCOS", "What now?", "Tell me everything"],
)
def test_open_questions_get_tap_to_answer_choices(text):
    chat = Session(make_router())
    chat.send("PCOS")
    reply = chat.send(text)
    assert reply.kind == ReplyKind.CLARIFICATION
    assert reply.topic == Topic.PCOS
    assert reply.quick_replies == CLARIFY_OPTIONS[Topic.PCOS]


def test_feelings_are_acknowledged_and_short_messages_get_choices():
    chat = Session(make_router())
    chat.send("Ovarian cysts")
    reply = chat.send("I'm scared")
    assert reply.kind == ReplyKind.CLARIFICATION
    assert reply.text.startswith("It's understandable")
    assert reply.quick_replies == CLARIFY_OPTIONS[Topic.OVARIAN_CYSTS]


def test_safety_screens_still_come_before_clarification():
    chat = Session(make_router())
    chat.send("PCOS")
    assert chat.send("Sudden severe pelvic pain, what now?").kind == ReplyKind.URGENT
    assert chat.send("Should I be worried?").kind == ReplyKind.OUT_OF_SCOPE


def test_another_condition_is_not_clarified():
    chat = Session(make_router())
    chat.send("PCOS")
    assert chat.send("Is malaria bad?").kind == ReplyKind.OUT_OF_SCOPE


def test_clarify_choices_fit_every_channel():
    for options in CLARIFY_OPTIONS.values():
        assert len(options) <= 4
        assert all(len(o) <= 40 for o in options)
