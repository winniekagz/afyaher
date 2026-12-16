"""Typesense adapter for curated passage indexing and topic-filtered search."""

from collections.abc import Mapping
from typing import Any, Protocol

import typesense
from typesense.exceptions import (
    ObjectAlreadyExists,
    ObjectNotFound,
    TypesenseClientError,
)

from app.core.config import Settings
from app.schemas.educational import Topic
from app.schemas.evidence import EvidencePassage
from app.schemas.knowledge import (
    CuratedPassage,
    KnowledgeSource,
    PassageReviewStatus,
)
from app.services.evidence_passages import (
    from_approved_passage,
    from_typesense_hit,
    to_index_document,
)
from app.services.evidence_passages import (
    passage_content_hash as passage_content_hash,
)
from app.services.evidence_passages import (
    passage_document_id as passage_document_id,
)
from app.services.typesense_schema import collection_schema

# The only full-text field production search queries. Evaluation runners import
# this so measured keyword behaviour cannot drift from the request path.
TEXT_QUERY_BY = "passage"


class TypesenseUnavailable(RuntimeError):
    """Raised for missing configuration or an unavailable Typesense service."""


class InvalidIndexedPassage(RuntimeError):
    """Raised when Typesense returns a malformed or ineligible passage."""


class TypesenseSchemaMismatch(RuntimeError):
    """Raised when an existing versioned collection does not match its schema."""


class SearchStore(Protocol):
    async def search(
        self, query: str, topic: Topic, limit: int
    ) -> list[tuple[dict[str, Any], int]]: ...


def create_typesense_client(settings: Settings) -> typesense.AsyncClient:
    if not settings.typesense_api_key.strip():
        raise TypesenseUnavailable("Typesense is not configured")
    try:
        return typesense.AsyncClient(
            {
                "api_key": settings.typesense_api_key,
                "nodes": [
                    {
                        "host": settings.typesense_host,
                        "port": str(settings.typesense_port),
                        "protocol": settings.typesense_protocol,
                    }
                ],
                "connection_timeout_seconds": settings.typesense_timeout_seconds,
                "num_retries": 0,
            }
        )
    except (TypeError, ValueError) as exc:
        raise TypesenseUnavailable("Typesense is not configured") from exc


class TypesenseKnowledgeStore:
    def __init__(self, client: typesense.AsyncClient, collection: str):
        self.client = client
        self.collection = collection

    async def ensure_collection(self) -> bool:
        """Create the versioned collection if absent; return whether it was created."""
        try:
            existing = await self.client.collections[self.collection].retrieve()
            self._verify_collection_schema(existing)
            return False
        except ObjectNotFound:
            try:
                await self.client.collections.create(collection_schema(self.collection))
                return True
            except ObjectAlreadyExists:
                existing = await self.client.collections[self.collection].retrieve()
                self._verify_collection_schema(existing)
                return False
            except TypesenseClientError as exc:
                raise TypesenseUnavailable("Typesense is unavailable") from exc
        except TypesenseClientError as exc:
            raise TypesenseUnavailable("Typesense is unavailable") from exc

    def _verify_collection_schema(self, existing: Mapping[str, Any]) -> None:
        expected = collection_schema(self.collection)
        if not isinstance(existing, Mapping) or not isinstance(
            existing.get("fields"), list
        ):
            raise TypesenseSchemaMismatch("Collection schema is unreadable")
        actual_fields = {
            field.get("name"): field
            for field in existing["fields"]
            if isinstance(field, Mapping) and isinstance(field.get("name"), str)
        }
        for expected_field in expected["fields"]:
            actual = actual_fields.get(expected_field["name"])
            if actual is None or any(
                actual.get(
                    key, False if key in {"facet", "index", "optional"} else None
                )
                != value
                for key, value in expected_field.items()
                if key != "name"
            ):
                raise TypesenseSchemaMismatch(
                    "Existing collection does not match the versioned schema"
                )
        if existing.get("default_sorting_field") != expected["default_sorting_field"]:
            raise TypesenseSchemaMismatch(
                "Existing collection does not match the versioned schema"
            )

    async def upsert(self, document: dict[str, Any]) -> None:
        try:
            await self.client.collections[self.collection].documents.upsert(document)
        except TypesenseClientError as exc:
            raise TypesenseUnavailable("Typesense is unavailable") from exc

    async def prune_unapproved(self, approved_ids: set[str]) -> int:
        """Remove collection records no longer backed by approved local records."""
        try:
            document_ids: list[str] = []
            page = 1
            while True:
                result = await self.client.collections[
                    self.collection
                ].documents.search(
                    {
                        "q": "*",
                        "query_by": TEXT_QUERY_BY,
                        "filter_by": "approval_status:=approved",
                        "per_page": 250,
                        "page": page,
                        "include_fields": "id",
                    }
                )
                if (
                    not isinstance(result, Mapping)
                    or not isinstance(result.get("hits"), list)
                    or type(result.get("found")) is not int
                ):
                    raise InvalidIndexedPassage("Malformed Typesense response")
                hits = result["hits"]
                for hit in hits:
                    document = hit.get("document") if isinstance(hit, Mapping) else None
                    document_id = (
                        document.get("id") if isinstance(document, Mapping) else None
                    )
                    if not isinstance(document_id, str):
                        raise InvalidIndexedPassage("Malformed Typesense hit")
                    document_ids.append(document_id)
                if page * 250 >= result["found"] or not hits:
                    break
                page += 1

            stale_ids = [
                doc_id for doc_id in document_ids if doc_id not in approved_ids
            ]
            for doc_id in stale_ids:
                await (
                    self.client.collections[self.collection].documents[doc_id].delete()
                )
            return len(stale_ids)
        except TypesenseClientError as exc:
            raise TypesenseUnavailable("Typesense is unavailable") from exc

    async def search(
        self, query: str, topic: Topic, limit: int
    ) -> list[tuple[dict[str, Any], int]]:
        try:
            result = await self.client.collections[self.collection].documents.search(
                {
                    "q": query,
                    "query_by": TEXT_QUERY_BY,
                    "filter_by": (
                        f"topic:={topic.value} && approval_status:="
                        f"{PassageReviewStatus.APPROVED.value}"
                    ),
                    "per_page": limit,
                    "include_fields": (
                        "id,topic,source_id,source_title,source_url,section,passage,"
                        "publication_date,approved_at,approval_status,content_hash"
                    ),
                }
            )
        except TypesenseClientError as exc:
            raise TypesenseUnavailable("Typesense is unavailable") from exc

        if not isinstance(result, Mapping) or not isinstance(result.get("hits"), list):
            raise InvalidIndexedPassage("Malformed Typesense response")
        hits: list[tuple[dict[str, Any], int]] = []
        for hit in result["hits"]:
            if not isinstance(hit, Mapping):
                raise InvalidIndexedPassage("Malformed Typesense hit")
            document = hit.get("document")
            score = hit.get("text_match")
            if not isinstance(document, dict) or type(score) is not int:
                raise InvalidIndexedPassage("Malformed Typesense hit")
            hits.append((document, score))
        return hits


def make_index_document(
    record: CuratedPassage, source: KnowledgeSource
) -> dict[str, Any]:
    """Approved manifest -> canonical passage -> unchanged Typesense v2 document."""
    return to_index_document(from_approved_passage(record, source), source)


def validate_search_hit(
    document: dict[str, Any],
    score: int,
    sources: Mapping[str, KnowledgeSource],
    topic: Topic,
    approved_passages: Mapping[str, CuratedPassage],
) -> EvidencePassage:
    """Untrusted Typesense hit -> current canonical snapshot, never API DTO."""
    try:
        if not isinstance(document, Mapping) or type(score) is not int or score < 0:
            raise ValueError("Malformed hit or ranking score")
        return from_typesense_hit(document, sources, topic, approved_passages)
    except ValueError:
        raise InvalidIndexedPassage(
            "Indexed passage failed provenance validation"
        ) from None
