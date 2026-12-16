"""Canonical production provenance checks; no result authorizes generation."""

from collections.abc import Iterable, Mapping
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator

from app.schemas.educational import Topic
from app.schemas.evidence import EvidencePassage
from app.schemas.knowledge import CuratedPassage, KnowledgeSource
from app.services.citations import CitationError, resolve_citations


class EvidenceStatus(StrEnum):
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INVALID_EVIDENCE = "invalid_evidence"
    SUPPORT_ASSESSMENT_REQUIRED = "support_assessment_required"


class EvidenceResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: EvidenceStatus
    candidates: tuple[EvidencePassage, ...] = ()

    @model_validator(mode="after")
    def check_candidates(self) -> "EvidenceResult":
        if bool(self.candidates) != (
            self.status is EvidenceStatus.SUPPORT_ASSESSMENT_REQUIRED
        ):
            raise ValueError(
                "Only support_assessment_required must contain candidate passages"
            )
        return self


def assess_provenance(
    topic: Topic,
    retrieved: Iterable[EvidencePassage],
    sources: Mapping[str, KnowledgeSource],
    approved_passages: Mapping[str, CuratedPassage],
) -> EvidenceResult:
    """Reject an invalid batch in full, including uncited/low-ranked candidates."""
    passages = tuple(retrieved)
    if not passages:
        return EvidenceResult(status=EvidenceStatus.INSUFFICIENT_EVIDENCE)
    try:
        resolve_citations(
            (p.id for p in passages), passages, sources, approved_passages, topic=topic
        )
    except CitationError:
        return EvidenceResult(status=EvidenceStatus.INVALID_EVIDENCE)
    # Reparse snapshots, including nested approval records, without sharing the
    # caller's potentially mutable/model_construct-created model instances.
    return EvidenceResult(
        status=EvidenceStatus.SUPPORT_ASSESSMENT_REQUIRED,
        candidates=tuple(
            EvidencePassage.model_validate(p.model_dump(warnings=False), strict=True)
            for p in passages
        ),
    )
