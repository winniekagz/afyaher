"""Intent recognition. Dialogflow is exercised only through a fake transport."""

import asyncio
import json

import pytest

from app.schemas.conversation import IntentName
from app.schemas.educational import Topic
from app.services.conversation.intents import (
    DialogflowRecognizer,
    LocalIntentRecognizer,
)
from app.services.conversation.state import Step

local = LocalIntentRecognizer()


@pytest.mark.parametrize(
    "text, step, intent, topic",
    [
        ("Hello", Step.START, IntentName.GREETING, None),
        ("hi!", Step.START, IntentName.GREETING, None),
        ("Habari", Step.START, IntentName.GREETING, None),
        ("help", Step.START, IntentName.HELP, None),
        ("What can you do", Step.START, IntentName.HELP, None),
        ("MENU", Step.AWAITING_QUESTION, IntentName.MENU, None),
        ("0", Step.AWAITING_QUESTION, IntentName.MENU, None),
        ("thank you", Step.AWAITING_QUESTION, IntentName.GOODBYE, None),
        ("2", Step.AWAITING_TOPIC, IntentName.SELECT_TOPIC, Topic.OVARIAN_CYSTS),
        ("3", Step.AWAITING_TOPIC, IntentName.SELECT_TOPIC, Topic.OVARIAN_TORSION),
        ("2", Step.AWAITING_QUESTION, IntentName.FALLBACK, None),
        ("pcos", Step.START, IntentName.SELECT_TOPIC, Topic.PCOS),
        ("Ovarian cysts", Step.START, IntentName.SELECT_TOPIC, Topic.OVARIAN_CYSTS),
        ("What is PCOS?", Step.START, IntentName.ASK_QUESTION, Topic.PCOS),
        ("how is it treated", Step.AWAITING_QUESTION, IntentName.ASK_QUESTION, None),
        (
            "hello, what causes cysts?",
            Step.START,
            IntentName.ASK_QUESTION,
            Topic.OVARIAN_CYSTS,
        ),
        ("hi, is it common?", Step.AWAITING_QUESTION, IntentName.ASK_QUESTION, None),
        ("pcos or cysts", Step.START, IntentName.ASK_QUESTION, None),
        ("hmm", Step.START, IntentName.FALLBACK, None),
        # WhatsApp reserves STOP for opt-out; it is not treated as goodbye here.
        ("stop", Step.START, IntentName.FALLBACK, None),
    ],
)
def test_local_rules(text, step, intent, topic):
    result = local.recognize_sync(text, step)
    assert (result.name, result.topic) == (intent, topic)


class FakeTransport:
    def __init__(self, response=None, error: Exception | None = None):
        self.response = response
        self.error = error
        self.calls: list[tuple[str, dict, dict, float]] = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, json.loads(body), headers, timeout))
        if self.error:
            raise self.error
        if isinstance(self.response, bytes):
            return self.response
        return json.dumps(self.response).encode()


def dialogflow(transport, **kwargs):
    return DialogflowRecognizer(
        project_id="afyaher-test",
        access_token="test-token-not-real",
        transport=transport,
        **kwargs,
    )


def run(recognizer, text, step=Step.START, cid="opaque-conversation"):
    return asyncio.run(recognizer.recognize(text, step, cid))


def query_result(name, confidence=0.9, parameters=None):
    return {
        "queryResult": {
            "intent": {"displayName": name},
            "intentDetectionConfidence": confidence,
            "parameters": parameters or {},
        }
    }


def test_dialogflow_request_shape_and_opaque_session():
    transport = FakeTransport(query_result("greeting"))
    result = run(dialogflow(transport), "good day", cid="wa_abc123opaque")
    assert result.name == IntentName.GREETING and result.source == "dialogflow"
    url, body, headers, timeout = transport.calls[0]
    assert url == (
        "https://dialogflow.googleapis.com/v2/projects/afyaher-test/agent/"
        "sessions/wa_abc123opaque:detectIntent"
    )
    assert body == {"queryInput": {"text": {"text": "good day", "languageCode": "en"}}}
    assert headers["Authorization"] == "Bearer test-token-not-real"
    assert timeout == 3.0


def test_dialogflow_topic_parameter_must_be_a_menu_topic():
    good = FakeTransport(query_result("select_topic", parameters={"topic": "pcos"}))
    assert run(dialogflow(good), "the first one").topic == Topic.PCOS
    bad = FakeTransport(
        query_result("select_topic", parameters={"topic": "uterine-fibroids"})
    )
    assert run(dialogflow(bad), "the other one").name == IntentName.MENU


@pytest.mark.parametrize(
    "transport",
    [
        FakeTransport(query_result("greeting", confidence=0.2)),
        FakeTransport(query_result("Default Fallback Intent")),
        FakeTransport(query_result("greeting", confidence="high")),
        FakeTransport(b"not json"),
        FakeTransport({"unexpected": True}),
        FakeTransport({"queryResult": []}),
        FakeTransport(error=OSError("network down")),
        FakeTransport(error=TimeoutError()),
    ],
)
def test_dialogflow_low_confidence_or_failure_falls_back_to_local(transport):
    result = run(dialogflow(transport), "hello")
    assert result.name == IntentName.GREETING
    assert result.source == "local"


def test_dialogflow_slow_call_falls_back():
    import time

    def slow(url, body, headers, timeout):
        time.sleep(1.0)
        return json.dumps(query_result("help")).encode()

    result = run(dialogflow(slow, timeout_seconds=0.01), "hello")
    assert (result.name, result.source) == (IntentName.GREETING, "local")


@pytest.mark.parametrize(
    "project, token",
    [("", "t"), ("../evil", "t"), ("Bad_Project", "t"), ("ok-proj", "")],
)
def test_dialogflow_rejects_bad_configuration(project, token):
    with pytest.raises(ValueError):
        DialogflowRecognizer(project_id=project, access_token=token)
