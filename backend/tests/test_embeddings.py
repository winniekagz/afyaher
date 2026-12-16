"""Ollama embedding client: no network; responses are faked."""

import math

import pytest

from app.services.embeddings import EmbeddingUnavailable, OllamaEmbedder, preprocess


def embedder(monkeypatch, reply):
    sent = []
    e = OllamaEmbedder("http://127.0.0.1:11434", "nomic-embed-text")

    def fake(path, payload=None):
        sent.append((path, payload))
        return reply(path, payload) if callable(reply) else reply

    monkeypatch.setattr(e, "_request", fake)
    return e, sent


@pytest.mark.parametrize(
    "url", ["http://10.0.0.5:11434", "https://ollama.example.com", "file:///tmp/x"]
)
def test_only_loopback_hosts_are_accepted(url):
    with pytest.raises(EmbeddingUnavailable):
        OllamaEmbedder(url, "nomic-embed-text")


def test_documents_and_queries_get_their_task_prefix_and_same_cleanup(monkeypatch):
    e, sent = embedder(
        monkeypatch,
        lambda _p, payload: {"embeddings": [[0.1, 0.2]] * len(payload["input"])},
    )
    e.embed_documents(["  pear   blight \n spreads "])
    e.embed_query("does it\tspread?")
    assert sent[0][1]["input"] == ["search_document: pear blight spreads"]
    assert sent[1][1]["input"] == ["search_query: does it spread?"]
    assert preprocess(" a \n b ") == "a b"


def test_unknown_model_family_gets_no_prefix():
    assert OllamaEmbedder("http://localhost:1", "other-model").query_prefix == ""


@pytest.mark.parametrize(
    "reply",
    [
        {"embeddings": []},
        {"embeddings": [[0.1, 0.2], [0.1]]},
        {"embeddings": [[0.1, math.nan], [0.1, 0.2]]},
        {"embeddings": [["x", 0.2], [0.1, 0.2]]},
        {"nothing": True},
    ],
)
def test_malformed_embeddings_are_refused(monkeypatch, reply):
    e, _ = embedder(monkeypatch, reply)
    with pytest.raises(EmbeddingUnavailable):
        e.embed_documents(["one", "two"])


def test_info_requires_the_model_to_be_installed(monkeypatch):
    e, _ = embedder(
        monkeypatch, {"models": [{"name": "llama3.2:latest", "digest": "x"}]}
    )
    with pytest.raises(EmbeddingUnavailable):
        e.info()


def test_info_reports_digest_and_measured_dimensions(monkeypatch):
    def reply(path, payload):
        if path == "/api/tags":
            return {"models": [{"name": "nomic-embed-text:latest", "digest": "abc"}]}
        return {"embeddings": [[0.0] * 768]}

    e, _ = embedder(monkeypatch, reply)
    info = e.info()
    assert (info.digest, info.dimensions) == ("abc", 768)


def test_network_errors_do_not_echo_the_text(monkeypatch):
    e = OllamaEmbedder("http://127.0.0.1:9", "nomic-embed-text", timeout=0.5)
    with pytest.raises(EmbeddingUnavailable) as error:
        e.embed_query("SENSITIVE QUESTION")
    assert "SENSITIVE" not in str(error.value)
