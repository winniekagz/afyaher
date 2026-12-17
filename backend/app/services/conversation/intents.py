"""Intent recognition: what the user wants to do, not what is medically going on.

Two implementations share one protocol:
- ``LocalIntentRecognizer`` (default): small English rules, no network.
- ``DialogflowRecognizer``: Dialogflow ES ``detectIntent`` over REST. It sends the
  message text to Google, so it is off unless explicitly configured, and the router
  runs the urgent-wording screen before it is ever called. Any failure or timeout
  falls back to the local rules; Dialogflow is never a safety authority.

Recognised intents only steer guided flows. Open-ended questions still go through
the AfyaHer safety screen and evidence service.
"""

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import google.auth
from google.auth.credentials import Credentials
from google.auth.transport import Response
from google.auth.transport.requests import Request

from app.schemas.conversation import IntentName
from app.schemas.educational import Topic
from app.services.conversation.state import Step
from app.services.query_understanding import TOPIC_PATTERNS

# Topics offered in the guided menu, in menu order (fibroids is deferred, M3 brief).
MENU_TOPICS: tuple[Topic, ...] = (
    Topic.PCOS,
    Topic.OVARIAN_CYSTS,
    Topic.OVARIAN_TORSION,
)


@dataclass(frozen=True)
class Intent:
    name: IntentName
    topic: Topic | None = None
    source: str = "local"


class IntentRecognizer(Protocol):
    async def recognize(
        self, text: str, step: Step, conversation_id: str
    ) -> Intent: ...


GREETING = re.compile(
    r"^(?:hi|hello|hey|hiya|habari|jambo|good (?:morning|afternoon|evening)|start)\b"
)
HELP = re.compile(r"^(?:help|\?|what can you do|how does (?:this|it) work)\b")
MENU = re.compile(r"^(?:menu|topics?|back|restart|main menu|0)$")
# "STOP" is reserved by WhatsApp/Twilio for opting out, so it is not used here.
GOODBYE = re.compile(r"^(?:bye|goodbye|thanks|thank you|ok thanks|done)\b")


def _words(text: str) -> int:
    return len(text.split())


def topic_in(text: str) -> Topic | None:
    """The single menu topic a message names, or None when zero or several."""
    found = [topic for topic in MENU_TOPICS if TOPIC_PATTERNS[topic].search(text)]
    return found[0] if len(found) == 1 else None


class LocalIntentRecognizer:
    async def recognize(self, text: str, step: Step, conversation_id: str) -> Intent:
        return self.recognize_sync(text, step)

    def recognize_sync(self, text: str, step: Step) -> Intent:
        norm = unicodedata.normalize("NFKC", text).casefold().strip()
        norm = re.sub(r"[!.]+$", "", norm).strip()
        topic = topic_in(norm)
        # Social phrases only when nothing else is asked ("hello, what is PCOS?"
        # is a question, not a greeting).
        social = _words(norm) <= 4 and "?" not in norm and topic is None
        if MENU.match(norm):
            return Intent(IntentName.MENU)
        if social and GREETING.match(norm):
            return Intent(IntentName.GREETING)
        if HELP.match(norm):
            return Intent(IntentName.HELP)
        if social and GOODBYE.match(norm):
            return Intent(IntentName.GOODBYE)
        if step == Step.AWAITING_TOPIC and norm in {"1", "2", "3"}:
            return Intent(IntentName.SELECT_TOPIC, MENU_TOPICS[int(norm) - 1])
        short = _words(norm) <= 4
        if short and topic and "?" not in norm:
            return Intent(IntentName.SELECT_TOPIC, topic)
        if _words(norm) >= 3 or "?" in norm:
            return Intent(IntentName.ASK_QUESTION, topic)
        return Intent(IntentName.FALLBACK)


Transport = Callable[[str, bytes, dict[str, str], float], bytes]


def _urllib_post(
    url: str, body: bytes, headers: dict[str, str], timeout: float
) -> bytes:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return response.read(65_536)


class DialogflowUnavailable(Exception):
    pass


DIALOGFLOW_HOST = "https://dialogflow.googleapis.com"
DIALOGFLOW_SCOPE = "https://www.googleapis.com/auth/dialogflow"
PROJECT_ID = re.compile(r"^[a-z][a-z0-9-]{4,29}$")


class DialogflowRecognizer:
    """Dialogflow ES agent whose intent display names equal ``IntentName`` values.

    The agent may return a ``topic`` parameter for ``select_topic``; it is accepted
    only if it is a menu topic. The session id is the opaque conversation id, never
    a phone number. A temporary manual token overrides lazy, refreshable ADC.
    """

    def __init__(
        self,
        project_id: str,
        access_token: str = "",
        timeout_seconds: float = 3.0,
        min_confidence: float = 0.5,
        transport: Transport = _urllib_post,
        fallback: LocalIntentRecognizer | None = None,
    ):
        if not PROJECT_ID.match(project_id):
            raise ValueError("invalid Dialogflow project id")
        self.project_id = project_id
        self._token = access_token.strip()
        self._credentials: Credentials | None = None
        self._auth_lock = threading.Lock()
        self.timeout_seconds = timeout_seconds
        self.min_confidence = min_confidence
        self._transport = transport
        self._fallback = fallback or LocalIntentRecognizer()

    async def recognize(self, text: str, step: Step, conversation_id: str) -> Intent:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._detect, text, step, conversation_id),
                timeout=self.timeout_seconds + 0.5,
            )
        except (DialogflowUnavailable, TimeoutError):
            return self._fallback.recognize_sync(text, step)

    def _authorize(self, url: str, headers: dict[str, str], deadline: float) -> None:
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
            return

        def bounded_request(
            url: str,
            method: str = "GET",
            body: bytes | None = None,
            headers: dict[str, str] | None = None,
            timeout: float | None = None,
            **kwargs: Any,
        ) -> Response:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            # Google transport debug records can include headers and bodies.
            logger = logging.getLogger("google.auth.transport.requests")
            if logger.isEnabledFor(logging.DEBUG):
                logger.setLevel(logging.INFO)
            request = Request()
            try:
                return request(
                    url,
                    method,
                    body,
                    headers,
                    min(timeout or remaining, remaining),
                    **kwargs,
                )
            finally:
                request.session.close()

        # Only discovery and refresh need serialization. Never hold the lock
        # during detectIntent or retry a message after a failed POST.
        if not self._auth_lock.acquire(timeout=self.timeout_seconds):
            raise TimeoutError
        try:
            if time.monotonic() >= deadline:
                raise TimeoutError
            if self._credentials is None:
                self._credentials, _ = google.auth.default(
                    scopes=[DIALOGFLOW_SCOPE], request=bounded_request
                )
            self._credentials.before_request(bounded_request, "POST", url, headers)
            if not self._credentials.token or not headers.get("authorization"):
                raise DialogflowUnavailable("missing authorization")
        except Exception:
            # Provider exceptions can contain credential data.
            raise DialogflowUnavailable("authentication failed") from None
        finally:
            self._auth_lock.release()

    def _detect(self, text: str, step: Step, conversation_id: str) -> Intent:
        # ES allows 36 characters. The internal WhatsApp HMAC id is longer.
        if len(conversation_id) > 36:
            conversation_id = hashlib.sha256(conversation_id.encode()).hexdigest()[:36]
        url = (
            f"{DIALOGFLOW_HOST}/v2/projects/{self.project_id}/agent/sessions/"
            f"{quote(conversation_id, safe='')}:detectIntent"
        )
        body = json.dumps(
            {"queryInput": {"text": {"text": text, "languageCode": "en"}}}
        ).encode()
        headers = {"Content-Type": "application/json; charset=utf-8"}
        timeout = self.timeout_seconds
        deadline = time.monotonic() + timeout
        try:
            self._authorize(url, headers, deadline)
            if not self._token:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    raise TimeoutError
            raw = self._transport(url, body, headers, timeout)
            result = json.loads(raw)["queryResult"]
        except (OSError, urllib.error.URLError, ValueError, KeyError, TypeError):
            # Error details can include request data; do not keep them.
            raise DialogflowUnavailable("detectIntent failed") from None
        return self._map(result, text, step)

    def _map(self, result: object, text: str, step: Step) -> Intent:
        if not isinstance(result, dict):
            raise DialogflowUnavailable("unexpected response")
        intent = result.get("intent") or {}
        name = intent.get("displayName") if isinstance(intent, dict) else None
        confidence = result.get("intentDetectionConfidence", 0.0)
        if (
            not isinstance(confidence, (int, float))
            or confidence < self.min_confidence
            or name not in IntentName._value2member_map_
        ):
            return self._fallback.recognize_sync(text, step)
        recognised = IntentName(name)
        topic = None
        parameters = result.get("parameters")
        value = parameters.get("topic") if isinstance(parameters, dict) else None
        if isinstance(value, str) and value in {t.value for t in MENU_TOPICS}:
            topic = Topic(value)
        if recognised == IntentName.SELECT_TOPIC and topic is None:
            topic = topic_in(unicodedata.normalize("NFKC", text).casefold())
            if topic is None:
                return Intent(IntentName.MENU, source="dialogflow")
        return Intent(recognised, topic, source="dialogflow")
