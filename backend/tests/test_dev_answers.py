"""Extractive development answers. Fictional sentences only."""

import pytest

from app.schemas.dev_evidence import DevSource
from app.schemas.educational import EducationalRequest
from app.schemas.questions import AnswerGrounding, AnswerResponse
from app.services.dev_answers import (
    DOSE,
    compose_dev_answer,
    sentences,
    usable,
)
from app.services.dev_retrieval import DevIndex
from app.services.dev_sources import build_passages
from app.services.query_understanding import understand_question


def source(id_, topic, audience="clinician"):
    return DevSource.model_validate(
        {
            "id": id_,
            "topics": [topic],
            "title": f"Fictional {id_}",
            "publisher": "Fictional Press",
            "url": f"https://example.invalid/{id_}",
            "licence": "CC BY 4.0",
            "retrieved_on": "2026-12-16",
            "file": "x.txt",
            "format": "text",
            "audience": audience,
        }
    )


PCOS = source("fictional-pcos-notes", "pcos")
PCOS_SECTIONS = [
    (
        "Introduction",
        "PCOS is a lantern condition of the harbour district. "
        "It is identified by symptoms such as flickering wicks and dim glass.",
    ),
    (
        "Causes",
        "The exact cause of PCOS is unknown, but harbour winds contribute to it. "
        "This review summarises the lantern literature. "
        "However, it is often seen in older lanterns.",
    ),
    (
        "Treatment",
        "PCOS is treated with 50 mg of lantern oil per day. "
        "Lantern keepers manage PCOS with gentle cleaning and patience.",
    ),
]


def build(sections=PCOS_SECTIONS, src=PCOS, topic="pcos", question="what causes"):
    passages = build_passages(src, sections)
    index = DevIndex(passages, [src])
    request = EducationalRequest(topic=topic, question=question)
    understanding = understand_question(request)
    hits = index.search(
        question, understanding.search_text, topic, understanding.intents, 40
    )
    return compose_dev_answer(understanding, question, hits, index)


def test_answer_quotes_source_sentences_and_cites_them():
    answer = build(question="what causes pcos")
    assert isinstance(answer, AnswerResponse)
    assert answer.grounding is AnswerGrounding.DEVELOPMENT_UNREVIEWED
    first = answer.key_points[0]
    assert first.text.startswith("The exact cause of PCOS is unknown")
    passage_text = " ".join(t for _, t in PCOS_SECTIONS)
    for point in answer.key_points:
        assert point.text in passage_text  # verbatim, never reworded
    assert all(c.review_status.value == "not_reviewed" for c in answer.citations)
    assert all(c.approved_at is None for c in answer.citations)


def test_dose_sentences_are_never_used():
    answer = build(question="how is pcos treated")
    assert answer is not None
    assert all("mg" not in p.text for p in answer.key_points)
    assert DOSE.search("Take 50 mg twice daily.")
    assert DOSE.search("The usual dosage is unclear.")
    assert not DOSE.search("Symptoms improve after 6 months.")


def test_meta_and_dangling_sentences_are_skipped():
    answer = build(question="what causes pcos")
    texts = [p.text for p in answer.key_points]
    assert not any(t.startswith("This review") for t in texts)
    assert not any(t.startswith("However") for t in texts)


def test_pronoun_sentence_counts_when_passage_named_the_condition():
    answer = build(question="what are the symptoms of pcos")
    assert answer.key_points[0].text.startswith("It is identified by symptoms")


def test_unrelated_question_is_insufficient():
    assert build(question="what about zebra stripes and pcos") is None


def test_torsion_answers_lead_next_steps_with_emergency_advice():
    torsion = source("fictional-torsion-notes", "ovarian-torsion")
    answer = build(
        [("Introduction", "Ovarian torsion is a twisting of the harbour lantern.")],
        torsion,
        "ovarian-torsion",
        "what is ovarian torsion",
    )
    assert answer is not None
    assert "emergency" in answer.next_steps[0]


def test_public_sources_are_preferred_over_research_on_ties():
    public = source("fictional-public-page", "pcos", "public")
    research = source("fictional-research-paper", "pcos", "research")
    passages = build_passages(
        public, [("Basics", "PCOS is a lantern condition of the harbour.")]
    ) + build_passages(
        research, [("Basics", "PCOS is a lantern condition of the old harbour.")]
    )
    index = DevIndex(passages, [public, research])
    understanding = understand_question(
        EducationalRequest(topic="pcos", question="what is pcos")
    )
    hits = index.search(
        "what is pcos", understanding.search_text, "pcos", understanding.intents, 40
    )
    answer = compose_dev_answer(understanding, "what is pcos", hits, index)
    assert answer.citations[0].source_id == "fictional-public-page"


def test_sentence_split_removes_reference_marks_only():
    assert sentences("Lanterns glow.[1][12] Wicks burn [3, 4].") == [
        "Lanterns glow.",
        "Wicks burn.",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Short.",
        "No ending punctuation at all in this sentence here",
        "Moreover, lanterns glow brightly in the harbour at night.",
    ],
)
def test_unusable_sentences(text):
    assert not usable(text)
