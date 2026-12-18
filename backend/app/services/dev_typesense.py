"""Isolated development Typesense collection (ADR-01 + ADR-03, experimental).

Holds only synthetic fixtures and development sources the owner has marked
``search_index_permitted``. It is a separate collection with a separate name
pattern (``afyaher_dev_*``), carries no approval fields, and is never queried by
the production path. Typesense stores search text, IDs, hashes and optional
embeddings; answers always quote the LOCAL validated ``DevPassage``, never text
returned by the search engine.

Three query modes over the same documents:
- keyword:  BM25-style text match on ``search_text`` (Typesense's own ranking).
- semantic: nearest neighbours of the query embedding (cosine distance).
- hybrid:   both, merged by Typesense rank fusion; ``alpha`` weights the vector
            side (0 = keyword only, 1 = vector only).
"""

import asyncio
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import typesense
from typesense.exceptions import ObjectNotFound, TypesenseClientError

from app.core.config import Settings
from app.schemas.dev_evidence import DEV_SCOPE, DevPassage, DevSource
from app.schemas.educational import Topic
from app.services.dev_retrieval import (
    SECTION_HINTS,
    DevHit,
    is_no_derivatives,
    source_allowed,
)
from app.services.embeddings import EmbeddingInfo, OllamaEmbedder
from app.services.query_understanding import Intent
from app.services.typesense_store import (
    TypesenseUnavailable,
    create_typesense_client,
)

DEV_COLLECTION_PATTERN = re.compile(r"afyaher_dev_[a-z0-9_]+")
QUERY_BY = "search_text"
DEFAULT_ALPHA = 0.5
_INCLUDE = "id,source_id,topics,content_hash,scope"


class DevCollectionError(ValueError):
    """Wrong collection name, unpermitted source or incompatible embeddings."""


@dataclass(frozen=True)
class DevSearchResult:
    hits: list[DevHit]
    rejected: int  # hits that failed local provenance checks (never shown)


def check_dev_collection_name(name: str, production_collection: str) -> None:
    if name == production_collection or not DEV_COLLECTION_PATTERN.fullmatch(name):
        raise DevCollectionError(
            "Development collections must be named afyaher_dev_<name> and must "
            "not be the configured production collection"
        )


def is_synthetic(source: DevSource) -> bool:
    return (
        source.id.startswith("synthetic-")
        and (source.url.host or "").endswith(".invalid")
        and source.licence == "Synthetic fixture"
    )


# Version-of-record checks and attribution in docs/knowledge-base/DEV_INDEX.md.
CC_BY = "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)"
CLEARED_ARTICLES = {
    "pmc9964744-pcos-review": (
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC9964744/",
        "Polycystic Ovary Syndrome: Etiology, Current Management, "
        "and Future Therapeutics",
        "Singh, Pal, Shubham, Sarma, Verma, Marotta & Kumar (2023), "
        "doi:10.3390/jcm12041454",
    ),
    "tog2025-ovarian-torsion": (
        "https://doi.org/10.1111/tog.12985",
        "Ovarian torsion: a modern approach to management",
        "Bailey, Moore, De & Holland (2025), doi:10.1111/tog.12985",
    ),
    "ghafari2025-pcos-review": (
        "https://doi.org/10.1016/j.endmts.2025.100228",
        "The last update on polycystic ovary syndrome (PCOS), "
        "diagnosis criteria, and novel treatment",
        "Ghafari, Maftoohi, Samarin, Barani, Banimohammad & Samie (2025), "
        "doi:10.1016/j.endmts.2025.100228",
    ),
}


def index_permitted(source: DevSource) -> bool:
    """A local flag alone cannot clear a new article or a different licence."""
    if is_synthetic(source):
        return True
    if is_no_derivatives(source):
        return source_allowed(source)
    record = CLEARED_ARTICLES.get(source.id)
    if not record or not source.search_index_permitted:
        return False
    url, title, attribution = record
    return (
        str(source.url) == url
        and source.title == title
        and source.licence == CC_BY
        and attribution in source.publisher
        and CC_BY in source.publisher
        and "Selected excerpts, reformatted for local search." in source.publisher
    )


def dev_collection_schema(name: str, embedding: EmbeddingInfo | None) -> dict:
    fields: list[dict[str, Any]] = [
        {"name": "source_id", "type": "string", "facet": True},
        {"name": "topics", "type": "string[]", "facet": True},
        {"name": "audience", "type": "string", "facet": True},
        {"name": "scope", "type": "string", "facet": True},
        {"name": "section", "type": "string"},
        {"name": QUERY_BY, "type": "string"},
        {"name": "content_hash", "type": "string", "index": False, "optional": True},
    ]
    metadata: dict[str, Any] = {"scope": DEV_SCOPE}
    if embedding is not None:
        fields.append(
            {"name": "embedding", "type": "float[]", "num_dim": embedding.dimensions}
        )
        metadata |= {
            "embedding_model": embedding.model,
            "embedding_digest": embedding.digest,
            "embedding_dimensions": embedding.dimensions,
        }
    return {"name": name, "fields": fields, "metadata": metadata}


def dev_documents(
    passages: Sequence[DevPassage],
    sources: Mapping[str, DevSource],
    vectors: Sequence[Sequence[float]] | None = None,
) -> list[dict[str, Any]]:
    documents = []
    for i, passage in enumerate(passages):
        source = sources.get(passage.source_id)
        if source is None or not index_permitted(source):
            raise DevCollectionError(
                f"{passage.source_id} is not cleared for the development index"
            )
        document = {
            "id": passage.id,
            "source_id": passage.source_id,
            "topics": [t.value for t in passage.topics],
            "audience": source.audience.value,
            "scope": DEV_SCOPE,
            "section": passage.section,
            QUERY_BY: passage.search_text,
            "content_hash": passage.content_hash,
        }
        if vectors is not None:
            document["embedding"] = list(vectors[i])
        documents.append(document)
    return documents


def embedding_text(passage: DevPassage) -> str:
    """What is embedded for a document: the same expanded text keyword search uses."""
    return passage.search_text


async def rebuild_dev_collection(
    client: typesense.AsyncClient,
    name: str,
    production_collection: str,
    documents: list[dict[str, Any]],
    embedding: EmbeddingInfo | None,
) -> None:
    check_dev_collection_name(name, production_collection)
    try:
        try:
            await client.collections[name].delete()
        except ObjectNotFound:
            pass
        await client.collections.create(dev_collection_schema(name, embedding))
        results = await client.collections[name].documents.import_(
            documents, {"action": "upsert"}
        )
    except TypesenseClientError as error:
        raise TypesenseUnavailable("Typesense is unavailable") from error
    if any(not r.get("success") for r in results):
        raise DevCollectionError("Some documents failed to index")


class DevTypesenseRetriever:
    """Search the development collection; validate every hit against local data."""

    def __init__(
        self,
        client: typesense.AsyncClient,
        name: str,
        production_collection: str,
        passages: Sequence[DevPassage],
    ) -> None:
        check_dev_collection_name(name, production_collection)
        self.client = client
        self.name = name
        self.passages = {p.id: p for p in passages}

    async def check_embedding(self, info: EmbeddingInfo) -> None:
        """Refuse query vectors from a different model build than the index's."""
        try:
            metadata = (await self.client.collections[self.name].retrieve()).get(
                "metadata"
            ) or {}
        except TypesenseClientError as error:
            raise TypesenseUnavailable("Typesense is unavailable") from error
        if (
            metadata.get("scope") != DEV_SCOPE
            or metadata.get("embedding_model") != info.model
            or metadata.get("embedding_digest") != info.digest
            or metadata.get("embedding_dimensions") != info.dimensions
        ):
            raise DevCollectionError("Index and query embedding models differ")

    async def search(
        self,
        topic: Topic,
        intents: tuple[Intent, ...],
        limit: int,
        text: str | None = None,
        vector: Sequence[float] | None = None,
        alpha: float = DEFAULT_ALPHA,
        audience: str | None = None,
    ) -> DevSearchResult:
        if text is None and vector is None:
            raise ValueError("text, vector or both are required")
        filters = [f"topics:=[{topic.value}]", f"scope:={DEV_SCOPE}"]
        if audience:
            filters.append(f"audience:={audience}")
        params: dict[str, Any] = {
            "collection": self.name,
            "q": text if text is not None else "*",
            "filter_by": " && ".join(filters),
            "per_page": limit,
            "include_fields": _INCLUDE,
        }
        if text is not None:
            params["query_by"] = QUERY_BY
        if vector is not None:
            numbers = ",".join(f"{v:.7g}" for v in vector)
            k = f"k:{limit}"
            weight = f", alpha:{alpha}" if text is not None else ""
            params["vector_query"] = f"embedding:([{numbers}], {k}{weight})"
        try:
            # multi_search sends the long vector in a POST body, not a URL.
            response = await self.client.multi_search.perform(
                {"searches": [params]}, {}
            )
        except TypesenseClientError as error:
            raise TypesenseUnavailable("Typesense is unavailable") from error
        results = response.get("results") if isinstance(response, Mapping) else None
        if not isinstance(results, list) or len(results) != 1:
            raise TypesenseUnavailable("Malformed Typesense response")
        result = results[0]
        if "error" in result or not isinstance(result.get("hits"), list):
            raise TypesenseUnavailable("Typesense search failed")
        return self._validate(result["hits"], topic, intents)

    def _validate(
        self, raw_hits: list, topic: Topic, intents: tuple[Intent, ...]
    ) -> DevSearchResult:
        hints = tuple(h for i in intents for h in SECTION_HINTS.get(i, ()))
        hits: list[DevHit] = []
        rejected = 0
        total = len(raw_hits)
        for rank, raw in enumerate(raw_hits):
            document = raw.get("document") if isinstance(raw, Mapping) else None
            passage = (
                self.passages.get(document.get("id"))
                if isinstance(document, Mapping)
                else None
            )
            # Untrusted hit -> the local record, only if everything still matches.
            if (
                passage is None
                or document.get("content_hash") != passage.content_hash
                or document.get("source_id") != passage.source_id
                or document.get("scope") != DEV_SCOPE
                or topic not in passage.topics
            ):
                rejected += 1
                continue
            section = passage.section.casefold()
            # Typesense scores are not comparable across modes; rank order is
            # what the answer builder uses, so the score is rank-derived.
            hits.append(
                DevHit(
                    passage,
                    round(float(total - rank), 4),
                    any(h in section for h in hints),
                )
            )
        return DevSearchResult(hits, rejected)


async def search_development_typesense(
    settings: Settings,
    passages: Sequence[DevPassage],
    topic: Topic,
    question: str,
    search_text: str,
    intents: tuple[Intent, ...],
    limit: int,
) -> list[DevHit]:
    """The configured experimental strategy, end to end. Raises
    TypesenseUnavailable / EmbeddingUnavailable / DevCollectionError; callers
    fail closed. The question is sent only to local services and not stored."""
    strategy = settings.dev_retrieval_strategy
    client = create_typesense_client(settings)
    try:
        retriever = DevTypesenseRetriever(
            client,
            settings.dev_typesense_collection,
            settings.typesense_collection,
            passages,
        )
        vector = None
        if strategy in {"typesense_semantic", "typesense_hybrid"}:
            embedder = OllamaEmbedder(
                settings.ollama_base_url,
                settings.embedding_model,
                settings.ollama_timeout_seconds,
            )
            info = await asyncio.to_thread(embedder.info)
            await retriever.check_embedding(info)
            vector = await asyncio.to_thread(embedder.embed_query, question)
        result = await retriever.search(
            topic,
            intents,
            limit,
            text=None if strategy == "typesense_semantic" else search_text,
            vector=vector,
        )
        if result.rejected:
            # A stale or tampered index entry: refuse the whole result.
            raise DevCollectionError("Indexed passage failed provenance checks")
        return result.hits
    finally:
        await client.api_call.aclose()
