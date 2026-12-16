"""Flow 01's deliberately abstention-only contract, pending clinical evidence."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    model_validator,
)

from app.schemas.educational import EducationalResponse, SourceReference, Topic
from app.schemas.knowledge import ClinicalReviewStatus


class QuestionStatus(StrEnum):
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    CLARIFICATION_NEEDED = "clarification_needed"
    OUT_OF_SCOPE = "out_of_scope"
    URGENT_GUIDANCE = "urgent_guidance"
    SERVICE_UNAVAILABLE = "service_unavailable"


class QuestionReason(StrEnum):
    URGENT_NOTICE = "urgent_notice"
    PERSONAL_ADVICE = "personal_advice"
    UNSUPPORTED_TOPIC = "unsupported_topic"
    TOPIC_MISMATCH = "topic_mismatch"
    CLARIFY_TOPIC = "clarify_topic"
    NO_APPROVED_EVIDENCE = "no_approved_evidence"
    RETRIEVAL_UNAVAILABLE = "retrieval_unavailable"
    VERIFICATION_UNAVAILABLE = "verification_unavailable"


class QuestionResponse(BaseModel):
    """No raw-question echo, generated claims or citations can be published.

    A future answered contract requires independent claim verification. Do not
    loosen these constraints merely because retrieval returned valid passage IDs.
    """

    model_config = ConfigDict(extra="forbid")

    status: QuestionStatus
    reason: QuestionReason
    topic: Topic
    short_answer: str
    key_points: list[str] = Field(default_factory=list, max_length=0)
    uncertainties: list[str]
    citations: list[SourceReference] = Field(default_factory=list, max_length=0)
    next_steps: list[str]
    suggested_clinician_questions: list[str]
    grounding: Literal["not_established"] = "not_established"
    disclaimer: str = EducationalResponse.model_fields["disclaimer"].default


# --- Answered outcome (T-02). Defined and validated; not yet returned by the API.
# Wiring happens behind a disabled-by-default flag in T-05. Passing these
# validators proves internal consistency and traceability only, never clinical
# correctness.

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PassageId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]*$")]

MAX_KEY_POINTS = 6
MAX_CITATIONS = 6
MAX_ANSWER_CHARS = 1500


class AnswerGrounding(StrEnum):
    # Verbatim sentences from clinically approved production passages.
    EXTRACTIVE_VERIFIED = "extractive_verified"
    # Verbatim sentences from development-only passages that nobody has approved
    # (ADR-01). Must be labelled as such and never shown to real users.
    DEVELOPMENT_UNREVIEWED = "development_unreviewed"


class AnswerReason(StrEnum):
    SUPPORTED_BY_APPROVED_EVIDENCE = "supported_by_approved_evidence"
    DEVELOPMENT_EVIDENCE_UNREVIEWED = "development_evidence_unreviewed"


_REASON_FOR_GROUNDING = {
    AnswerGrounding.EXTRACTIVE_VERIFIED: AnswerReason.SUPPORTED_BY_APPROVED_EVIDENCE,
    AnswerGrounding.DEVELOPMENT_UNREVIEWED: (
        AnswerReason.DEVELOPMENT_EVIDENCE_UNREVIEWED
    ),
}


class AnswerKeyPoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: Annotated[Text, StringConstraints(max_length=MAX_ANSWER_CHARS)]
    citation_ids: tuple[PassageId, ...] = Field(min_length=1, max_length=MAX_CITATIONS)

    @model_validator(mode="after")
    def unique_citations(self) -> "AnswerKeyPoint":
        if len(set(self.citation_ids)) != len(self.citation_ids):
            raise ValueError("A key point cites the same passage twice")
        return self


class AnswerCitation(BaseModel):
    """One retrieved passage. Display metadata comes from the registry, never
    from model output (see services.citations)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: PassageId
    source_id: PassageId
    title: Text
    publisher: Text
    url: HttpUrl
    section: Text
    review_status: ClinicalReviewStatus
    approved_at: datetime | None

    @model_validator(mode="after")
    def approval_is_consistent(self) -> "AnswerCitation":
        if self.review_status is ClinicalReviewStatus.REJECTED:
            raise ValueError("A rejected passage can never be cited")
        if (self.review_status is ClinicalReviewStatus.APPROVED) != (
            self.approved_at is not None
        ):
            raise ValueError("approved_at is required for, and only for, approval")
        return self


class AnswerResponse(BaseModel):
    """An answered outcome whose every key point cites listed passages."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["answered"] = "answered"
    reason: AnswerReason
    topic: Topic
    short_answer: Annotated[Text, StringConstraints(max_length=MAX_ANSWER_CHARS)]
    key_points: tuple[AnswerKeyPoint, ...] = Field(
        min_length=1, max_length=MAX_KEY_POINTS
    )
    citations: tuple[AnswerCitation, ...] = Field(
        min_length=1, max_length=MAX_CITATIONS
    )
    uncertainties: tuple[Text, ...]
    next_steps: tuple[Text, ...]
    suggested_clinician_questions: tuple[Text, ...]
    grounding: AnswerGrounding
    disclaimer: str = EducationalResponse.model_fields["disclaimer"].default

    @model_validator(mode="after")
    def check_invariants(self) -> "AnswerResponse":
        if self.reason is not _REASON_FOR_GROUNDING[self.grounding]:
            raise ValueError("reason does not match grounding")
        if self.disclaimer != EducationalResponse.model_fields["disclaimer"].default:
            raise ValueError("The educational disclaimer cannot be changed")
        ids = [c.id for c in self.citations]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate citation IDs")
        cited = {cid for point in self.key_points for cid in point.citation_ids}
        if not cited <= set(ids):
            raise ValueError("A key point cites a passage that is not listed")
        if set(ids) - cited:
            raise ValueError("A listed citation is not used by any key point")
        approved = [
            c.review_status is ClinicalReviewStatus.APPROVED for c in self.citations
        ]
        if self.grounding is AnswerGrounding.EXTRACTIVE_VERIFIED and not all(approved):
            raise ValueError("A verified answer may cite approved passages only")
        if self.grounding is AnswerGrounding.DEVELOPMENT_UNREVIEWED and any(approved):
            raise ValueError("A development answer must not present approval")
        return self
