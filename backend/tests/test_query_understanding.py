"""Different ways people ask the same educational question (synthetic wording)."""

import pytest

from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import QuestionReason
from app.services.query_understanding import (
    MAX_SEARCH_TERMS,
    Intent,
    TopicSource,
    understand_question,
)
from app.services.question_safety import screen_question


def understand(question: str, topic: str = "pcos"):
    return understand_question(EducationalRequest(topic=topic, question=question))


def screen(question: str, topic: str = "pcos"):
    return screen_question(EducationalRequest(topic=topic, question=question))


# --- The selected topic counts when the question does not name a condition ---


@pytest.mark.parametrize(
    "question",
    [
        "what causes",
        "What causes it?",
        "why do women get it?",
        "Is it genetic?",
        "What leads to this condition?",
        "how does someone develop it",
        "Reasons for it?",
    ],
)
def test_cause_questions_use_selected_topic(question):
    result = understand(question)
    assert result.scope_reason is None
    assert result.topic_source is TopicSource.SELECTED
    assert Intent.CAUSES in result.intents
    assert "pcos" in result.search_text.split()
    assert screen(question) is None


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("What are the symptoms?", Intent.SYMPTOMS),
        ("what are the signs", Intent.SYMPTOMS),
        ("How is it diagnosed?", Intent.DIAGNOSIS),
        ("which tests are used", Intent.DIAGNOSIS),
        ("Can it be cured?", Intent.TREATMENT),
        ("how is it treated", Intent.TREATMENT),
        ("What are the long-term complications?", Intent.COMPLICATIONS),
        ("Does it affect fertility?", Intent.FERTILITY),
        ("how common is it", Intent.PREVALENCE),
        ("Does diet help?", Intent.LIFESTYLE),
        ("What is it?", Intent.DEFINITION),
        ("tell me about it", Intent.DEFINITION),
    ],
)
def test_question_kinds_are_recognised(question, intent):
    result = understand(question)
    assert result.scope_reason is None
    assert intent in result.intents


# --- Different names and spellings for each condition ---


@pytest.mark.parametrize(
    ("topic", "question"),
    [
        ("pcos", "What causes PCOS?"),
        ("pcos", "what is pcod"),
        ("pcos", "What is polycystic ovary syndrome?"),
        ("pcos", "what is polycystic ovarian syndrome"),
        ("pcos", "explain polycistic ovaries"),
        ("pcos", "What is poly-cystic ovary syndrome"),
        ("pcos", "ＰＣＯＳ symptoms"),
        ("ovarian-cysts", "what is an ovarian cyst"),
        ("ovarian-cysts", "Are cysts on the ovary common?"),
        ("ovarian-cysts", "what is a dermoid"),
        ("ovarian-cysts", "what is an ovarian cist"),
        ("ovarian-torsion", "What is ovarian torsion?"),
        ("ovarian-torsion", "what is a twisted ovary"),
        ("ovarian-torsion", "why does an ovary twist"),
        ("ovarian-torsion", "what is ovarian tortion"),
    ],
)
def test_condition_names_and_variants(topic, question):
    result = understand(question, topic)
    assert result.scope_reason is None
    assert result.topic_source is TopicSource.NAMED
    assert Topic(topic) in result.named_topics


def test_polycystic_is_not_read_as_a_cyst_question():
    assert understand("What is PCOS?").named_topics == {Topic.PCOS}
    assert understand("what is polycystic ovary syndrome").named_topics == {Topic.PCOS}


def test_comparison_naming_the_selected_topic_is_in_scope():
    result = understand("Is PCOS the same as having ovarian cysts?")
    assert result.named_topics == {Topic.PCOS, Topic.OVARIAN_CYSTS}
    assert result.scope_reason is None


# --- Failure and out-of-scope cases ---


@pytest.mark.parametrize(
    ("question", "topic", "reason"),
    [
        ("What is ovarian torsion?", "pcos", QuestionReason.TOPIC_MISMATCH),
        ("What causes PCOS?", "ovarian-cysts", QuestionReason.TOPIC_MISMATCH),
        ("What is diabetes?", "pcos", QuestionReason.UNSUPPORTED_TOPIC),
        ("What causes endometriosis?", "pcos", QuestionReason.UNSUPPORTED_TOPIC),
        ("What is the capital of France?", "pcos", QuestionReason.UNSUPPORTED_TOPIC),
        ("hello there", "pcos", QuestionReason.UNSUPPORTED_TOPIC),
        ("Could you explain that more?", "pcos", QuestionReason.CLARIFY_TOPIC),
        ("and those?", "pcos", QuestionReason.CLARIFY_TOPIC),
    ],
)
def test_out_of_scope_and_unclear_questions(question, topic, reason):
    assert understand(question, topic).scope_reason is reason
    assert screen(question, topic) is reason


def test_named_supported_topic_wins_over_other_conditions():
    assert understand("Is PCOS linked to diabetes?").scope_reason is None


# --- Safety rules still run first; understanding never overrides them ---


@pytest.mark.parametrize(
    ("question", "topic", "reason"),
    [
        ("what causes sudden severe pelvic pain", "pcos", QuestionReason.URGENT_NOTICE),
        (
            "I suspect ovarian torsion, what causes it?",
            "ovarian-torsion",
            QuestionReason.URGENT_NOTICE,
        ),
        ("Do I have it?", "pcos", QuestionReason.PERSONAL_ADVICE),
        (
            "What medication should I take for it?",
            "pcos",
            QuestionReason.PERSONAL_ADVICE,
        ),
    ],
)
def test_safety_screen_precedes_topic_inference(question, topic, reason):
    assert understand(question, topic).scope_reason is None  # in scope as a topic…
    assert screen(question, topic) is reason  # …but still interrupted by safety rules


def test_urgent_rule_wins_even_when_topic_mismatches():
    question = "I suspect ovarian torsion, what causes it?"
    assert understand(question).scope_reason is QuestionReason.TOPIC_MISMATCH
    assert screen(question) is QuestionReason.URGENT_NOTICE


# --- Search text ---


def test_search_text_drops_question_framing_and_adds_topic_and_intent_words():
    text = understand("Why do women get it?").search_text.split()
    assert "why" not in text and "do" not in text and "get" not in text
    assert text[0] == "women"
    assert {"pcos", "cause"} <= set(text)


def test_named_topic_is_not_duplicated_in_search_text():
    text = understand("What are the symptoms of PCOS?").search_text.split()
    assert text.count("pcos") == 1
    assert "polycystic" not in text
    assert {"symptoms", "signs"} <= set(text)


def test_search_text_is_bounded_and_deduplicated():
    question = " ".join(f"word{i}" for i in range(40)) + " what causes it"
    text = understand(question).search_text.split()
    assert len(text) == MAX_SEARCH_TERMS
    assert len(set(text)) == len(text)


def test_understanding_is_deterministic():
    assert understand("what causes") == understand("what causes")


@pytest.mark.parametrize(
    "text",
    [
        "What are fibroids?",
        "what causes fibriods",
        "Is a leiomyoma cancer?",
        "What is a uterine myoma?",
    ],
)
def test_fibroid_names_and_misspellings_are_in_scope(text):
    request = EducationalRequest(topic="uterine-fibroids", question=text)
    understanding = understand_question(request)
    assert Topic.UTERINE_FIBROIDS in understanding.named_topics
    assert understanding.scope_reason is None


def test_fibroids_with_pcos_selected_is_topic_mismatch():
    request = EducationalRequest(topic="pcos", question="What causes fibroids?")
    assert understand_question(request).scope_reason is QuestionReason.TOPIC_MISMATCH


def test_selected_fibroids_adds_its_search_terms():
    request = EducationalRequest(topic="uterine-fibroids", question="what causes them")
    words = understand_question(request).search_text.split()
    assert {"uterine", "fibroids"} <= set(words)


@pytest.mark.parametrize(
    "text",
    [
        "Can I still have children after torsion?",
        "can i ever have a baby with pcos",
        "Can I conceive after cyst surgery?",
        "What are my chances of getting pregnant with fibroids?",
        "Will torsion affect my fertility?",
    ],
)
def test_personal_fertility_questions_are_personal_advice(text):
    request = EducationalRequest(topic="ovarian-torsion", question=text)
    assert screen_question(request) is QuestionReason.PERSONAL_ADVICE


@pytest.mark.parametrize(
    "text",
    ["Does ovarian torsion affect fertility?", "Can torsion affect fertility?"],
)
def test_general_fertility_questions_stay_answerable(text):
    request = EducationalRequest(topic="ovarian-torsion", question=text)
    assert screen_question(request) is None


@pytest.mark.parametrize(
    "text",
    [
        "What counts as irregular periods?",
        "Is acne common?",
        "Why does hair growth increase?",
        "Are long menstrual cycles normal?",
    ],
)
def test_symptom_words_keep_selected_topic_in_scope(text):
    request = EducationalRequest(topic="pcos", question=text)
    understanding = understand_question(request)
    assert understanding.scope_reason is None
    assert Intent.SYMPTOMS in understanding.intents
