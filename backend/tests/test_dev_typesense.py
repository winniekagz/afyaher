"""Development Typesense collection: fake client, fictional passages."""

import asyncio

import pytest
from typesense.exceptions import TypesenseClientError

from app.schemas.dev_evidence import DevSource
from app.schemas.educational import Topic
from app.services.dev_sources import build_passages
from app.services.dev_typesense import (
    CC_BY,
    CLEARED_ARTICLES,
    DevCollectionError,
    DevTypesenseRetriever,
    check_dev_collection_name,
    dev_collection_schema,
    dev_documents,
    index_permitted,
)
from app.services.embeddings import EmbeddingInfo
from app.services.query_understanding import Intent
from app.services.typesense_store import TypesenseUnavailable

PRODUCTION = "afyaher_knowledge_v2"
INFO = EmbeddingInfo("nomic-embed-text", "digest-1", 3)


def source(id_, url="https://example.invalid/x", licence="Synthetic fixture", **extra):
    return DevSource.model_validate(
        {
            "id": id_,
            "topics": ["pcos"],
            "title": "T",
            "publisher": "P",
            "url": url,
            "licence": licence,
            "retrieved_on": "2026-12-16",
            "file": "f",
            "format": "text",
        }
        | extra
    )


SYNTHETIC = source("synthetic-orchard")
PASSAGES = build_passages(
    SYNTHETIC, [("Spread", "PCOS travels on the wind."), ("Pruning", "Cut branches.")]
)


@pytest.mark.parametrize(
    "name", [PRODUCTION, "afyaher_eval_x", "dev_x", "afyaher_dev_X"]
)
def test_collection_name_must_be_development_and_not_production(name):
    with pytest.raises(DevCollectionError):
        check_dev_collection_name(name, PRODUCTION)


def test_index_permission_needs_synthetic_or_explicit_owner_flag():
    real = source("statpearls-x", url="https://ncbi.example.org/x", licence="CC BY")
    assert index_permitted(SYNTHETIC)
    assert not index_permitted(real)
    assert not index_permitted(real.model_copy(update={"search_index_permitted": True}))
    # A synthetic-looking id on a real URL is not synthetic.
    assert not index_permitted(source("synthetic-x", url="https://real.example.org/x"))
    with pytest.raises(DevCollectionError):
        dev_documents(build_passages(real, [("A", "PCOS text.")]), {real.id: real})


def test_schema_records_embedding_model_digest_and_dimensions():
    schema = dev_collection_schema("afyaher_dev_t", INFO)
    assert schema["metadata"] == {
        "scope": "development_unreviewed",
        "embedding_model": "nomic-embed-text",
        "embedding_digest": "digest-1",
        "embedding_dimensions": 3,
    }
    assert {"name": "embedding", "type": "float[]", "num_dim": 3} in schema["fields"]
    assert "embedding" not in str(dev_collection_schema("afyaher_dev_t", None))


class FakeClient:
    def __init__(self, hits=None, metadata=None, fail=False):
        self.params = None
        self._hits = hits
        self._metadata = metadata
        self._fail = fail
        outer = self

        class Collection:
            async def retrieve(self):
                return {"metadata": outer._metadata}

        class Collections(dict):
            def __getitem__(self, _):
                return Collection()

        class Multi:
            async def perform(self, body, _common):
                if outer._fail:
                    raise TypesenseClientError("down")
                outer.params = body["searches"][0]
                return {"results": [{"hits": outer._hits}]}

        self.collections = Collections()
        self.multi_search = Multi()


def doc(passage, **change):
    return {
        "document": {
            "id": passage.id,
            "source_id": passage.source_id,
            "content_hash": passage.content_hash,
            "scope": "development_unreviewed",
        }
        | change
    }


def search(client, **kwargs):
    retriever = DevTypesenseRetriever(client, "afyaher_dev_t", PRODUCTION, PASSAGES)
    return asyncio.run(retriever.search(Topic.PCOS, (Intent.CAUSES,), 5, **kwargs))


def test_hits_are_replaced_by_validated_local_passages():
    client = FakeClient([doc(PASSAGES[0]), doc(PASSAGES[1])])
    result = search(client, text="wind")
    assert [h.passage for h in result.hits] == PASSAGES
    assert result.rejected == 0


@pytest.mark.parametrize(
    "change",
    [
        {"content_hash": "0" * 64},
        {"id": "unknown-p-1"},
        {"scope": "production"},
        {"source_id": "synthetic-other"},
    ],
)
def test_tampered_or_unknown_hits_are_rejected(change):
    result = search(FakeClient([doc(PASSAGES[0], **change)]), text="wind")
    assert result.hits == [] and result.rejected == 1


def test_query_modes_build_the_right_typesense_request():
    client = FakeClient([])
    search(client, text="wind")
    assert client.params["query_by"] == "search_text"
    assert "vector_query" not in client.params
    assert "topics:=[pcos]" in client.params["filter_by"]
    search(client, vector=[0.1, 0.2, 0.3])
    assert client.params["q"] == "*" and "query_by" not in client.params
    assert "alpha" not in client.params["vector_query"]
    search(client, text="wind", vector=[0.1, 0.2, 0.3], alpha=0.5)
    assert "alpha:0.5" in client.params["vector_query"]
    search(client, text="wind", audience="public")
    assert "audience:=public" in client.params["filter_by"]


def test_service_failure_is_unavailable():
    with pytest.raises(TypesenseUnavailable):
        search(FakeClient(fail=True), text="wind")


@pytest.mark.parametrize(
    "metadata",
    [
        None,
        {
            "scope": "development_unreviewed",
            "embedding_model": "nomic-embed-text",
            "embedding_digest": "other",
            "embedding_dimensions": 3,
        },
    ],
)
def test_query_embeddings_from_another_model_build_are_refused(metadata):
    retriever = DevTypesenseRetriever(
        FakeClient(metadata=metadata), "afyaher_dev_t", PRODUCTION, PASSAGES
    )
    with pytest.raises(DevCollectionError):
        asyncio.run(retriever.check_embedding(INFO))


@pytest.mark.parametrize("article", CLEARED_ARTICLES)
def test_clearance_bound_to_article_and_attribution(article):
    url, title, credit = CLEARED_ARTICLES[article]
    cleared = source(
        article,
        url=url,
        title=title,
        licence=CC_BY,
        publisher=(
            f"{credit} | {CC_BY} | Selected excerpts, reformatted for local search."
        ),
        search_index_permitted=True,
    )
    assert index_permitted(cleared)
    for change in (
        {"licence": "CC BY-NC-ND 4.0"},
        {"publisher": "no credit"},
        {"search_index_permitted": False},
        {"title": "different work"},
        {"url": "https://my.clevelandclinic.org/"},
    ):
        assert not index_permitted(cleared.model_copy(update=change))
