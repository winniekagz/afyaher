"""Twilio WhatsApp webhook and JSON conversation endpoint.

Synthetic senders (+254700000xxx is a placeholder range used only in fixtures)
and fictional evidence. No network calls to Twilio.
"""

import logging
from urllib.parse import urlencode
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.conversation import ConversationReply, ReplyKind
from app.services.conversation.twilio import (
    conversation_key,
    render_whatsapp,
    twilio_signature,
    twiml,
    valid_signature,
)
from tests.conversation_fakes import MockEvidenceService

URL = "https://sandbox-tunnel.example.test/api/v1/channels/whatsapp/webhook"
TOKEN = "fixture-auth-token"
PATH = "/api/v1/channels/whatsapp/webhook"
SENDER = "whatsapp:+254700000001"


def settings(**overrides):
    values = dict(
        _env_file=None,
        whatsapp_enabled=True,
        twilio_webhook_url=URL,
        twilio_auth_token=TOKEN,
        conversation_id_secret="fixture-id-secret",
    )
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def client():
    with TestClient(create_app(settings())) as client:
        yield client


counter = iter(range(1, 10_000))


def form(body, sender=SENDER, sid=None, **extra):
    sid = sid or f"SM{next(counter):032x}"
    return {
        "From": sender,
        "To": "whatsapp:+10000000000",
        "Body": body,
        "MessageSid": sid,
        "NumMedia": "0",
        **extra,
    }


def post(client, params, signature=None, url=URL, token=TOKEN, **kwargs):
    pairs = list(params.items())
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    headers["X-Twilio-Signature"] = (
        signature if signature is not None else twilio_signature(token, url, pairs)
    )
    headers.update(kwargs.pop("headers", {}))
    return client.post(PATH, content=urlencode(pairs), headers=headers, **kwargs)


def message(response) -> str | None:
    root = ElementTree.fromstring(response.text)
    node = root.find("Message")
    return None if node is None else node.text


def test_signature_matches_twilio_documented_example():
    # Worked example from Twilio's "Validating requests are coming from Twilio".
    params = [
        ("CallSid", "CA1234567890ABCDE"),
        ("Caller", "+14158675310"),
        ("Digits", "1234"),
        ("From", "+14158675310"),
        ("To", "+18005551212"),
    ]
    url = "https://example.com/myapp.php?foo=1&bar=2"
    assert twilio_signature("12345", url, params) == "L/OH5YylLD5NRKLltdqwSvS0BnU="
    assert twilio_signature("12345", url, list(reversed(params))) == (
        "L/OH5YylLD5NRKLltdqwSvS0BnU="
    )


@pytest.mark.parametrize(
    "token, url, header",
    [("", URL, "x"), (TOKEN, "", "x"), (TOKEN, URL, None), (TOKEN, URL, "")],
)
def test_valid_signature_fails_closed(token, url, header):
    assert not valid_signature(token, url, [], header)


def test_disabled_by_default():
    with TestClient(create_app(Settings(_env_file=None))) as plain:
        assert post(plain, form("hello")).status_code == 404
        body = {
            "channel": "web",
            "conversation_id": "web-session-1",
            "message_id": "message-0001",
            "text": "hello",
        }
        assert plain.post("/api/v1/conversation", json=body).status_code == 404


def test_misconfigured_webhook_returns_503():
    with TestClient(create_app(settings(twilio_auth_token=""))) as broken:
        assert post(broken, form("hello")).status_code == 503


def test_guided_conversation_over_webhook(client):
    # A test double checks reply formatting; the running app never uses it.
    client.app.state.conversation.evidence = MockEvidenceService()
    greeting = post(client, form("Hello"))
    assert greeting.status_code == 200
    assert greeting.headers["content-type"].startswith("application/xml")
    assert greeting.headers["cache-control"] == "no-store"
    assert "1. PCOS" in message(greeting)
    assert "Reply: PCOS | Ovarian cysts | Ovarian torsion" in message(greeting)

    assert "You chose PCOS" in message(post(client, form("1")))
    answer = message(post(client, form("What is it?")))
    assert "[TEST REPLY - FICTIONAL]" in answer
    assert "Sources:\n- Fictional test source" in answer

    # A different synthetic sender has an independent conversation.
    other = message(post(client, form("What is it?", sender="whatsapp:+254700000002")))
    assert "Which topic" in other


def test_real_engine_without_approved_evidence_abstains(client):
    post(client, form("Hello"))
    post(client, form("1"))
    answer = message(post(client, form("What is it?")))
    assert "enough checked information" in answer
    assert "FICTIONAL" not in answer


@pytest.mark.parametrize(
    "change",
    [
        {"signature": "bm90LXRoZS1yaWdodC1zaWduYXR1cmU="},
        {"signature": ""},
        {"token": "wrong-token"},
        {"url": "http://127.0.0.1:8010" + PATH},
    ],
)
def test_bad_signatures_are_rejected(client, change):
    assert post(client, form("hello"), **change).status_code == 403


def test_tampered_body_is_rejected(client):
    params = form("hello")
    signature = twilio_signature(TOKEN, URL, list(params.items()))
    params["Body"] = "menu"
    assert post(client, params, signature=signature).status_code == 403


def test_missing_signature_header_is_rejected(client):
    params = form("hello")
    response = client.post(
        PATH,
        content=urlencode(params),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 403


def test_wrong_content_type_and_oversize_body(client):
    params = form("hello")
    assert (
        post(client, params, headers={"Content-Type": "application/json"}).status_code
        == 415
    )
    big = form("x" * 20_000)
    assert post(client, big).status_code == 413


def test_invalid_sender_or_sid_is_rejected(client):
    assert post(client, form("hello", sender="+254700000001")).status_code == 400
    assert post(client, form("hello", sid="not-a-sid")).status_code == 400


def test_duplicate_delivery_gets_empty_twiml(client):
    params = form("Hello", sid="SM" + "a" * 32)
    first = post(client, params)
    again = post(client, params)
    assert message(first)
    assert again.status_code == 200
    assert message(again) is None


def test_media_only_message_is_not_processed(client):
    response = post(
        client, form("", NumMedia="1", MediaUrl0="https://example.invalid/m")
    )
    assert "only read text" in message(response)


def test_overlong_text_is_refused(client):
    assert "too long" in message(post(client, form("a" * 2001)))


def test_urgent_wording_over_whatsapp(client):
    text = message(post(client, form("severe sudden stomach pain and vomiting")))
    assert "Seek emergency care now" in text


def test_logs_contain_no_phone_number_or_body(client, caplog):
    caplog.set_level(logging.DEBUG)
    post(client, form("What causes PCOS synthetic-marker-zebra?"))
    post(client, form("hello"), signature="invalid")
    joined = "\n".join(
        record.getMessage() + repr(record.__dict__) for record in caplog.records
    )
    assert "zebra" not in joined
    assert "254700000001" not in joined
    assert "fixture-auth-token" not in joined


def test_conversation_key_is_opaque_and_stable():
    key = conversation_key("secret", SENDER)
    assert key == conversation_key("secret", SENDER)
    assert key != conversation_key("other-secret", SENDER)
    assert "254700000001" not in key and key.startswith("wa_")


def test_twiml_escapes_xml():
    xml = twiml("a < b & <Message>injected</Message>")
    assert (
        message(type("R", (), {"text": xml})) == "a < b & <Message>injected</Message>"
    )
    assert xml.count("<Message>") == 1


def test_render_whatsapp_never_sends_answer_without_sources():
    reply = ConversationReply(
        conversation_id="wa_test0000",
        kind=ReplyKind.ANSWER,
        text="x" * 1590,
        quick_replies=["Menu"],
        citations=[{"id": "mock-001", "title": "Fiction", "url": "https://e.invalid/"}],
    )
    body = render_whatsapp(reply)
    assert "too long for WhatsApp" in body and "x" * 100 not in body


def test_json_endpoint_turns_and_rejects_whatsapp_channel():
    app = create_app(Settings(_env_file=None, conversation_enabled=True))
    with TestClient(app) as web:
        base = {"conversation_id": "web-session-1", "text": "Hello"}
        reply = web.post(
            "/api/v1/conversation",
            json={"channel": "web", "message_id": "message-0001", **base},
        )
        assert reply.status_code == 200
        assert reply.json()["kind"] == "greeting"
        assert reply.headers["cache-control"] == "no-store"
        spoofed = web.post(
            "/api/v1/conversation",
            json={"channel": "whatsapp", "message_id": "message-0002", **base},
        )
        assert spoofed.status_code == 404
        bad = web.post(
            "/api/v1/conversation",
            json={
                "channel": "web",
                "message_id": "x",
                "conversation_id": "no",
                "text": "",
            },
        )
        assert bad.status_code == 422
        assert "Invalid request" in bad.text


def test_sandbox_isolates_one_phone_and_one_route():
    from scripts.whatsapp_sandbox import sandbox_app

    sandbox = sandbox_app(settings(conversation_id_secret="x" * 32), SENDER[9:])
    assert [route.path for route in sandbox.routes] == [PATH]
    with TestClient(sandbox) as isolated:
        for path in (
            "/docs",
            "/openapi.json",
            "/api/v1/health",
            "/api/v1/questions",
            "/api/v1/conversation",
            PATH + "/",
        ):
            assert isolated.post(path).status_code == 404
        assert isolated.get(PATH).status_code == 405
        assert post(isolated, form("hello"), signature="invalid").status_code == 403
        assert (
            message(post(isolated, form("hello", sender="whatsapp:+254700000002")))
            is None
        )
        assert len(sandbox.state.conversation.store) == 0
        assert "PCOS" in message(post(isolated, form("hello")))


@pytest.mark.parametrize(
    "config",
    [
        {"intent_recognizer": "dialogflow"},
        {"dev_evidence_enabled": True},
        {"twilio_webhook_url": "https://example.invalid"},
        {"whatsapp_enabled": False},
    ],
)
def test_stage_one_rejects_unsafe_settings(config):
    from scripts.whatsapp_sandbox import sandbox_app

    with pytest.raises(ValueError):
        sandbox_app(settings(conversation_id_secret="x" * 32, **config), SENDER[9:])


@pytest.mark.parametrize("fields", [form(" stop "), form("opt out", OptOutType="STOP")])
def test_forwarded_stop_clears_session_without_reply(client, fields):
    post(client, form("hello"))
    store = client.app.state.conversation.store
    assert len(store) == 1
    assert post(client, fields, signature="invalid").status_code == 403
    assert len(store) == 1
    assert message(post(client, fields)) is None
    assert len(store) == 0


def test_replay_after_expiry_is_accepted(client):
    from app.services.conversation.state import ConversationStore

    now = 1.0
    client.app.state.conversation.store = ConversationStore(clock=lambda: now)
    signed = form("hello")
    assert message(post(client, signed))
    assert message(post(client, signed)) is None
    now += 1801
    assert message(post(client, signed))


def test_sender_key_is_keyed_sha256():
    import hmac

    digest = hmac.digest(b"fixture", SENDER.encode(), "sha256").hex()
    assert conversation_key("fixture", SENDER) == "wa_" + digest[:40]


def test_isolated_sandbox_refuses_any_other_engine(monkeypatch):
    from types import SimpleNamespace

    from scripts import whatsapp_sandbox

    monkeypatch.setattr(
        whatsapp_sandbox,
        "build_conversation_router",
        lambda settings: SimpleNamespace(evidence=object()),
    )
    with pytest.raises(ValueError, match="shared engine"):
        whatsapp_sandbox.sandbox_app(
            settings(conversation_id_secret="x" * 32), SENDER[9:]
        )


def test_launcher_opts_in_only_for_isolated_safe_process(monkeypatch):
    from unittest.mock import Mock

    from scripts import whatsapp_sandbox

    monkeypatch.setenv("WHATSAPP_ENABLED", "false")
    monkeypatch.setenv("CONVERSATION_ENABLED", "true")
    monkeypatch.setenv("CONVERSATION_EVIDENCE", "afyaher")
    monkeypatch.setenv("DEV_EVIDENCE_ENABLED", "true")
    monkeypatch.setenv("INTENT_RECOGNIZER", "dialogflow")
    monkeypatch.setenv("TWILIO_WEBHOOK_URL", URL)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("CONVERSATION_ID_SECRET", "x" * 32)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(whatsapp_sandbox, "getpass", lambda prompt: SENDER[9:])
    run = Mock()
    monkeypatch.setattr(whatsapp_sandbox.uvicorn, "run", run)
    whatsapp_sandbox.main()
    sandbox = run.call_args.args[0]
    config = sandbox.state.settings
    assert config.whatsapp_enabled and not config.conversation_enabled
    assert config.intent_recognizer == "local" and not config.dev_evidence_enabled
    assert isinstance(
        sandbox.state.conversation.evidence, whatsapp_sandbox.AfyaHerEvidenceService
    )
    assert not Settings(_env_file=None).whatsapp_enabled
    monkeypatch.setattr(whatsapp_sandbox, "getpass", lambda prompt: "invalid")
    with pytest.raises(SystemExit, match="country code"):
        whatsapp_sandbox.main()
    run.assert_called_once()
