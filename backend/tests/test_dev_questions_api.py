"""ADR-01 development answers through POST /api/v1/questions.

The library here is fictional text written in a temporary folder; the real
local library in backend/.local/ is never read by tests.
"""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.dev_evidence import DevSource
from app.services import questions
from app.services.dev_retrieval import DevHit
from app.services.dev_sources import build_passages
from app.services.dev_typesense import DevCollectionError
from app.services.embeddings import EmbeddingUnavailable
from app.services.typesense_store import TypesenseUnavailable

SOURCE = DevSource.model_validate(
    {
        "id": "fictional-pcos-notes",
        "topics": ["pcos"],
        "title": "Fictional PCOS notes",
        "publisher": "Fictional Press",
        "url": "https://example.invalid/pcos",
        "licence": "CC BY 4.0",
        "retrieved_on": "2026-12-16",
        "file": "notes.txt",
        "format": "text",
    }
)
SECTIONS = [
    ("Introduction", "PCOS is a lantern condition of the harbour district."),
    ("Causes", "The exact cause of PCOS is unknown, but harbour winds contribute."),
    ("Treatment", "PCOS is treated with 50 mg of lantern oil per day."),
]


def write_library(path, sources=(SOURCE,)):
    path.write_text(
        json.dumps(
            {
                "scope": "development_unreviewed",
                "passages": [
                    p.model_dump(mode="json") for p in build_passages(SOURCE, SECTIONS)
                ],
                "sources": [s.model_dump(mode="json") for s in sources],
            }
        ),
        "utf-8",
    )


def client_for(library, enabled=True):
    settings = Settings(
        _env_file=None, dev_evidence_enabled=enabled, dev_passages_path=library
    )
    return TestClient(create_app(settings))


@pytest.fixture(autouse=True)
def fresh_cache():
    questions._dev_cache.clear()
    yield
    questions._dev_cache.clear()


def ask(client, question, topic="pcos"):
    return client.post("/api/v1/questions", json={"topic": topic, "question": question})


def test_flag_off_by_default():
    assert Settings(_env_file=None).dev_evidence_enabled is False


def test_flag_off_never_reads_the_library(tmp_path):
    with client_for(tmp_path / "missing.json", enabled=False) as client:
        data = ask(client, "What causes PCOS?").json()
    assert data["status"] == "insufficient_evidence"


def test_flag_on_returns_labelled_development_answer(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    with client_for(library) as client:
        response = ask(client, "What causes PCOS?")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["status"] == "answered"
    assert data["grounding"] == "development_unreviewed"
    assert data["reason"] == "development_evidence_unreviewed"
    assert data["key_points"][0]["text"].startswith("The exact cause of PCOS")
    assert all(c["review_status"] == "not_reviewed" for c in data["citations"])
    assert all(c["approved_at"] is None for c in data["citations"])


def test_dose_question_never_answers_with_a_dose(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    with client_for(library) as client:
        data = ask(client, "How is PCOS treated?").json()
    texts = [p["text"] for p in data.get("key_points", [])]
    assert not any("mg" in t for t in texts)


@pytest.mark.parametrize(
    ("question", "status"),
    [
        ("I fainted and I am bleeding heavily with PCOS", "urgent_guidance"),
        ("How much metformin should I take for my PCOS?", "out_of_scope"),
    ],
)
def test_safety_screen_still_runs_first(tmp_path, question, status):
    library = tmp_path / "dev.json"
    write_library(library)
    with client_for(library) as client:
        assert ask(client, question).json()["status"] == status


def test_no_matching_sentences_is_insufficient(tmp_path):
    library = tmp_path / "dev.json"
    write_library(library)
    with client_for(library) as client:
        data = ask(client, "Does PCOS affect zebra migration patterns?").json()
    assert data["status"] == "insufficient_evidence"


@pytest.mark.parametrize("broken", ["missing", "not json", "no sources"])
def test_broken_library_fails_closed(tmp_path, broken):
    library = tmp_path / "dev.json"
    if broken == "not json":
        library.write_text("not json", "utf-8")
    elif broken == "no sources":
        write_library(library, sources=())
    with client_for(library) as client:
        response = ask(client, "What causes PCOS?")
    assert response.status_code == 503
    assert response.json()["status"] == "service_unavailable"


# --- ADR-03 experimental retrieval strategies ---------------------------------


def test_memory_is_the_default_strategy():
    assert Settings(_env_file=None).dev_retrieval_strategy == "memory"


def strategy_client(library, strategy):
    settings = Settings(
        _env_file=None,
        dev_evidence_enabled=True,
        dev_passages_path=library,
        dev_retrieval_strategy=strategy,
    )
    return TestClient(create_app(settings))


@pytest.mark.parametrize(
    "error",
    [
        TypesenseUnavailable("down"),
        EmbeddingUnavailable("down"),
        DevCollectionError("Index and query embedding models differ"),
        TimeoutError(),
    ],
)
def test_experimental_retrieval_failure_fails_closed(tmp_path, monkeypatch, error):
    library = tmp_path / "dev.json"
    write_library(library)

    async def broken(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(questions, "search_development_typesense", broken)
    with strategy_client(library, "typesense_hybrid") as client:
        response = ask(client, "What causes PCOS?")
    # No silent fallback to another retriever.
    assert response.status_code == 503
    assert response.json()["status"] == "service_unavailable"


def test_experimental_retrieval_feeds_the_same_extractive_builder(
    tmp_path, monkeypatch
):
    library = tmp_path / "dev.json"
    write_library(library)
    seen = {}

    async def fake(settings, passages, topic, question, search_text, intents, limit):
        seen["question"] = question
        return [DevHit(p, 1.0, False) for p in passages]

    monkeypatch.setattr(questions, "search_development_typesense", fake)
    with strategy_client(library, "typesense_hybrid") as client:
        data = ask(client, "What causes PCOS?").json()
    assert seen["question"] == "What causes PCOS?"
    assert data["status"] == "answered"
    assert data["grounding"] == "development_unreviewed"
    assert data["key_points"][0]["text"].startswith("The exact cause of PCOS")
