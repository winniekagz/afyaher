"""Optional local-LLM query rewriting (first model step, 17 Dec 2026).

A local Ollama chat model turns an everyday question ("if one ovary is removed
do I age early") into search terms a medical article would use ("unilateral
oophorectomy", "age at menopause") and one question type. Its output is used
only to search and to choose sentences. It is never shown to the user, never
becomes an answer, and any failure, timeout or odd output is ignored, leaving
the rule-based path unchanged. Off by default (``QUERY_REWRITER=off``).

Only loopback hosts are accepted, so question text never leaves the machine.
"""

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.schemas.educational import Topic
from app.services.query_understanding import Intent

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_TERMS = 8
TERM = re.compile(r"^[a-z0-9][a-z0-9 '\-]{0,39}$")
TOPIC_NAMES = {
    Topic.PCOS: "polycystic ovary syndrome (PCOS)",
    Topic.OVARIAN_CYSTS: "ovarian cysts",
    Topic.OVARIAN_TORSION: "ovarian torsion",
    Topic.UTERINE_FIBROIDS: "uterine fibroids",
}
QUESTION_TYPES = [i.value for i in Intent] + ["other"]

SYSTEM = (
    "You help a search engine for a women's health education service. Rewrite "
    "the user's everyday question about {topic} as up to 8 short search terms "
    "that a medical review article would use, and name the question type. "
    "Return JSON only. Do not answer the question. Do not give advice. Do not "
    "add facts that are not implied by the question."
)


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search_terms: list[str] = Field(max_length=MAX_TERMS)
    question_type: str


@dataclass(frozen=True)
class Rewrite:
    terms: tuple[str, ...]
    intent: Intent | None


Transport = Callable[[str, bytes, float], bytes]


def _urllib_post(url: str, body: bytes, timeout: float) -> bytes:
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def parse(raw: str) -> Rewrite | None:
    """Validate one model reply; anything unexpected gives None."""
    try:
        reply = _Reply.model_validate_json(raw)
    except ValidationError:
        return None
    terms: list[str] = []
    for term in reply.search_terms:
        clean = " ".join(term.casefold().split())
        if TERM.fullmatch(clean) and clean not in terms:
            terms.append(clean)
    intent = (
        Intent(reply.question_type)
        if reply.question_type in {i.value for i in Intent}
        else None
    )
    if not terms and intent is None:
        return None
    return Rewrite(tuple(terms[:MAX_TERMS]), intent)


class OllamaRewriter:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float = 6.0,
        transport: Transport = _urllib_post,
    ) -> None:
        if urlparse(base_url).hostname not in LOOPBACK_HOSTS:
            raise ValueError("Ollama must run on this machine (loopback)")
        self.url = base_url.rstrip("/") + "/api/chat"
        self.model = model
        self.timeout = timeout
        self.transport = transport

    def rewrite(self, question: str, topic: Topic) -> Rewrite | None:
        """Never raises; returns None when the model is unavailable or unusable."""
        body = json.dumps(
            {
                "model": self.model,
                "stream": False,
                "format": {
                    "type": "object",
                    "properties": {
                        "search_terms": {
                            "type": "array",
                            "items": {"type": "string"},
                            "maxItems": MAX_TERMS,
                        },
                        "question_type": {"type": "string", "enum": QUESTION_TYPES},
                    },
                    "required": ["search_terms", "question_type"],
                },
                "options": {"temperature": 0, "seed": 7},
                "messages": [
                    {
                        "role": "system",
                        "content": SYSTEM.format(topic=TOPIC_NAMES[topic]),
                    },
                    {"role": "user", "content": question},
                ],
            }
        ).encode()
        try:
            data = json.loads(self.transport(self.url, body, self.timeout))
            content = data["message"]["content"]
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ):
            return None
        return parse(content) if isinstance(content, str) else None
