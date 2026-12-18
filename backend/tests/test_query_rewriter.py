"""Local-model query rewriting, with a fake Ollama transport (no model needed)."""

import asyncio
import json

import pytest

from app.core.config import Settings
from app.schemas.educational import EducationalRequest, Topic
from app.services import questions
from app.services.query_rewriter import OllamaRewriter, Rewrite, parse
from app.services.query_understanding import Intent, understand_question

URL = "http://127.0.0.1:11434"


def fake(reply: object, record: list | None = None):
    def transport(url, body, timeout):
        if record is not None:
            record.append((url, json.loads(body), timeout))
        if isinstance(reply, Exception):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return json.dumps({"message": {"content": content}}).encode()

    return transport


def test_sends_question_to_local_chat_with_schema_and_no_randomness():
    calls: list = []
    rewriter = OllamaRewriter(
        URL,
        "llama3.2",
        transport=fake(
            {"search_terms": ["menopause"], "question_type": "complications"}, calls
        ),
    )
    result = rewriter.rewrite("do I age early", Topic.OVARIAN_CYSTS)
    assert result == Rewrite(("menopause",), Intent.COMPLICATIONS)
    url, body, _ = calls[0]
    assert url == URL + "/api/chat"
    assert body["options"]["temperature"] == 0
    assert body["format"]["required"] == ["search_terms", "question_type"]
    assert "Do not answer the question" in body["messages"][0]["content"]
    assert body["messages"][1] == {"role": "user", "content": "do I age early"}


def test_refuses_a_remote_ollama():
    with pytest.raises(ValueError):
        OllamaRewriter("http://ollama.example.com:11434", "llama3.2")


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        {"search_terms": "menopause", "question_type": "complications"},
        {"search_terms": ["x"] * 9, "question_type": "other"},
        {"search_terms": [], "question_type": "other"},
        {"search_terms": ["<script>", "drop table;"], "question_type": "made-up"},
        {"search_terms": ["a"], "question_type": "other", "answer": "You are fine"},
        OSError("connection refused"),
        TimeoutError(),
    ],
)
def test_unusable_or_failed_replies_give_nothing(reply):
    rewriter = OllamaRewriter(URL, "llama3.2", transport=fake(reply))
    assert rewriter.rewrite("question", Topic.PCOS) is None


def test_terms_are_cleaned_and_deduplicated():
    result = parse(
        json.dumps(
            {
                "search_terms": [
                    "  Unilateral  Oophorectomy ",
                    "unilateral oophorectomy",
                    "AMH!",
                ],
                "question_type": "unknown",
            }
        )
    )
    assert result == Rewrite(("unilateral oophorectomy",), None)


def run_with(
    monkeypatch, rewrite, question="is it bad if my ovary goes", setting="ollama"
):
    monkeypatch.setattr(OllamaRewriter, "rewrite", lambda self, q, t: rewrite)
    request = EducationalRequest(topic=Topic.OVARIAN_TORSION, question=question)
    settings = Settings(_env_file=None, query_rewriter=setting)
    base = understand_question(request)
    return base, asyncio.run(questions._with_rewrite(base, request, settings))


def test_model_terms_extend_search_and_fill_a_missing_type(monkeypatch):
    base, rewritten = run_with(
        monkeypatch, Rewrite(("unilateral oophorectomy",), Intent.COMPLICATIONS)
    )
    assert rewritten.search_text.startswith(base.search_text)
    assert "oophorectomy" in rewritten.search_text.split()
    assert rewritten.intents == (base.intents or (Intent.COMPLICATIONS,))


def test_rule_types_are_kept_when_present(monkeypatch):
    base, rewritten = run_with(
        monkeypatch,
        Rewrite(("x",), Intent.LIFESTYLE),
        question="How is ovarian torsion treated?",
    )
    assert rewritten.intents == base.intents == (Intent.TREATMENT,)


def test_off_or_failed_rewriter_changes_nothing(monkeypatch):
    base, off = run_with(monkeypatch, Rewrite(("y",), None), setting="off")
    assert off == base
    base, failed = run_with(monkeypatch, None)
    assert failed == base
