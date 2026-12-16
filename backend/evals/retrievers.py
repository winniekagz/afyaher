"""Retrieval adapters under evaluation.

keyword    the in-process development retriever (deterministic; runs in CI).
typesense  the production search engine and query field, against an ISOLATED
           evaluation collection whose documents carry no approval fields.
"""

import re
from collections.abc import Mapping
from typing import Any

import typesense
from typesense.exceptions import ObjectNotFound, TypesenseClientError

from app.schemas.knowledge import ContentScope
from app.services.retrieval import retrieve
from app.services.typesense_store import TEXT_QUERY_BY
from evals.dataset import RetrievalDataset

EVAL_COLLECTION_PATTERN = re.compile(r"afyaher_eval_[a-z0-9_]+")
DEFAULT_EVAL_COLLECTION = "afyaher_eval_synthetic_v1"


class EvalCollectionError(ValueError):
    """The requested collection is not a dedicated evaluation collection."""


def keyword_search(
    dataset: RetrievalDataset, query: str, limit: int
) -> tuple[str, ...]:
    results = retrieve(
        query,
        dataset.topic,
        dataset.registry,
        dataset.passage_sets,
        scope=ContentScope.DEVELOPMENT_ONLY,
        limit=limit,
    )
    return tuple(r.passage.id for r in results)


def check_eval_collection_name(name: str, production_collection: str) -> None:
    """Refuse anything that could be, or be confused with, a real collection."""
    if name == production_collection or not EVAL_COLLECTION_PATTERN.fullmatch(name):
        raise EvalCollectionError(
            "Evaluation collections must be named afyaher_eval_<name> and must "
            "not be the configured production collection"
        )


def eval_collection_schema(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "fields": [
            {"name": "source_id", "type": "string", "facet": True},
            {"name": TEXT_QUERY_BY, "type": "string"},
        ],
    }


def eval_documents(dataset: RetrievalDataset) -> list[dict[str, str]]:
    return [
        {"id": p.id, "source_id": p.source_id, TEXT_QUERY_BY: p.text}
        for passage_set in dataset.passage_sets
        for p in passage_set.passages
    ]


async def rebuild_eval_collection(
    client: typesense.AsyncClient,
    name: str,
    production_collection: str,
    documents: list[dict[str, str]],
) -> None:
    check_eval_collection_name(name, production_collection)
    try:
        await client.collections[name].delete()
    except ObjectNotFound:
        pass
    await client.collections.create(eval_collection_schema(name))
    for document in documents:
        await client.collections[name].documents.upsert(document)


async def typesense_search(
    client: typesense.AsyncClient,
    name: str,
    query: str,
    limit: int,
    extra_params: Mapping[str, Any] | None = None,
) -> tuple[str, ...]:
    params: dict[str, Any] = {
        "q": query,
        "query_by": TEXT_QUERY_BY,
        "per_page": limit,
        "include_fields": "id",
    }
    params.update(extra_params or {})
    result = await client.collections[name].documents.search(params)
    if not isinstance(result, Mapping) or not isinstance(result.get("hits"), list):
        raise TypesenseClientError("Malformed Typesense response")
    ids: list[str] = []
    for hit in result["hits"]:
        document = hit.get("document") if isinstance(hit, Mapping) else None
        if not isinstance(document, Mapping) or not isinstance(document.get("id"), str):
            raise TypesenseClientError("Malformed Typesense hit")
        ids.append(document["id"])
    return tuple(ids)
