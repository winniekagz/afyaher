"""Explicit adapters between approval records, Typesense v2 and internal evidence.

No I/O, logging, medical sufficiency decisions or approval writes occur here.
The registry and manifest, never index approval flags, are authoritative.
"""

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, time
from hashlib import sha256

from pydantic import BaseModel

from app.schemas.educational import Topic
from app.schemas.evidence import ApprovalProvenance, EvidencePassage
from app.schemas.knowledge import (
    CuratedPassage,
    KnowledgeSource,
    PassageReviewStatus,
    SourcePassage,
)
from app.services.knowledge import is_eligible_for_production_retrieval


class EvidencePassageError(ValueError):
    """Safe provenance failure; never includes passage text or private metadata."""


def passage_content_hash(passage: str) -> str:
    return sha256(passage.encode("utf-8")).hexdigest()


def passage_document_id(record: CuratedPassage) -> str:
    """Preserve the deployed v2 identity algorithm exactly."""
    content = "\0".join(
        (
            record.source_id,
            record.topic.value,
            record.section,
            passage_content_hash(record.passage),
        )
    )
    return f"{record.source_id}-p-{sha256(content.encode('utf-8')).hexdigest()[:24]}"


def metadata_fingerprint(record: BaseModel) -> str:
    encoded = json.dumps(
        record.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return sha256(encoded.encode("utf-8")).hexdigest()


def epoch(value: date | datetime) -> int:
    if not isinstance(value, datetime):
        value = datetime.combine(value, time.min, tzinfo=UTC)
    return int(value.timestamp())


def from_approved_passage(
    record: CuratedPassage, source: KnowledgeSource
) -> EvidencePassage:
    # model_copy/model_construct and nested mutation can bypass Pydantic checks.
    if not isinstance(record, CuratedPassage) or not isinstance(
        source, KnowledgeSource
    ):
        raise EvidencePassageError("Approval or source record has the wrong type")
    try:
        checked_record = CuratedPassage.model_validate(
            record.model_dump(warnings=False), strict=True
        )
        checked_source = KnowledgeSource.model_validate(
            source.model_dump(warnings=False), strict=True
        )
    except ValueError:
        raise EvidencePassageError("Approval or source metadata is invalid") from None
    if checked_record != record or checked_source != source:
        raise EvidencePassageError("Approval or source metadata is not canonical")
    if checked_record.review_status is not PassageReviewStatus.APPROVED:
        raise EvidencePassageError("Passage is not approved")
    if not is_eligible_for_production_retrieval(checked_source):
        raise EvidencePassageError("Source is not eligible for production retrieval")
    if (
        checked_record.source_id != checked_source.id
        or checked_record.topic is not checked_source.topic
    ):
        raise EvidencePassageError("Passage source metadata is inconsistent")
    if (
        checked_record.approved_at is None
        or checked_record.reviewer_qualification is None
    ):
        raise EvidencePassageError("Approval provenance is missing")
    return EvidencePassage(
        id=passage_document_id(checked_record),
        source_id=checked_source.id,
        topic=checked_record.topic,
        section=checked_record.section,
        text=checked_record.passage,
        content_hash=passage_content_hash(checked_record.passage),
        source_version=metadata_fingerprint(checked_source),
        publication_date=checked_record.publication_date,
        approval=ApprovalProvenance(
            approved_at=checked_record.approved_at,
            reviewer_qualification=checked_record.reviewer_qualification,
            record_hash=metadata_fingerprint(checked_record),
        ),
    )


def to_index_document(
    passage: EvidencePassage, source: KnowledgeSource
) -> dict[str, object]:
    """Project an approved snapshot onto the existing v2 storage format."""
    document: dict[str, object] = {
        "id": passage.id,
        "topic": passage.topic.value,
        "source_id": passage.source_id,
        "source_title": source.title,
        "source_url": str(source.url),
        "section": passage.section,
        "passage": passage.text,
        "approved_at": epoch(passage.approval.approved_at),
        "approval_status": PassageReviewStatus.APPROVED.value,
        "content_hash": passage.content_hash,
    }
    if passage.publication_date is not None:
        document["publication_date"] = epoch(passage.publication_date)
    return document


def from_typesense_hit(
    document: Mapping[str, object],
    sources: Mapping[str, KnowledgeSource],
    topic: Topic,
    approved_passages: Mapping[str, CuratedPassage],
) -> EvidencePassage:
    """Exact v2 wire comparison, enriched from current authority, not the index."""
    passage_id = document.get("id")
    if not isinstance(passage_id, str):
        raise EvidencePassageError("Indexed passage identifier is missing")
    record = approved_passages.get(passage_id)
    if record is None:
        raise EvidencePassageError("Indexed passage has no current approval")
    source = sources.get(record.source_id)
    if source is None:
        raise EvidencePassageError("Approved passage source is missing")
    expected = from_approved_passage(record, source)
    if expected.id != passage_id or expected.source_id != record.source_id:
        raise EvidencePassageError("Approval mapping is inconsistent")
    if expected.topic is not topic:
        raise EvidencePassageError("Indexed passage topic is inconsistent")
    expected_document = to_index_document(expected, source)
    if any(
        type(document.get(key)) is not type(value) or document.get(key) != value
        for key, value in expected_document.items()
    ) or (
        "publication_date" in document and "publication_date" not in expected_document
    ):
        raise EvidencePassageError("Indexed passage failed provenance validation")
    return expected


def validate_evidence_passage(
    passage: EvidencePassage,
    sources: Mapping[str, KnowledgeSource],
    approved_passages: Mapping[str, CuratedPassage],
    topic: Topic,
) -> EvidencePassage:
    """Re-check a retrieved snapshot against current source/approval records."""
    checked = EvidencePassage.model_validate(
        passage.model_dump(warnings=False), strict=True
    )
    source = sources.get(checked.source_id)
    record = approved_passages.get(checked.id)
    if source is None or record is None:
        raise EvidencePassageError("Passage source or current approval is missing")
    expected = from_approved_passage(record, source)
    if checked.topic is not topic or checked != expected:
        raise EvidencePassageError("Passage differs from its current approved version")
    return checked


def from_legacy_passage(
    passage: SourcePassage, record: CuratedPassage, source: KnowledgeSource
) -> EvidencePassage:
    """Explicit positional-to-canonical conversion with an actual approval record.

    A positional ID alone can never establish approval or infer a section. The
    caller must supply the exact reviewed record; no record is manufactured.
    """
    checked = SourcePassage.model_validate(
        passage.model_dump(warnings=False), strict=True
    )
    expected = from_approved_passage(record, source)
    if (
        checked.id != f"{source.id}-p{checked.position}"
        or checked.source_id != expected.source_id
        or checked.topic is not expected.topic
        or checked.text != expected.text
    ):
        raise EvidencePassageError("Legacy passage differs from approved material")
    return expected
