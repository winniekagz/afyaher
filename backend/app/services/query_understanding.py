"""Deterministic question understanding: which condition, what kind of question,
and which words to search for.

No model, no network; nothing is logged or stored. This is NOT a safety screen:
``question_safety`` runs its urgent and personal-advice rules first, and nothing
here can turn an interrupted question into an answerable one. Understanding only
decides scope (which supported condition the question is about) and builds a
cleaner search query. Retrieval and evidence checks still decide whether any
answer exists.

The rules are English-only and intentionally small. A non-match is not proof that
a question is out of scope or safe; it only routes to a conservative outcome.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from app.schemas.educational import EducationalRequest, Topic
from app.schemas.questions import QuestionReason
from app.services.retrieval import tokenize

# How people name each supported condition, including common variants and
# misspellings. Order of alternatives does not matter.
TOPIC_PATTERNS: dict[Topic, re.Pattern[str]] = {
    Topic.PCOS: re.compile(
        r"\bpcos\b|\bpcod\b|\bpoly[- ]?c[iy]st\w*(?:\s+ovar\w*)?|\bstein[- ]leventhal\b"
    ),
    Topic.OVARIAN_CYSTS: re.compile(
        r"\b(?:ovarian\s+|ovary\s+)?c[iy]sts?\b|\bdermoids?\b|\bendometriomas?\b"
    ),
    Topic.OVARIAN_TORSION: re.compile(
        r"\btor(?:s|t)ion\b"
        r"|\btwist\w*\s+(?:an?\s+|the\s+|her\s+|my\s+)?ovar\w*"
        r"|\bovar\w*\s+(?:\w+\s+){0,2}twist\w*"
    ),
    # Includes the common "fibriod" misspelling and clinical names.
    Topic.UTERINE_FIBROIDS: re.compile(
        r"\bfib(?:roi|rio)ds?\b|\b(?:leio|fibro)?myomas?\b|\bmyomata\b"
    ),
}

# Conditions AfyaHer does not cover. Naming one without a supported condition is
# out of scope, even when a topic is selected ("What is diabetes?"). Not exhaustive.
OTHER_CONDITIONS = re.compile(
    r"\b(?:diabetes|endometriosis|cancers?|hiv|aids|malaria|tuberculosis"
    r"|covid\w*|hypertension|thyroid|appendicitis|ectopic|stis?|stds?|uti"
    r"|urinary tract infections?|anaemia|anemia|asthma|migraines?)\b"
)

# Refers to the selected condition without naming it ("Can it be cured?"), or
# to the organ it affects ("if one ovary is removed ...").
TOPIC_REFERENCE = re.compile(
    r"\b(?:it|its|they|them|(?:this|the)\s+(?:condition|syndrome|disease|problem))\b"
    r"|\bovar(?:y|ies|ian)\b|\bwomb\b|\buterus\b"
)

# Refers to an earlier message, which AfyaHer does not receive ("explain that more").
BACK_REFERENCE = re.compile(
    r"\b(?:that|this|these|those|more|again|previous|earlier|above|you said"
    r"|follow.?up)\b"
)


class Intent(StrEnum):
    DEFINITION = "definition"
    CAUSES = "causes"
    SYMPTOMS = "symptoms"
    DIAGNOSIS = "diagnosis"
    TREATMENT = "treatment"
    COMPLICATIONS = "complications"
    FERTILITY = "fertility"
    PREVALENCE = "prevalence"
    LIFESTYLE = "lifestyle"


# (pattern, words likely to appear in a passage that answers this kind of question)
INTENT_RULES: dict[Intent, tuple[re.Pattern[str], tuple[str, ...]]] = {
    Intent.DEFINITION: (
        re.compile(
            r"\bwhat(?:'s|\s+is|\s+are)\b|\bmean(?:s|ing)?\b|\bdefin\w*"
            r"|\bexplain\w*|\btell\s+me\s+about\b|\boverview\b|\bstand\s+for\b"
        ),
        (),
    ),
    Intent.CAUSES: (
        re.compile(
            r"\bcaus\w*|\bwhy\s+(?:do|does|did|would|might|is|are)\b|\breasons?\b"
            r"|\bleads?\s+to\b|\btrigger\w*|\brisk\s+factors?\b|\bgenetic\w*"
            r"|\bhereditar\w*|\binherit\w*|\bcome\s+from\b|\bdevelop\w*"
            r"|\bhow\s+(?:do|does|did)\s+(?:you|people|women|girls|someone|one)\s+get\b"
            r"|\bruns?\s+in\s+(?:the\s+)?famil\w*"
        ),
        ("cause", "causes"),
    ),
    Intent.SYMPTOMS: (
        re.compile(
            r"\bsymptom\w*|\bsigns?\b|\bfeel(?:s|ing)?\s+like\b|\bwhat\s+happens\b"
            r"|\bhow\s+(?:do|would|can)\s+(?:you|people|women|someone|one)\s+know\b"
            r"|\bnotice\w*|\bperiods?\b|\bmenstrua\w*|\bcycles?\b|\bacne\b"
            r"|\bhair\s+(?:growth|loss)\b|\bhirsut\w*|\bbloat\w*"
        ),
        ("symptoms", "signs"),
    ),
    Intent.DIAGNOSIS: (
        re.compile(
            r"\bdiagnos\w*|\btest\w*|\bscan\w*|\bultrasound\w*|\bblood\s+work\b"
            r"|\bdetect\w*|\bconfirm\w*|\bcheck(?:ed)?\s+for\b"
            r"|\bhow\s+(?:is|are)\s+\w+\s+(?:found|identified)\b"
        ),
        ("diagnosis", "diagnosed"),
    ),
    Intent.TREATMENT: (
        re.compile(
            r"\btreat\w*|\bcur(?:e|ed|es|able)\b|\bmanag\w*|\bmedic\w*|\btherap\w*"
            r"|\bsurg\w*|\boperat\w*|\bget\s+rid\s+of\b|\bgo\s+away\b"
            # "how are they removed" asks for treatment; "if it is removed" asks
            # what happens afterwards.
            r"|(?<!\bis\s)(?<!\bwas\s)(?<!\bwere\s)(?<!\bbeen\s)\bremov\w*"
            r"|\bfix\w*|\btake\s+(?:\w+\s+){0,2}out\b|\btaken\s+out\b"
        ),
        ("treatment", "managed"),
    ),
    Intent.COMPLICATIONS: (
        re.compile(
            r"\bcomplicat\w*|\brisks?\b(?!\s+factor)|\blong[- ]term\b|\bleads?\s+to\b"
            r"|\bdanger\w*|\bserious\b|\bharm\w*|\bburst\w*|\bruptur\w*|\baffect\w*"
            r"|\bage\s+(?:earl\w*|fast\w*|quick\w*)|\bmenopaus\w*|\bafterwards?\b"
            r"|\bemergenc\w*|\burgent\w*|\bagain\b|\bcome\s+back\b|\brecur\w*"
        ),
        ("complications", "risk"),
    ),
    Intent.FERTILITY: (
        re.compile(
            r"\bfertil\w*|\binfertil\w*|\bpregnan\w*|\bconceiv\w*|\bbab(?:y|ies)\b"
        ),
        ("fertility", "pregnancy"),
    ),
    Intent.PREVALENCE: (
        re.compile(r"\bcommon\b|\bhow\s+many\b|\bprevalen\w*|\bwho\s+gets\b|\brare\b"),
        ("common", "often", "risk"),
    ),
    Intent.LIFESTYLE: (
        re.compile(
            r"\bdiet\w*|\bfoods?\b|\beat\w*|\bexercis\w*|\bweight\b|\blifestyle\b"
            r"|\bsleep\w*|\bstress\w*"
        ),
        ("lifestyle", "weight", "diet"),
    ),
}

# Everyday phrasing mapped to the words the sources use (17 Dec 2026). Measured
# on evals/datasets/lay_questions_v1; extend only with a case that needs it.
# Search adds these terms; sentence selection accepts them as answering the
# phrase. They never change what is shown, which stays an exact quote.
LAY_PHRASES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = tuple(
    (re.compile(pattern), terms)
    for pattern, terms in (
        (
            r"\bgo(?:es)?\s+away\b|\bdisappear\w*|\bon\s+(?:its|their)\s+own\b",
            ("resolve", "resolution", "regress", "spontaneous", "spontaneously"),
        ),
        (r"\bburst\w*|\bpop\w*", ("rupture", "ruptured")),
        (r"\btwist\w*", ("torsion", "rotation", "detorsion")),
        (
            r"\bage\s+(?:earl\w*|fast\w*|quick\w*)|\bageing\b|\baging\b",
            ("menopause", "menopausal"),
        ),
        (
            r"\b(?:only\s+)?one\s+ovary\b|\bovary\s+(?:is\s+|was\s+)?removed\b",
            ("oophorectomy", "unilateral", "removal"),
        ),
        (
            r"\btake\s+(?:\w+\s+){0,2}out\b|\btaken\s+out\b",
            ("removal", "oophorectomy", "excision"),
        ),
        (r"\bfix\w*", ("treatment", "management", "surgery", "detorsion")),
        (r"\bagain\b|\bcome\s+back\b", ("recurrence", "recurrent", "recur")),
        (
            r"\bruns?\s+in\s+(?:the\s+)?famil\w*|\bfamil(?:y|ies)\b",
            ("genetic", "heritability", "familial", "relatives"),
        ),
        (
            r"\bbab(?:y|ies)\b|\bhave\s+children\b|\bget\s+pregnant\b",
            ("fertility", "pregnancy", "conception"),
        ),
        (r"\bemergenc\w*|\burgent\w*", ("emergency", "prompt", "delay")),
        (
            r"\bfeels?\s+like\b|\bhow\s+(?:do|would)\s+(?:you|i)\s+know\b",
            ("symptoms", "pain", "presentation"),
        ),
        (r"\btest\w*|\bscan\w*", ("ultrasound", "imaging", "diagnosis")),
        (r"\bfoods?\b|\beat\w*", ("diet", "dietary", "nutrition")),
        (
            r"\bextra\s+hair\b|\bfacial\s+hair\b|\bhair\s+on\s+(?:the|my|her)\s+face\b",
            ("hirsutism",),
        ),
        (r"\bweight\b", ("weight", "obesity")),
    )
)


def lay_terms(text: str) -> dict[str, tuple[str, ...]]:
    """For each everyday word in ``text``, the source terms that answer it."""
    found: dict[str, tuple[str, ...]] = {}
    for pattern, terms in LAY_PHRASES:
        for match in pattern.finditer(text):
            for word in match.group().split():
                found[word] = tuple(dict.fromkeys((*found.get(word, ()), *terms)))
    return found


# Words that frame a question but carry no searchable meaning, in addition to
# the retriever's English stopwords.
QUESTION_WORDS = frozenset(
    "does do did can could would should might tell explain please about know want "
    "like get gets got someone people one there any some much many".split()
)

# Canonical search words for each condition when the question does not name it.
TOPIC_SEARCH_TERMS: dict[Topic, tuple[str, ...]] = {
    Topic.PCOS: ("pcos", "polycystic", "ovary", "syndrome"),
    Topic.OVARIAN_CYSTS: ("ovarian", "cysts"),
    Topic.OVARIAN_TORSION: ("ovarian", "torsion"),
    Topic.UTERINE_FIBROIDS: ("uterine", "fibroids"),
}

MAX_SEARCH_TERMS = 16


class TopicSource(StrEnum):
    NAMED = "named"  # the question names the selected condition
    SELECTED = "selected"  # inferred from the selected topic


@dataclass(frozen=True)
class QuestionUnderstanding:
    topic: Topic
    scope_reason: QuestionReason | None  # None: in scope for the selected topic
    topic_source: TopicSource | None
    named_topics: frozenset[Topic]
    intents: tuple[Intent, ...]
    search_text: str


def normalise(text: str) -> str:
    """NFKC, casefold, unify apostrophes and collapse whitespace."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("’", "'").replace("‘", "'")
    return " ".join(text.split())


def named_topics(text: str) -> frozenset[Topic]:
    return frozenset(t for t, pattern in TOPIC_PATTERNS.items() if pattern.search(text))


def detect_intents(text: str) -> tuple[Intent, ...]:
    return tuple(i for i, (pattern, _) in INTENT_RULES.items() if pattern.search(text))


def _scope(
    text: str, selected: Topic, named: frozenset[Topic], intents: tuple[Intent, ...]
) -> tuple[QuestionReason | None, TopicSource | None]:
    if named:
        if selected in named:
            return None, TopicSource.NAMED
        return QuestionReason.TOPIC_MISMATCH, None
    if OTHER_CONDITIONS.search(text):
        return QuestionReason.UNSUPPORTED_TOPIC, None
    substantive = any(i is not Intent.DEFINITION for i in intents)
    if substantive or TOPIC_REFERENCE.search(text):
        return None, TopicSource.SELECTED
    if BACK_REFERENCE.search(text):
        return QuestionReason.CLARIFY_TOPIC, None
    return QuestionReason.UNSUPPORTED_TOPIC, None


def build_search_text(
    text: str, topic: Topic, source: TopicSource | None, intents: tuple[Intent, ...]
) -> str:
    """Content words first, then the condition (if unnamed), then intent words."""
    terms: list[str] = []

    def add(words) -> None:
        for word in words:
            if word not in terms and len(terms) < MAX_SEARCH_TERMS:
                terms.append(word)

    add(w for w in tokenize(text) if w not in QUESTION_WORDS and len(w) > 1)
    add(t for terms in lay_terms(text).values() for t in terms)
    if source is TopicSource.SELECTED:
        add(TOPIC_SEARCH_TERMS[topic])
    for intent in intents:
        add(INTENT_RULES[intent][1])
    return " ".join(terms)


# Open or emotional messages that name no specific need (17 Dec 2026). They get a
# tap-to-answer choice instead of a guessed answer or "outside my topics".
VAGUE = re.compile(
    r"^(?:ok(?:ay)?\s+(?:so\s+)?)?(?:"
    r"is\s+(?:it|this|that)\s+(?:bad|normal|ok(?:ay)?|good|common)\b"
    r"|what\s+(?:now|next)\b|what\s+happens\s+(?:now|next)\b"
    r"|what\s+(?:do|should)\s+i\s+do\b|help\s+me\s+understand\b"
    r"|tell\s+me\s+(?:everything|more)\b|explain\b|where\s+do\s+i\s+start\b"
    r"|i(?:'m|\s+am)\s+(?:so\s+|really\s+)?(?:scared|worried|afraid|confused|lost|anxious)\b"
    r"|i\s+(?:was|have\s+been|got|just\s+got)\s+(?:just\s+)?diagnosed\b"
    r"|i\s+(?:just\s+)?(?:found\s+out|learned)\b"
    r"|(?:the|my)\s+doctor\s+(?:said|says|told\s+me|found)\b"
    r"|i\s+(?:had|have\s+had)\s+(?:surgery|an\s+operation)\b"
    r"|what\s+does\s+(?:this|it|that)\s+mean(?:\s+for\s+me)?$"
    r"|what\s+is\s+it\s+like\b"
    r")"
)
EMOTION = re.compile(r"\b(?:scared|worried|afraid|anxious|confused|lost)\b")
PRONOUNS = frozenset("i i'm im me my mine it its this that they them we you".split())


def needs_clarification(text: str, understanding: "QuestionUnderstanding") -> bool:
    """A message too open to search well: ask which need it is about.

    Runs after the urgent and personal-advice screens, never instead of them.
    Another named condition stays out of scope rather than being clarified.
    """
    norm = normalise(text).rstrip("?!. ")
    if OTHER_CONDITIONS.search(norm):
        return False
    if VAGUE.match(norm):
        return True
    content = [
        w
        for w in tokenize(norm)
        if w not in QUESTION_WORDS
        and w not in PRONOUNS
        and not TOPIC_PATTERNS[understanding.topic].fullmatch(w)
        and w not in TOPIC_SEARCH_TERMS[understanding.topic]
    ]
    return not understanding.intents and not content and not lay_terms(norm)


def understand_question(request: EducationalRequest) -> QuestionUnderstanding:
    text = normalise(request.question)
    named = named_topics(text)
    intents = detect_intents(text)
    reason, source = _scope(text, request.topic, named, intents)
    return QuestionUnderstanding(
        topic=request.topic,
        scope_reason=reason,
        topic_source=source,
        named_topics=named,
        intents=intents,
        search_text=build_search_text(text, request.topic, source, intents),
    )
