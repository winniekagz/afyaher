"""T-02 answered-response contract. Fictional, non-medical text and metadata only."""

import copy

import pytest
from pydantic import ValidationError

from app.schemas.questions import (
    MAX_KEY_POINTS,
    AnswerGrounding,
    AnswerReason,
    AnswerResponse,
    QuestionResponse,
)

APPROVED_AT = "2026-12-01T09:00:00Z"


def citation(cid: str, approved: bool = True) -> dict:
    return {
        "id": cid,
        "source_id": "fictional-source",
        "title": "Fictional source title",
        "publisher": "Fictional publisher",
        "url": "https://example.invalid/fictional",
        "section": "Overview",
        "review_status": "approved" if approved else "not_reviewed",
        "approved_at": APPROVED_AT if approved else None,
    }


def verified() -> dict:
    return {
        "status": "answered",
        "reason": "supported_by_approved_evidence",
        "topic": "pcos",
        "short_answer": "The lantern is lit at dusk.",
        "key_points": [
            {"text": "The lantern is lit at dusk.", "citation_ids": ["src-p-aaa"]},
            {
                "text": "It burns until dawn.",
                "citation_ids": ["src-p-aaa", "src-p-bbb"],
            },
        ],
        "citations": [citation("src-p-aaa"), citation("src-p-bbb")],
        "uncertainties": [],
        "next_steps": ["Discuss personal decisions with a qualified clinician."],
        "suggested_clinician_questions": [],
        "grounding": "extractive_verified",
    }


def development() -> dict:
    payload = verified()
    payload["reason"] = "development_evidence_unreviewed"
    payload["grounding"] = "development_unreviewed"
    payload["citations"] = [
        citation("src-p-aaa", approved=False),
        citation("src-p-bbb", approved=False),
    ]
    return payload


@pytest.mark.parametrize("make", [verified, development])
def test_valid_answers_are_accepted(make):
    answer = AnswerResponse.model_validate(make())
    assert answer.status == "answered"
    assert answer.disclaimer.startswith("This is educational information")


def test_grounding_and_reason_pairs():
    assert AnswerResponse.model_validate(verified()).grounding is (
        AnswerGrounding.EXTRACTIVE_VERIFIED
    )
    assert AnswerResponse.model_validate(development()).reason is (
        AnswerReason.DEVELOPMENT_EVIDENCE_UNREVIEWED
    )


def _mutate(base, change):
    payload = copy.deepcopy(base())
    change(payload)
    return payload


MUTATIONS = {
    "uncited key point": lambda p: p["key_points"][0].update(citation_ids=[]),
    "citation without key point": lambda p: p["citations"].append(
        citation("src-p-ccc")
    ),
    "key point cites unlisted passage": lambda p: p["key_points"][0].update(
        citation_ids=["src-p-zzz"]
    ),
    "no citations": lambda p: p.update(citations=[], key_points=[]),
    "no key points": lambda p: p.update(key_points=[]),
    "duplicate citation": lambda p: p["citations"].append(citation("src-p-aaa")),
    "key point cites a passage twice": lambda p: p["key_points"][0].update(
        citation_ids=["src-p-aaa", "src-p-aaa"]
    ),
    "verified answer cites unreviewed passage": lambda p: p["citations"].__setitem__(
        1, citation("src-p-bbb", approved=False)
    ),
    "approved without date": lambda p: p["citations"][0].update(approved_at=None),
    "date without approval": lambda p: p["citations"][0].update(
        review_status="in_review"
    ),
    "rejected passage": lambda p: p["citations"][0].update(
        review_status="rejected", approved_at=None
    ),
    "reason does not match grounding": lambda p: p.update(
        reason="development_evidence_unreviewed"
    ),
    "unknown grounding": lambda p: p.update(grounding="not_established"),
    "wrong status": lambda p: p.update(status="insufficient_evidence"),
    "changed disclaimer": lambda p: p.update(disclaimer="Trust this answer."),
    "extra field": lambda p: p.update(question="echoed question"),
    "blank short answer": lambda p: p.update(short_answer="   "),
    "blank key point": lambda p: p["key_points"][0].update(text=" "),
    "malformed passage ID": lambda p: p["citations"][0].update(id="Bad ID!"),
    "non-http url": lambda p: p["citations"][0].update(url="javascript:alert(1)"),
    "unsupported topic": lambda p: p.update(topic="diabetes"),
    "too many key points": lambda p: p.update(
        key_points=[
            {"text": f"Point {i}.", "citation_ids": ["src-p-aaa", "src-p-bbb"]}
            for i in range(MAX_KEY_POINTS + 1)
        ]
    ),
}


@pytest.mark.parametrize("name", MUTATIONS)
def test_verified_answer_mutations_are_rejected(name):
    with pytest.raises(ValidationError):
        AnswerResponse.model_validate(_mutate(verified, MUTATIONS[name]))


def test_development_answer_must_not_present_approval():
    payload = _mutate(
        development, lambda p: p["citations"].__setitem__(0, citation("src-p-aaa"))
    )
    with pytest.raises(ValidationError, match="must not present approval"):
        AnswerResponse.model_validate(payload)


def test_answer_is_immutable():
    answer = AnswerResponse.model_validate(verified())
    with pytest.raises(ValidationError):
        answer.short_answer = "changed"


def test_non_answer_contract_still_forbids_key_points_and_citations():
    payload = {
        "status": "insufficient_evidence",
        "reason": "no_approved_evidence",
        "topic": "pcos",
        "short_answer": "Not enough approved evidence.",
        "key_points": ["A claim."],
        "uncertainties": [],
        "next_steps": [],
        "suggested_clinician_questions": [],
    }
    with pytest.raises(ValidationError):
        QuestionResponse.model_validate(payload)
