"""Extractive development answers. Fictional sentences only."""

import pytest

from app.schemas.dev_evidence import DevSource
from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import AnswerGrounding, AnswerResponse
from app.services.dev_answers import (
    AUDIENCE_WEIGHT,
    DOSE,
    NEEDS_CONTEXT,
    _definition_pattern,
    compose_dev_answer,
    question_concepts,
    rejection,
    sentences,
    usable,
)
from app.services.dev_retrieval import DevIndex
from app.services.dev_sources import build_passages
from app.services.query_understanding import Intent, understand_question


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


def test_pronoun_sentence_is_shown_with_the_sentence_it_refers_to():
    answer = build(question="what are the symptoms of pcos")
    assert answer.key_points[0].text == (
        "PCOS is a lantern condition of the harbour district. "
        "It is identified by symptoms such as flickering wicks and dim glass."
    )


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


# --- M2 answer quality: one test per rule, fictional text only ---------------

LANTERN = source("fictional-lantern-glass", "ovarian-cysts")


def cyst_answer(sections, question):
    return build(sections, LANTERN, "ovarian-cysts", question)


def test_back_reference_without_usable_context_is_not_shown():
    answer = cyst_answer(
        [
            ("Overview", "An ovarian cyst is a bubble in harbour glass."),
            ("Notes", "Short. These bubbles can glow in the dark harbour at night."),
        ],
        "Can an ovarian cyst glow?",
    )
    assert answer is None or all(
        not p.text.startswith("These") for p in answer.key_points
    )


def test_placeholder_it_needs_no_context():
    assert not NEEDS_CONTEXT.search("It's uncommon for cysts to grow in winter.")
    assert not NEEDS_CONTEXT.search("It is important to polish the glass.")
    assert NEEDS_CONTEXT.search("It is a bubble in the glass.")
    assert NEEDS_CONTEXT.search("Due to these effects it glows.")
    assert NEEDS_CONTEXT.search("Due to the risk of cracks, this is an emergency.")


@pytest.mark.parametrize(
    ("text", "defines"),
    [
        ("an ovarian cyst is a bubble in the glass", True),
        ("ovarian cysts are fluid-filled bubbles", True),
        ("anatomically, ot ovarian torsion is defined as a twist", True),
        ("ovarian cysts are more likely on old glass", False),
        ("the exact cause of ovarian cysts is unknown", False),
        ("if an ovarian cyst is suspected to be cracked", False),
        ("most ovarian cysts are benign", False),
    ],
)
def test_definition_pattern(text, defines):
    topic = Topic.OVARIAN_TORSION if "torsion" in text else Topic.OVARIAN_CYSTS
    assert bool(_definition_pattern(topic).search(text)) is defines


def test_conditional_risk_is_kept_but_never_leads():
    answer = cyst_answer(
        [
            (
                "Prognosis",
                "If an ovarian cyst is suspected to be malignant, the outlook "
                "is poor because cancer in glass is found late.",
            ),
            ("Overview", "Most ovarian cysts are benign and fade within a season."),
        ],
        "Can an ovarian cyst be cancer?",
    )
    texts = [p.text for p in answer.key_points]
    assert texts[0].startswith("Most ovarian cysts are benign")
    # The risk is not removed to make the answer sound reassuring.
    assert any("malignant" in t for t in texts)


def test_synonyms_of_one_concept_count_once():
    concepts = question_concepts("Can an ovarian cyst be cancer?", Topic.OVARIAN_CYSTS)
    assert list(concepts) == ["cancer"]
    assert {"malignant", "benign"} <= concepts["cancer"]


def test_framing_words_are_not_concepts():
    concepts = question_concepts("Does PCOS affect fertility?", Topic.PCOS)
    assert list(concepts) == ["fertility"]


def test_question_type_word_accepts_its_vocabulary_only_for_its_own_forms():
    treated = question_concepts("How is PCOS treated?", Topic.PCOS, (Intent.TREATMENT,))
    assert "manag" in treated["treat"]
    removal = question_concepts(
        "Does removal hurt PCOS?", Topic.PCOS, (Intent.TREATMENT,)
    )
    assert all("manag" not in c for c in removal.values())


def test_answer_must_address_most_of_the_question():
    # "sea" matches "sea salt", but nothing says anything about its colour.
    assert build(question="Does PCOS change the colour of the sea?") is None


def test_clinician_instructions_rank_below_information():
    answer = build(
        [
            (
                "Treatment",
                "Considering polishing, healthcare providers should know about "
                "the myths of PCOS treatment. Regular polishing is the cornerstone "
                "of PCOS management.",
            )
        ],
        question="How is PCOS treated?",
    )
    assert answer.key_points[0].text.startswith("Regular polishing")


def test_audience_only_breaks_ties():
    assert max(abs(w) for w in AUDIENCE_WEIGHT.values()) < 1.0


@pytest.mark.parametrize(
    ("sentence", "reason"),
    [
        (
            "Fetal lantern cysts are caused by harbour stimulation.",
            "not_adult_audience",
        ),
        ("Patients with lantern cysts should have proper follow-up.", "directive"),
        (
            "Several studies have revealed lantern genes in the harbour.",
            "research_commentary",
        ),
        (
            "Lantern folliculogenesis and harbourpathophysiology are linked.",
            "technical",
        ),
    ],
)
def test_plain_language_filters(sentence, reason):
    assert rejection(sentence) == reason


def test_plain_sentence_is_kept():
    assert (
        rejection("Most lantern cysts are harmless and go away on their own.") is None
    )


def test_a_ranking_is_not_a_definition():
    pattern = _definition_pattern(Topic.OVARIAN_CYSTS)
    assert not pattern.search("simple cysts are the most likely to occur.")
    assert not pattern.search("ovarian cysts are the fifth most common finding.")
    assert pattern.search("ovarian cysts are fluid-filled sacs within the ovary.")
