"""Legacy positional-ID provenance for isolated fixture compatibility only."""

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from app.schemas.educational import Topic
from app.schemas.knowledge import RetrievedPassage, SourcePassage, SourceRegistry
from app.services.evidence import EvidenceStatus
from app.services.legacy_citations import CitationError, resolve_legacy_citations


class LegacyEvidenceResult(BaseModel):
    """Candidate provenance only, never clinical sufficiency or claim support."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: EvidenceStatus
    candidates: tuple[SourcePassage, ...] = ()

    @model_validator(mode="after")
    def check_candidates(self) -> "LegacyEvidenceResult":
        requires_support = self.status is EvidenceStatus.SUPPORT_ASSESSMENT_REQUIRED
        if bool(self.candidates) != requires_support:
            raise ValueError(
                "Only support_assessment_required must contain candidate passages"
            )
        return self


def assess_legacy_provenance(
    topic: Topic,
    retrieved: Iterable[RetrievedPassage],
    registry: SourceRegistry,
) -> LegacyEvidenceResult:
    """Check an entire retrieval batch against fixed production provenance rules.

    The registry is already validated by the caller. Revalidate retrieval
    records because Pydantic models can be mutated or copied without validation.
    Candidate snapshots preserve retrieval order, but omit ranking metadata.
    Positions need not be consecutive in a ranked retrieval subset.

    No logging, storage, question processing, or claim-support assessment occurs.
    Even a structurally valid batch still requires a separate support assessment.
    """
    passages: list[SourcePassage] = []
    invalid = False
    seen_record = False
    for record in retrieved:
        seen_record = True
        try:
            checked = RetrievedPassage.model_validate(
                record.model_dump(warnings=False), strict=True
            )
        except ValidationError:
            invalid = True
            continue
        passage = checked.passage
        if passage.topic != topic or registry.topic != topic:
            invalid = True
        passages.append(passage)

    if not seen_record:
        return LegacyEvidenceResult(status=EvidenceStatus.INSUFFICIENT_EVIDENCE)
    if invalid:
        return LegacyEvidenceResult(status=EvidenceStatus.INVALID_EVIDENCE)

    try:
        # Cite every candidate internally so none bypasses source eligibility or
        # ID/topic consistency checks. Discard the display-reference result.
        resolve_legacy_citations((p.id for p in passages), passages, registry)
    except CitationError:
        return LegacyEvidenceResult(status=EvidenceStatus.INVALID_EVIDENCE)

    return LegacyEvidenceResult(
        status=EvidenceStatus.SUPPORT_ASSESSMENT_REQUIRED,
        candidates=tuple(passages),
    )
