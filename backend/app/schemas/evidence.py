"""Canonical internal passage snapshots, not public API or approval records."""

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.schemas.educational import Topic
from app.schemas.knowledge import MAX_PASSAGE_CHARS, SourceId

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ExactText = Annotated[
    str, StringConstraints(min_length=1, max_length=MAX_PASSAGE_CHARS)
]


class ApprovalProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    approved_at: datetime
    reviewer_qualification: Annotated[str, StringConstraints(min_length=1)]
    record_hash: Sha256

    @field_validator("approved_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Approval timestamp must include a timezone")
        return value

    @field_validator("reviewer_qualification")
    @classmethod
    def require_reviewer(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Reviewer qualification is required")
        return value


class EvidencePassage(BaseModel):
    """An immutable candidate; validation against current authority is still required.

    source_version is a local registry-metadata fingerprint, not a fabricated
    publisher revision. Approval provenance is copied only from the manifest.
    section identifies the location supported by the existing v2 collection.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    id: SourceId
    source_id: SourceId
    topic: Topic
    section: Annotated[str, StringConstraints(min_length=1)]
    text: ExactText
    content_hash: Sha256
    source_version: Sha256
    publication_date: date | None
    approval: ApprovalProvenance

    @field_validator("section", "text")
    @classmethod
    def reject_blank_without_normalising(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Passage text and location must not be blank")
        return value
