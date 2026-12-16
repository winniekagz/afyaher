import asyncio
import json
from types import SimpleNamespace

import pytest
from typesense.exceptions import ObjectNotFound, TypesenseClientError

from evals.dataset import DATASETS_DIR, load_dataset
from evals.retrievers import (
    EvalCollectionError,
    check_eval_collection_name,
    eval_collection_schema,
    eval_documents,
    rebuild_eval_collection,
    typesense_search,
)
from evals.run_retrieval import BASELINES_DIR, evaluate_keyword, main

DATASET = load_dataset(DATASETS_DIR / "synthetic_v1")
PRODUCTION = "afyaher_knowledge_v2"


def test_keyword_report_matches_committed_baseline():
    """Regression gate: retrieval changes must update the baseline deliberately."""
    baseline = json.loads(
        (BASELINES_DIR / "retrieval_keyword_synthetic_v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert evaluate_keyword(DATASET) == baseline


def test_keyword_report_is_deterministic():
    assert evaluate_keyword(DATASET) == evaluate_keyword(DATASET)


def test_report_never_contains_query_text():
    serialized = json.dumps(evaluate_keyword(DATASET))
    assert all(q.query not in serialized for q in DATASET.queries)


def test_cli_writes_report(tmp_path, capsys):
    output = tmp_path / "report.json"
    assert main(["--retriever", "keyword", "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == evaluate_keyword(DATASET)
    assert "no_answer_accuracy" in capsys.readouterr().out


@pytest.mark.parametrize(
    "name",
    [PRODUCTION, "afyaher_knowledge_v3", "eval_x", "afyaher_eval_", "afyaher_eval_X"],
)
def test_collection_guard_rejects_non_eval_names(name):
    with pytest.raises(EvalCollectionError):
        check_eval_collection_name(name, PRODUCTION)


def test_collection_guard_rejects_eval_name_configured_as_production():
    with pytest.raises(EvalCollectionError):
        check_eval_collection_name("afyaher_eval_x", "afyaher_eval_x")


def test_eval_documents_carry_no_approval_fields():
    documents = eval_documents(DATASET)
    assert len(documents) == 40
    assert {key for d in documents for key in d} == {"id", "source_id", "passage"}
    fields = {f["name"] for f in eval_collection_schema("afyaher_eval_x")["fields"]}
    assert "approval_status" not in fields and "approved_at" not in fields


class _FakeDocuments:
    def __init__(self, response=None):
        self.upserted = []
        self.response = response

    async def upsert(self, document):
        self.upserted.append(document)

    async def search(self, params):
        self.params = params
        return self.response


class _FakeCollection:
    def __init__(self, documents, exists=True):
        self.documents = documents
        self.exists = exists
        self.deleted = False

    async def delete(self):
        if not self.exists:
            raise ObjectNotFound("missing")
        self.deleted = True


class _FakeCollections:
    def __init__(self, collection):
        self.collection = collection
        self.created = []
        self.accessed = []

    def __getitem__(self, name):
        self.accessed.append(name)
        return self.collection

    async def create(self, schema):
        self.created.append(schema)


def _client(response=None, exists=True):
    collection = _FakeCollection(_FakeDocuments(response), exists)
    return SimpleNamespace(collections=_FakeCollections(collection))


def test_rebuild_refuses_production_collection_before_any_call():
    client = _client()
    with pytest.raises(EvalCollectionError):
        asyncio.run(rebuild_eval_collection(client, PRODUCTION, PRODUCTION, []))
    assert client.collections.accessed == [] and client.collections.created == []


@pytest.mark.parametrize("exists", [True, False])
def test_rebuild_recreates_eval_collection(exists):
    client = _client(exists=exists)
    docs = eval_documents(DATASET)[:2]
    asyncio.run(rebuild_eval_collection(client, "afyaher_eval_x", PRODUCTION, docs))
    assert client.collections.collection.deleted is exists
    assert client.collections.created[0]["name"] == "afyaher_eval_x"
    assert client.collections.collection.documents.upserted == docs


def test_typesense_search_uses_production_query_field_and_returns_ids():
    client = _client({"hits": [{"document": {"id": "a"}}, {"document": {"id": "b"}}]})
    ids = asyncio.run(typesense_search(client, "afyaher_eval_x", "ferry", 5))
    assert ids == ("a", "b")
    params = client.collections.collection.documents.params
    assert params["query_by"] == "passage" and params["per_page"] == 5


@pytest.mark.parametrize(
    "response",
    [None, {}, {"hits": "x"}, {"hits": [{"document": {}}]}, {"hits": ["bad"]}],
)
def test_typesense_search_rejects_malformed_responses(response):
    with pytest.raises(TypesenseClientError):
        asyncio.run(typesense_search(_client(response), "afyaher_eval_x", "q", 5))


def test_typesense_search_passes_extra_parameters_without_overriding_defaults():
    client = _client({"hits": []})
    asyncio.run(
        typesense_search(
            client, "afyaher_eval_x", "q", 3, {"drop_tokens_mode": "left_to_right"}
        )
    )
    params = client.collections.collection.documents.params
    assert params["drop_tokens_mode"] == "left_to_right"
    assert params["query_by"] == "passage" and params["per_page"] == 3


def test_query_modes_strip_framing_and_fall_back_when_empty():
    from evals.compare_queries import QUERY_MODES

    assert QUERY_MODES["raw"]("How often does it turn?") == "How often does it turn?"
    assert QUERY_MODES["content"]("How often does the lamp turn?") == "often lamp turn"
    assert QUERY_MODES["content"]("what is it?") == "what is it?"
