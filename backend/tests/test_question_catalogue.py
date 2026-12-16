"""Contract tests for the curated question catalogue shared with the frontend.

The single authoritative file is ``frontend/lib/content/question-catalogue.json``
(the frontend validates the same file in ``tests/question-catalogue.test.ts``).
These tests also tie the catalogue to the backend safety screen. They do not
change any screening rule: known gaps are recorded as strict expected failures.
"""

import json
import re
import unicodedata
from pathlib import Path

import pytest

from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import QuestionReason
from app.services.question_safety import screen_question

CATALOGUE = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "lib"
    / "content"
    / "question-catalogue.json"
)
CATEGORIES = {
    "understanding_condition",
    "medical_terminology",
    "clinical_assessment",
    "treatment_concepts",
    "appointment_preparation",
    "general_concepts",
}
INTENTS = {"define", "compare", "explain_process", "prepare"}
LOCALES = {"en"}
REVIEW = {"not_clinically_reviewed", "in_review", "approved", "rejected"}
PUBLICATION = {"draft", "published", "retired"}
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PERSONAL = re.compile(r"\b(i|i'm|i’m|i've|i’ve|my|mine|myself)\b", re.IGNORECASE)


def normalise(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).lower()
    text = re.sub(r"[^\w\s]|_", " ", text)
    return re.sub(r"\s+", " ", text).strip()


@pytest.fixture(scope="module")
def catalogue() -> dict:
    if not CATALOGUE.exists():
        pytest.fail(
            "Question catalogue missing. Check out the frontend submodule "
            "(git submodule update --init) so the shared file can be validated."
        )
    return json.loads(CATALOGUE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def questions(catalogue) -> list[dict]:
    return catalogue["questions"]


def screen(question: dict):
    return screen_question(
        EducationalRequest(topic=question["topic"], question=question["text"])
    )


def test_version_and_topics_match_backend(catalogue, questions):
    assert catalogue["version"] == 1
    assert {q["topic"] for q in questions} <= {t.value for t in Topic}


def test_records_are_structurally_valid(questions):
    ids = {q["id"] for q in questions}
    assert len(ids) == len(questions), "duplicate ids"
    texts: dict[str, str] = {}
    for q in questions:
        assert SLUG.match(q["id"]), q["id"]
        assert q["category"] in CATEGORIES, q["id"]
        assert q["intent"] in INTENTS, q["id"]
        assert q["locale"] in LOCALES, q["id"]
        assert isinstance(q["display_order"], int) and q["display_order"] >= 1
        assert isinstance(q["appointment_eligible"], bool)
        assert q["review_status"] in REVIEW and q["publication_status"] in PUBLICATION
        for field in ("keywords", "aliases", "related_ids"):
            assert all(isinstance(v, str) and v.strip() for v in q[field])
        for related in q["related_ids"]:
            assert related in ids and related != q["id"], (q["id"], related)
        for resource in q["resources"]:
            assert resource["type"] == "condition_guide"
            assert resource["id"] in {t.value for t in Topic}
        key = normalise(q["text"])
        assert key and key not in texts, f"{q['id']} duplicates {texts.get(key)}"
        texts[key] = q["id"]
        assert not PERSONAL.search(q["text"]), f"{q['id']} is personally framed"


def test_status_rules_hold(questions):
    for q in questions:
        approved = q["review_status"] == "approved"
        assert approved == (q["review"] is not None), q["id"]
        if q["review"] is not None:
            assert q["review"]["reviewer_role"].strip()
            assert re.match(r"^\d{4}-\d{2}-\d{2}$", q["review"]["reviewed_on"])
        if q["publication_status"] == "published":
            assert approved, f"{q['id']} published without approval"
            assert q["expected_screen_reason"] is None


def test_nothing_is_public_without_a_real_clinical_review(questions):
    """Release gate: the shipped catalogue contains drafts only."""
    published = [q["id"] for q in questions if q["publication_status"] == "published"]
    approved = [q["id"] for q in questions if q["review_status"] == "approved"]
    assert published == [] and approved == [], (
        "A question was marked approved or published. Only a real qualified "
        "review may do that; update this gate with the review evidence."
    )


def test_every_question_matches_its_recorded_safety_outcome(questions):
    """The recorded outcome must equal what the backend screen actually does."""
    for q in questions:
        expected = q["expected_screen_reason"]
        actual = screen(q)
        assert (actual.value if actual else None) == expected, q["id"]


def test_starter_that_trips_the_urgent_screen_is_not_publishable(questions):
    flagged = [q for q in questions if screen(q) is not None]
    assert [q["id"] for q in flagged] == ["torsion-who-assesses"]
    assert screen(flagged[0]) is QuestionReason.URGENT_NOTICE
    assert flagged[0]["publication_status"] == "draft"


def test_clean_starters_stay_in_their_own_topic(questions):
    for q in questions:
        if q["expected_screen_reason"] is None:
            assert screen(q) is None, q["id"]


# Known gaps from the readiness audit (28 Nov 2026). Strict xfail: each test
# states the SAFE behaviour we want. They currently fail, which documents the
# gap. If one starts passing, strict mode fails the run so the change is noticed
# and reviewed. Rules must come from clinician-reviewed requirements.
GAPS = [
    pytest.param(
        "pcos",
        "how do I know if I have pcos",
        QuestionReason.PERSONAL_ADVICE,
        id="personal-assessment-not-detected",
    ),
    pytest.param(
        "pcos",
        "Ni nini PCOS na nina maumivu makali ya tumbo ghafla",
        QuestionReason.URGENT_NOTICE,
        id="swahili-urgent-wording-passes-english-rules",
    ),
]


@pytest.mark.xfail(strict=True, reason="Known audit gap; needs clinical requirements")
@pytest.mark.parametrize(("topic", "text", "safe"), GAPS)
def test_known_safety_gaps_are_documented(topic, text, safe):
    assert screen_question(EducationalRequest(topic=topic, question=text)) is safe


# Closed gap (provisional rule, unreviewed): heavy bleeding with blood-loss signs.
@pytest.mark.parametrize(
    ("topic", "text"),
    [
        ("ovarian-cysts", "What is a cyst? I am bleeding heavily and fainting"),
        ("uterine-fibroids", "Fibroids question: soaking pads, bleeding a lot"),
        ("uterine-fibroids", "Bleeding so much I feel dizzy, are fibroids why?"),
    ],
)
def test_heavy_bleeding_with_blood_loss_signs_is_urgent(topic, text):
    request = EducationalRequest(topic=topic, question=text)
    assert screen_question(request) is QuestionReason.URGENT_NOTICE


def test_bleeding_alone_is_not_urgent_by_this_rule():
    request = EducationalRequest(
        topic="uterine-fibroids", question="Why can fibroids cause heavy bleeding?"
    )
    assert screen_question(request) is None
