"""Intent recognition. Dialogflow is exercised only through a fake transport."""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from google.auth.credentials import Credentials
from google.auth.exceptions import DefaultCredentialsError, RefreshError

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

    def slow(url, body, headers, timeout):
        time.sleep(1.0)
        return json.dumps(query_result("help")).encode()

    result = run(dialogflow(slow, timeout_seconds=0.01), "hello")
    assert (result.name, result.source) == (IntentName.GREETING, "local")


@pytest.mark.parametrize(
    "project, token",
    [("", "t"), ("../evil", "t"), ("Bad_Project", "t")],
)
def test_dialogflow_rejects_bad_configuration(project, token):
    with pytest.raises(ValueError):
        DialogflowRecognizer(project_id=project, access_token=token)


class SyntheticCredentials(Credentials):
    """Exercise google-auth's actual expiry checks without external requests."""

    def __init__(self):
        super().__init__()
        self.refreshes = 0
        self.fail = False

    def refresh(self, request):
        self.refreshes += 1
        if self.fail:
            raise RefreshError("synthetic-private-detail")
        self.token = f"synthetic-{self.refreshes}"
        self.expiry = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)


@pytest.fixture
def adc(monkeypatch):
    discovery = Mock(return_value=(SyntheticCredentials(), "other-project"))
    monkeypatch.setattr("google.auth.default", discovery)
    return discovery


def test_adc_refreshes_missing_and_expired_tokens_and_reuses_valid_token(adc):
    transport = FakeTransport(query_result("help"))
    recognizer = DialogflowRecognizer("afyaher-test", transport=transport)
    adc.assert_not_called()
    credentials, _ = adc.return_value
    for _ in range(2):
        assert run(recognizer, "hello").source == "dialogflow"
    assert credentials.refreshes == 1
    credentials.expiry = datetime(2000, 1, 1)
    assert run(recognizer, "hello").source == "dialogflow"
    assert credentials.refreshes == 2
    adc.assert_called_once()
    assert adc.call_args.kwargs["scopes"] == [
        "https://www.googleapis.com/auth/dialogflow"
    ]
    assert [call[2]["authorization"] for call in transport.calls] == [
        "Bearer synthetic-1",
        "Bearer synthetic-1",
        "Bearer synthetic-2",
    ]
    assert all(0 < call[3] <= 3 for call in transport.calls)


@pytest.mark.parametrize("stage", ["discovery", "refresh", "unauthorized", "forbidden"])
def test_adc_failure_is_private_and_falls_back(adc, stage, caplog):
    caplog.set_level(logging.DEBUG)
    credentials, _ = adc.return_value
    transport = FakeTransport(query_result("help"))
    if stage == "discovery":
        adc.side_effect = DefaultCredentialsError("synthetic-private-detail")
    elif stage == "refresh":
        credentials.token = "synthetic-expired"
        credentials.expiry = datetime(2000, 1, 1)
        credentials.fail = True
    else:
        code = 401 if stage == "unauthorized" else 403
        transport.error = HTTPError("", code, "synthetic-private-detail", {}, None)
    recognizer = DialogflowRecognizer("afyaher-test", transport=transport)
    assert run(recognizer, "hello") == local.recognize_sync("hello", Step.START)
    assert len(transport.calls) == (1 if transport.error else 0)
    assert "synthetic-" not in caplog.text


def test_manual_override_bypasses_adc_even_when_rejected(adc):
    transport = FakeTransport(error=HTTPError("", 401, "expired", {}, None))
    assert run(dialogflow(transport), "hello").source == "local"
    adc.assert_not_called()
    assert len(transport.calls) == 1


def test_slow_discovery_does_not_send_message_after_timeout(adc):
    def slow(**kwargs):
        time.sleep(0.05)
        return adc.return_value

    adc.side_effect = slow
    transport = FakeTransport(query_result("help"))
    recognizer = DialogflowRecognizer(
        "afyaher-test", timeout_seconds=0.01, transport=transport
    )
    assert run(recognizer, "hello").source == "local"
    assert not transport.calls


def test_concurrent_messages_share_one_refresh(adc):
    transport = FakeTransport(query_result("help"))
    recognizer = DialogflowRecognizer("afyaher-test", transport=transport)
    credentials, _ = adc.return_value
    refresh = credentials.refresh

    def delayed_refresh(request):
        time.sleep(0.03)
        refresh(request)

    credentials.refresh = delayed_refresh

    async def concurrent():
        return await asyncio.gather(
            recognizer.recognize("hello", Step.START, "synthetic-one"),
            recognizer.recognize("menu", Step.START, "synthetic-two"),
        )

    assert all(result.source == "dialogflow" for result in asyncio.run(concurrent()))
    assert credentials.refreshes == 1
    adc.assert_called_once()


def test_refresh_transport_timeout_is_bounded(adc, monkeypatch):
    request = Mock(side_effect=TimeoutError)
    monkeypatch.setattr("app.services.conversation.intents.Request", lambda: request)
    credentials, _ = adc.return_value
    credentials.refresh = lambda send: send("https://synthetic.invalid", timeout=120)
    transport = FakeTransport(query_result("help"))
    recognizer = DialogflowRecognizer("afyaher-test", transport=transport)
    assert run(recognizer, "hello").source == "local"
    assert 0 < request.call_args.args[4] <= 3
    assert not transport.calls


def test_dialogflow_session_shortens_long_opaque_id():
    transport = FakeTransport(query_result("help"))
    recognizer = dialogflow(transport)
    for key in ("a", "a", "b"):
        run(recognizer, "hello", cid="wa_" + key * 40)
    ids = [call[0].split("/")[-1].split(":")[0] for call in transport.calls]
    assert ids[0] == ids[1] != ids[2]
    assert all(len(value) == 36 for value in ids)
