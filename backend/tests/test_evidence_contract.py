"""T-01 regression tests: fictional metadata and non-medical text only.

Approval-shaped records here are isolated test inputs, never real clinical
approvals and never written to the application's source registry or manifest.
"""

import asyncio
import builtins
import io
import json
import logging
from datetime import UTC, date, datetime
from hashlib import sha256
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import ValidationError

from app.api.v1 import knowledge as knowledge_api
from app.core.config import Settings
from app.main import create_app
from app.schemas.educational import Topic
from app.schemas.evidence import EvidencePassage
from app.schemas.knowledge import CuratedPassage, KnowledgeSource, SourcePassage
from app.services.citations import CitationError, resolve_citations
from app.services.evidence import EvidenceStatus, assess_provenance
from app.services.evidence_passages import (
    EvidencePassageError,
    from_approved_passage,
    from_legacy_passage,
    metadata_fingerprint,
)
from app.services.knowledge_search import search_approved_knowledge
from app.services.typesense_store import (
    InvalidIndexedPassage,
    TypesenseKnowledgeStore,
    make_index_document,
    passage_document_id,
    validate_search_hit,
)
from tests.test_knowledge import ELIGIBLE, make_source


@pytest.fixture
def material():
    source = KnowledgeSource.model_validate(make_source(**ELIGIBLE))
    record = CuratedPassage(
        source_id=source.id,
        topic=source.topic,
        section="Fictional archive shelf",
        passage="Copper lanterns rest beside a fictional ledger.",
        publication_date=date(2026, 1, 1),
        review_status="approved",
        approved_at=datetime(2026, 12, 1, 9, tzinfo=UTC),
        reviewer_qualification="Fictional test reviewer; no clinical approval",
    )
    candidate = from_approved_passage(record, source)
    return source, record, candidate


def resolve(candidate, source, record, ids=None):
    return resolve_citations(
        [candidate.id] if ids is None else ids,
        [candidate],
        {source.id: source},
        {passage_document_id(record): record},
        topic=Topic.PCOS,
    )


def test_hash_identity_remains_byte_compatible_with_v2(material):
    source, record, candidate = material
    content_hash = sha256(record.passage.encode()).hexdigest()
    old_content = "\0".join((source.id, "pcos", record.section, content_hash))
    assert (
        candidate.id == f"{source.id}-p-{sha256(old_content.encode()).hexdigest()[:24]}"
    )
    assert candidate.content_hash == content_hash
    assert candidate.source_version == metadata_fingerprint(source)
    assert candidate.approval.record_hash == metadata_fingerprint(record)
    assert candidate.approval.reviewer_qualification == record.reviewer_qualification
    assert candidate.section == record.section
    assert candidate.publication_date == record.publication_date
    assert "score" not in EvidencePassage.model_fields
    assert not hasattr(candidate, "can_generate")


def test_valid_hash_id_resolves_only_authoritative_source_metadata(material):
    source, record, candidate = material
    references = resolve(candidate, source, record)
    assert [reference.id for reference in references] == [source.id]
    assert references[0].title == source.title
    assert references[0].publisher == source.publisher
    assert references[0].url == source.url
    assert (
        resolve(candidate, source, record, [candidate.id, candidate.id]) == references
    )


def test_unknown_and_every_single_character_id_mutation_fail_closed(material):
    source, record, candidate = material
    for index, char in enumerate(candidate.id):
        mutated_id = (
            candidate.id[:index]
            + ("a" if char != "a" else "b")
            + candidate.id[index + 1 :]
        )
        with pytest.raises(CitationError):
            resolve(candidate, source, record, [mutated_id])
    for unknown in ("unknown", f"{source.id}-p0", "", None):
        with pytest.raises(CitationError):
            resolve(candidate, source, record, [unknown])


@pytest.mark.parametrize(
    "change",
    [
        {"id": "unknown-p-" + "0" * 24},
        {"source_id": "other-source"},
        {"topic": Topic.OVARIAN_CYSTS},
        {"section": "Wrong shelf"},
        {"text": "An altered fictional ledger."},
        {"text": " Copper lanterns rest beside a fictional ledger."},
        {"content_hash": "0" * 64},
        {"source_version": "0" * 64},
        {"publication_date": date(2025, 1, 1)},
        {"approval": None},
    ],
)
def test_mutated_or_incomplete_canonical_passages_never_resolve(material, change):
    source, record, candidate = material
    forged = candidate.model_copy(update=change)
    with pytest.raises(CitationError):
        resolve(forged, source, record)
    result = assess_provenance(
        Topic.PCOS, [forged], {source.id: source}, {candidate.id: record}
    )
    assert result.status is EvidenceStatus.INVALID_EVIDENCE
    assert result.candidates == ()


@pytest.mark.parametrize("field", list(EvidencePassage.model_fields))
def test_missing_canonical_metadata_is_rejected(material, field):
    data = material[2].model_dump()
    data.pop(field)
    with pytest.raises(ValidationError):
        EvidencePassage.model_validate(data)


def test_both_passage_and_nested_approval_are_immutable(material):
    candidate = material[2]
    with pytest.raises(ValidationError):
        candidate.text = "A changed ledger."
    with pytest.raises(ValidationError):
        candidate.approval.reviewer_qualification = "A changed fixture reviewer"


@pytest.mark.parametrize(
    "change",
    [
        {"publication_date": date(2026, 2, 1)},
        {"last_verified_date": date(2026, 2, 1)},
        {"title": "Revised fictional registry version"},
        {"authorization_reference": "https://example.org/revised-permission"},
    ],
)
def test_stale_registry_snapshot_is_rejected_at_citation_time(material, change):
    source, record, candidate = material
    revised = source.model_copy(update=change)
    with pytest.raises(CitationError):
        resolve(candidate, revised, record)
    fresh = from_approved_passage(record, revised)
    assert fresh.id == candidate.id  # v2 identity remains content/location based.
    assert fresh.source_version != candidate.source_version
    assert resolve(fresh, revised, record)


@pytest.mark.parametrize(
    "change",
    [
        {
            "review_status": "rejected",
            "approved_at": None,
            "reviewer_qualification": None,
        },
        {"approved_at": datetime(2026, 12, 2, 9, tzinfo=UTC)},
        {"reviewer_qualification": "Different fictional reviewer"},
        {"publication_date": date(2026, 2, 1)},
        {"passage": "A new version of the fictional ledger."},
    ],
)
def test_revoked_or_revised_manifest_invalidates_retrieved_snapshot(material, change):
    source, record, candidate = material
    revised = CuratedPassage.model_validate(record.model_dump() | change)
    # Keep the old key deliberately: a malicious/stale mapping cannot repair an ID.
    with pytest.raises(CitationError):
        resolve_citations(
            [candidate.id],
            [candidate],
            {source.id: source},
            {candidate.id: revised},
            topic=Topic.PCOS,
        )
    with pytest.raises(CitationError):
        resolve_citations(
            [candidate.id], [candidate], {source.id: source}, {}, topic=Topic.PCOS
        )


@pytest.mark.parametrize(
    "change",
    [
        {"clinical_review_status": "rejected", "ingestion_status": "metadata_only"},
        {"ingestion_permission": "prohibited", "ingestion_status": "metadata_only"},
        {"ingestion_status": "metadata_only"},
        {"content_scope": "development_only"},
        {"evidence_type": "synthetic_fixture", "content_scope": "development_only"},
        {"license": None},
    ],
)
def test_revoked_ineligible_and_synthetic_sources_fail_closed(material, change):
    source, record, candidate = material
    try:
        changed_source = KnowledgeSource.model_validate(source.model_dump() | change)
    except ValidationError:
        # Missing mandatory permission metadata deliberately bypasses construction
        # to exercise defensive revalidation of corrupted authoritative models.
        changed_source = source.model_copy(update=change)
    with pytest.raises(CitationError):
        resolve(candidate, changed_source, record)


def test_duplicate_and_mixed_batches_are_rejected_in_full(material):
    source, record, candidate = material
    for items in (
        [candidate, candidate],
        [candidate, candidate.model_copy(update={"source_id": "unknown"})],
    ):
        with pytest.raises(CitationError):
            resolve_citations(
                [candidate.id],
                items,
                {source.id: source},
                {candidate.id: record},
                topic=Topic.PCOS,
            )
        result = assess_provenance(
            Topic.PCOS, items, {source.id: source}, {candidate.id: record}
        )
        assert result.status is EvidenceStatus.INVALID_EVIDENCE
        assert result.candidates == ()


def test_empty_and_valid_provenance_never_authorize_an_answer(material):
    source, record, candidate = material
    assert (
        assess_provenance(Topic.PCOS, [], {}, {}).status
        is EvidenceStatus.INSUFFICIENT_EVIDENCE
    )
    assert resolve_citations([], [], {}, {}, topic=Topic.PCOS) == []
    result = assess_provenance(
        Topic.PCOS, iter([candidate]), {source.id: source}, {candidate.id: record}
    )
    assert result.status is EvidenceStatus.SUPPORT_ASSESSMENT_REQUIRED
    assert result.candidates == (candidate,)
    assert result.candidates[0] is not candidate
    assert not hasattr(result, "can_generate")


def test_legacy_conversion_is_explicit_and_requires_exact_approved_record(material):
    source, record, candidate = material
    legacy = SourcePassage(
        id=f"{source.id}-p7",
        source_id=source.id,
        topic=source.topic,
        position=7,
        text=record.passage,
    )
    assert from_legacy_passage(legacy, record, source) == candidate
    with pytest.raises(CitationError):
        resolve(legacy, source, record)
    for change in ({"id": f"{source.id}-p8"}, {"text": "Unapproved fixture prose."}):
        with pytest.raises(EvidencePassageError):
            from_legacy_passage(legacy.model_copy(update=change), record, source)


@pytest.mark.parametrize(
    "key",
    [
        "id",
        "topic",
        "source_id",
        "source_title",
        "source_url",
        "section",
        "passage",
        "approved_at",
        "approval_status",
        "content_hash",
    ],
)
def test_missing_index_metadata_is_rejected(material, key):
    source, record, candidate = material
    document = make_index_document(record, source)
    document.pop(key)
    with pytest.raises(InvalidIndexedPassage):
        validate_search_hit(
            document, 1, {source.id: source}, Topic.PCOS, {candidate.id: record}
        )


@pytest.mark.parametrize(
    "change",
    [
        {"id": "unknown"},
        {"source_id": "other-source"},
        {"passage": "Modified prose"},
        {"approved_at": True},
        {"approval_status": "pending_review"},
        {"publication_date": None},
        {"publication_date": 0},
        {"source_url": "https://evil.invalid"},
    ],
)
def test_tampered_index_hit_is_not_repaired(material, change):
    source, record, candidate = material
    with pytest.raises(InvalidIndexedPassage):
        validate_search_hit(
            make_index_document(record, source) | change,
            1,
            {source.id: source},
            Topic.PCOS,
            {candidate.id: record},
        )


def test_index_flag_cannot_override_current_approval_or_source_mapping(material):
    source, record, candidate = material
    document = make_index_document(record, source)
    revoked = CuratedPassage.model_validate(
        record.model_dump()
        | {
            "review_status": "pending_review",
            "approved_at": None,
            "reviewer_qualification": None,
        }
    )
    for records in ({}, {candidate.id: revoked}, {"wrong-key": record}):
        with pytest.raises(InvalidIndexedPassage):
            validate_search_hit(document, 1, {source.id: source}, Topic.PCOS, records)


@pytest.mark.parametrize("score", [True, -1, 1.5, "1"])
def test_malformed_ranking_does_not_enter_evidence(material, score):
    source, record, candidate = material
    with pytest.raises(InvalidIndexedPassage):
        validate_search_hit(
            make_index_document(record, source),
            score,
            {source.id: source},
            Topic.PCOS,
            {candidate.id: record},
        )


def sdk_fixture(document):
    client = MagicMock()
    client.api_call.aclose = AsyncMock()
    collection = client.collections.__getitem__.return_value
    collection.documents.search = AsyncMock(
        return_value={
            "hits": [
                {
                    "document": document,
                    "text_match": 31,
                }
            ]
        }
    )
    return client, collection


def test_actual_typesense_adapter_to_citation_boundary(material):
    source, record, candidate = material
    document = make_index_document(record, source)
    client, collection = sdk_fixture(document)
    store = TypesenseKnowledgeStore(client, "afyaher_knowledge_v2")
    raw_hits = asyncio.run(store.search("fictional copper", Topic.PCOS, 3))
    canonical = [
        validate_search_hit(
            doc, score, {source.id: source}, Topic.PCOS, {candidate.id: record}
        )
        for doc, score in raw_hits
    ]
    assert canonical == [candidate]
    assert (
        resolve_citations(
            [document["id"]],
            canonical,
            {source.id: source},
            {candidate.id: record},
            topic=Topic.PCOS,
        )[0].url
        == source.url
    )
    response = asyncio.run(
        search_approved_knowledge(
            "fictional copper",
            Topic.PCOS,
            {source.id: source},
            {candidate.id: record},
            store,
        )
    )
    assert response.status == "candidates_found"
    assert response.evidence_sufficiency == "not_assessed"
    assert response.passages[0].id == candidate.id
    assert "source_version" not in response.passages[0].model_dump()
    params = collection.documents.search.await_args.args[0]
    assert params["filter_by"] == "topic:=pcos && approval_status:=approved"


@pytest.mark.parametrize("hits", [None, [{}], [{"document": {}, "text_match": "bad"}]])
def test_sdk_malformed_hits_fail_closed(hits):
    client = MagicMock()
    client.collections.__getitem__.return_value.documents.search = AsyncMock(
        return_value={"hits": hits}
    )
    store = TypesenseKnowledgeStore(client, "afyaher_knowledge_v2")
    with pytest.raises(InvalidIndexedPassage):
        asyncio.run(store.search("fictional", Topic.PCOS, 2))


def test_request_path_runs_the_canonical_provenance_gate(
    material, tmp_path, monkeypatch
):
    source, record, candidate = material
    registries = tmp_path / "sources"
    registries.mkdir()
    (registries / "pcos.json").write_text(
        json.dumps({"topic": "pcos", "sources": [source.model_dump(mode="json")]})
    )
    manifest = tmp_path / "passages.json"
    manifest.write_text(json.dumps({"passages": [record.model_dump(mode="json")]}))
    monkeypatch.setattr(knowledge_api, "SOURCES_DIR", registries)
    monkeypatch.setattr(knowledge_api, "APPROVED_PASSAGES_FILE", manifest)
    client, collection = sdk_fixture(make_index_document(record, source))
    monkeypatch.setattr(knowledge_api, "create_typesense_client", lambda _: client)

    async def post():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(Settings(_env_file=None))),
            base_url="http://test",
        ) as http:
            return await http.post(
                "/api/v1/knowledge/search",
                json={"topic": "pcos", "question": "fictional copper"},
            )

    response = asyncio.run(post())
    assert response.status_code == 200
    assert response.json()["passages"][0]["id"] == candidate.id
    # Two individually valid copies must fail at the batch gate, not get silently
    # deduplicated. This exercises the actual store, route and provenance resolver.
    hit = {"document": make_index_document(record, source), "text_match": 31}
    collection.documents.search.return_value = {"hits": [hit, hit]}
    response = asyncio.run(post())
    assert response.status_code == 503
    assert response.json()["passages"] == []
    assert response.json()["status"] == "retrieval_unavailable"


def test_canonical_checks_do_not_log_print_or_access_files(
    material, monkeypatch, caplog, capsys
):
    source, record, candidate = material

    def forbidden(*_args, **_kwargs):
        pytest.fail("Canonical provenance must not access files")

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", forbidden)
        patch.setattr(io, "open", forbidden)
        with caplog.at_level(logging.DEBUG):
            assert resolve(candidate, source, record)
    assert not caplog.records
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
