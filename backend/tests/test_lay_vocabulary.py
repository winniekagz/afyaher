"""Everyday phrasing understood without changing what is shown (17 Dec 2026)."""

import pytest

from app.schemas.educational import EducationalRequest, Topic
from app.services.dev_answers import META, question_concepts, rejection
from app.services.query_understanding import (
    Intent,
    lay_terms,
    normalise,
    understand_question,
)


def understand(question: str, topic: str = "ovarian-cysts"):
    return understand_question(EducationalRequest(topic=topic, question=question))


@pytest.mark.parametrize(
    ("question", "term"),
    [
        ("Can an ovarian cyst burst?", "rupture"),
        ("Do cysts go away on their own?", "resolve"),
        ("If one ovary is removed do I age early?", "menopause"),
        ("Can I still get pregnant with only one ovary?", "oophorectomy"),
        ("Does PCOS run in families?", "genetic"),
        ("Can it twist again?", "recurrence"),
        ("What food is good for PCOS?", "diet"),
    ],
)
def test_everyday_words_add_source_terms_to_the_search(question, term):
    assert term in understand(question).search_text.split()


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("How do doctors fix a twisted ovary?", Intent.TREATMENT),
        ("Do they have to take out the ovary?", Intent.TREATMENT),
        ("Can it twist again?", Intent.COMPLICATIONS),
        ("Is a twisted ovary an emergency?", Intent.COMPLICATIONS),
        ("Does PCOS run in families?", Intent.CAUSES),
    ],
)
def test_everyday_phrasing_is_given_a_question_type(question, intent):
    assert intent in understand(question).intents


def test_what_happens_after_removal_is_not_a_treatment_question():
    intents = understand("If one ovary is removed do I age early?").intents
    assert Intent.TREATMENT not in intents
    assert Intent.COMPLICATIONS in intents
    assert Intent.TREATMENT in understand("How are ovarian cysts removed?").intents


def test_topic_words_and_the_bare_organ_are_not_part_of_the_question():
    torsion = question_concepts(
        "Which hospital treats a twisted ovary?", Topic.OVARIAN_TORSION
    )
    assert not any(c.startswith("twist") for c in torsion)
    assert "ovary" not in torsion
    one_ovary = question_concepts(
        "Can I get pregnant with only one ovary?", Topic.OVARIAN_CYSTS
    )
    assert any(s.startswith("oophorectom") for s in one_ovary["ovary"])


def test_an_everyday_word_accepts_the_source_word_as_its_answer():
    concepts = question_concepts("Can an ovarian cyst burst?", Topic.OVARIAN_CYSTS)
    assert any(s.startswith("ruptur") for s in concepts["burst"])


def test_mapping_is_by_whole_phrase_only():
    assert lay_terms(normalise("Is the age of onset known?")) == {}
    assert "hirsutism" in lay_terms(normalise("extra hair on the face"))["hair"]


def test_sentences_about_the_review_itself_are_skipped():
    sentence = "Published studies on outcomes were included and summarized."
    assert META.search(sentence)
    assert rejection(sentence) == "meta_commentary"


@pytest.mark.parametrize(
    "question",
    [
        "if one ovary is removed do i age earlly",  # typo, no question type
        "is my ovary ok after that",
    ],
)
def test_mentioning_the_organ_keeps_a_question_in_scope(question):
    assert understand(question, "ovarian-torsion").scope_reason is None


# --- Sentence handling: whole claims, balance and relevance (17 Dec 2026) ---

from app.services.dev_answers import SentenceTrace, _select, sentences  # noqa: E402


def test_abbreviations_never_end_a_sentence():
    text = (
        "Menopause came one year earlier (49.6 vs. 50.7 years) . "
        "See e.g. the lantern notes, as Smith et al. reported. Done."
    )
    assert sentences(text) == [
        "Menopause came one year earlier (49.6 vs. 50.7 years) .",
        "See e.g. the lantern notes, as Smith et al. reported.",
        "Done.",
    ]


def test_fragments_are_never_shown():
    assert rejection("Women had menopause one year earlier (49.6 vs.") == "fragment"


def trace(text, score, concepts=("a", "b")):
    return SentenceTrace(
        passage_id=f"p-{abs(hash(text)) % 1000}",
        rank=0,
        text=text,
        rejected=None,
        parts=(("match", score),),
        display=text,
        concepts=frozenset(concepts),
        stems=frozenset(text.lower().split()),
    )


def test_risk_questions_lead_with_the_effect_not_only_reassurance():
    calm = trace("Lanterns can be reassured about their glow.", 9)
    calm2 = trace("Glow was similar to lanterns with two wicks.", 8)
    effect = trace("Glow faded one season earlier after wick removal.", 5)
    chosen = _select([calm, calm2, effect], 2, multi_part=False, risk=True)
    assert chosen[0] is effect
    assert calm in chosen
    plain = _select([calm, calm2, effect], 2, multi_part=False, risk=False)
    assert plain[0] is calm


def test_pregnancy_sentences_drop_out_unless_pregnancy_is_asked():
    pregnant = trace("Most lantern bubbles in pregnancy fade by 14 weeks.", 9)
    general = trace("Most lantern bubbles fade on their own.", 6)
    assert _select([pregnant, general], 2, False, pregnancy_asked=False) == [general]
    assert _select([pregnant, general], 2, False, pregnancy_asked=True)[0] is pregnant


def test_common_misspelling_of_age_early_is_still_a_risk_question():
    understanding = understand("if one ovary is removed do i age earlly")
    assert Intent.COMPLICATIONS in understanding.intents
    assert "menopause" in understanding.search_text.split()
