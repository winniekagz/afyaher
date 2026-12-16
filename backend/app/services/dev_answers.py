"""Compose an extractive answer from development passages (ADR-01, T-03 dev).

No model and no rewording: every key point is one sentence copied from a
retrieved passage, cited by that passage's ID. Only bracketed reference
markers such as "[12]" are removed for display. The result is always labelled
``development_unreviewed`` and is validated by ``AnswerResponse``.

A sentence is never used when it contains a dose, starts with a connective
that depends on missing context, or does not relate to the question. If no
sentence clears the bar, the caller must report insufficient evidence.
"""

import re
from dataclasses import dataclass

from app.schemas.dev_evidence import SourceAudience
from app.schemas.educational import Topic
from app.schemas.knowledge import ClinicalReviewStatus
from app.schemas.questions import (
    MAX_ANSWER_CHARS,
    AnswerCitation,
    AnswerGrounding,
    AnswerKeyPoint,
    AnswerReason,
    AnswerResponse,
)
from app.services.dev_retrieval import DevHit, DevIndex, stem, terms_of
from app.services.dev_sources import search_text
from app.services.query_understanding import (
    INTENT_RULES,
    QUESTION_WORDS,
    TOPIC_PATTERNS,
    TOPIC_SEARCH_TERMS,
    Intent,
    QuestionUnderstanding,
    normalise,
)
from app.services.retrieval import tokenize

MAX_POINTS = 4
MAX_PER_PASSAGE = 2
MAX_PASSAGES = 40
MIN_SCORE = 3.0
MIN_CHARS, MAX_CHARS = 30, 450
DUPLICATE_OVERLAP = 0.6

# Never show dosing, even if a source sentence contains it (education only).
DOSE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|μg|micrograms?|milligrams?|grams?|g|ml"
    r"|iu|units?)\b|\bper\s+day\b|\b(?:once|twice|three\s+times)\s+(?:a\s+)?daily\b"
    r"|\bdos(?:e|es|age|ing)\b",
    re.IGNORECASE,
)
REFERENCE_MARK = re.compile(r"\s*\[\d+(?:\s*[,–-]\s*\d+)*\]")
DANGLING_START = re.compile(
    r"^(?:however|nevertheless|nonetheless|moreover|additionally|furthermore|thus"
    r"|therefore|hence|consequently|in contrast|on the other hand|as a result"
    r"|as previously discussed|as explained earlier|so we|in addition|also)\b",
    re.IGNORECASE,
)
PRONOUN_START = re.compile(r"^(?:it|they|this|these|those|such)\b", re.IGNORECASE)
# Subject pronouns that can stand for the condition named earlier in the passage.
CONDITION_PRONOUN = re.compile(r"^(?:it|they)\b", re.IGNORECASE)
# "this drug", "these factors": depends on a noun phrase outside the sentence.
DEMONSTRATIVE_NOUN = re.compile(
    r"\b(?:this|these|that|those|such)\s+(?:drugs?|treatments?|medications?"
    r"|approach(?:es)?|options?|methods?|procedures?|factors?|findings?|studies)\b",
    re.IGNORECASE,
)
# Commentary about the article itself, not about the condition.
META = re.compile(
    r"\b(?:this|the present|our|the current) (?:review|article|study|paper)\b"
    r"|\bwe\b|\bare summari[sz]ed\b|\bin this (?:review|article)\b",
    re.IGNORECASE,
)
# Sentence shapes that typically answer each kind of question.
ANSWER_SHAPES: dict[Intent, re.Pattern[str]] = {
    Intent.CAUSES: re.compile(
        r"\bcaused by\b|\bcauses? (?:of|is|are)\b|\bdue to\b|\brisk factors?\b"
        r"|\bcontribut\w+|\bplay a role\b|\bassociated with\b|\bgenetic\b"
    ),
    Intent.SYMPTOMS: re.compile(
        r"\bsymptoms? (?:such as|include|including|can include|may include|are)\b"
        r"|\bsigns (?:such as|include)\b|\bpresents? with\b"
        r"|\bcan cause\b|\bidentified by\b"
    ),
    Intent.TREATMENT: re.compile(
        r"\btreat(?:ment|ed|s)?\b|\bfirst[- ]line\b|\bmanagement\b|\boptions?\b"
        r"|\bsurgery\b|\bmedications?\b"
    ),
    Intent.DIAGNOSIS: re.compile(
        r"\bdiagnos\w+\b|\bcriteria\b|\bultrasound\b|\bexam\w*\b|\btests?\b"
    ),
    Intent.PREVALENCE: re.compile(r"\b\d+\s*%|\bcommon\b|\bprevalen\w+|\bmost often\b"),
    Intent.FERTILITY: re.compile(r"\bfertil\w+|\bpregnan\w+|\bconceiv\w+"),
    Intent.COMPLICATIONS: re.compile(r"\bcomplications?\b|\brisk\b|\blead to\b"),
    Intent.LIFESTYLE: re.compile(r"\bdiet\w*|\bexercise\b|\blifestyle\b|\bweight\b"),
}
# Words that answer a question asked with a different word.
RELATED = {
    "cancer": ("benign", "malignant", "malignancy", "cancerous"),
    "cancerous": ("benign", "malignant", "cancer"),
    "remove": ("oophorectomy", "removal", "excision"),
    "heavy": ("excessive",),
}
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])")

UNCERTAINTIES = (
    "These sentences are quoted from published sources that have not been "
    "clinically reviewed for AfyaHer. Development use only.",
    "Quoted passages may be incomplete for your question and do not describe "
    "your personal situation.",
)
NEXT_STEPS = (
    "Open each source to read the quoted text in its full context.",
    "Discuss questions about your own health with a qualified clinician.",
)
URGENT_STEP = (
    "Sudden, severe pelvic or lower abdominal pain needs emergency care now. "
    "Do not wait for AfyaHer."
)
CLINICIAN_QUESTIONS = ("How does this information apply to me?",)
# Editorial preference recorded per source in the local manifest.
AUDIENCE_WEIGHT = {
    SourceAudience.PUBLIC: 1.0,
    SourceAudience.CLINICIAN: 0.0,
    SourceAudience.RESEARCH: -1.0,
}


@dataclass(frozen=True)
class _Candidate:
    text: str
    passage_id: str
    rank: int
    score: float
    stems: frozenset[str]


def sentences(text: str) -> list[str]:
    """Split passage text into display sentences without changing their words."""
    out: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        cleaned = REFERENCE_MARK.sub("", " ".join(paragraph.split()))
        out.extend(s.strip() for s in _SENTENCE_END.split(cleaned) if s.strip())
    return out


def usable(sentence: str) -> bool:
    return (
        MIN_CHARS <= len(sentence) <= MAX_CHARS
        and sentence[-1] in ".!?"
        and not DOSE.search(sentence)
        and not DANGLING_START.match(sentence)
        and not META.search(sentence)
    )


def _definition_pattern(topic: Topic) -> re.Pattern[str]:
    """The condition is the subject of "is/are", near the start of the sentence."""
    return re.compile(
        rf"^[^.;]{{0,40}}?(?:{TOPIC_PATTERNS[topic].pattern})(?:\s+[\w-]+){{0,2}}?"
        r"(?:\s*\([^)]{0,80}\))?\s+(?:is|are|refers\s+to|describes)\b"
    )


def compose_dev_answer(
    understanding: QuestionUnderstanding,
    question: str,
    hits: list[DevHit],
    index: DevIndex,
) -> AnswerResponse | None:
    """Return a cited answer, or None when the evidence does not clear the bar."""
    topic = understanding.topic
    topic_stems = {stem(w) for w in TOPIC_SEARCH_TERMS[topic]}
    content = {
        stem(w)
        for w in tokenize(normalise(question))
        if w not in QUESTION_WORDS
        and len(w) > 2
        and not TOPIC_PATTERNS[topic].fullmatch(w)
    } - topic_stems
    for word in list(tokenize(normalise(question))):
        content |= {stem(w) for w in RELATED.get(word, ())}
    intent_stems = {
        stem(w) for i in understanding.intents for w in INTENT_RULES[i][1]
    } - content
    defining = Intent.DEFINITION in understanding.intents
    defines = _definition_pattern(topic)

    candidates: list[_Candidate] = []
    for rank, hit in enumerate(hits[:MAX_PASSAGES]):
        source = index.sources.get(hit.passage.source_id)
        if source is None:
            continue
        previous_about_topic = False
        for sentence in sentences(hit.passage.text):
            expanded = normalise(search_text(source, "", sentence))
            names_topic = bool(TOPIC_PATTERNS[topic].search(expanded))
            # "It is identified by..." once the passage has named the condition.
            refers_back = (
                bool(CONDITION_PRONOUN.match(sentence)) and previous_about_topic
            )
            previous_about_topic = previous_about_topic or names_topic
            if not usable(sentence):
                continue
            stems = frozenset(terms_of(expanded))
            own = len(content & stems)
            intent = len(intent_stems & stems)
            about_topic = names_topic or refers_back
            is_definition = defining and bool(defines.search(expanded))
            shaped = any(
                ANSWER_SHAPES[i].search(expanded)
                for i in understanding.intents
                if i in ANSWER_SHAPES
            )
            if not (own or is_definition or (intent and about_topic)):
                continue
            score = 2.0 * own + intent + 1.5 * about_topic + 2.0 * is_definition
            score += 1.5 * shaped + max(0.0, 1.0 - 0.1 * rank)
            if DEMONSTRATIVE_NOUN.search(sentence):
                score -= 1.5
            score += AUDIENCE_WEIGHT[source.audience]
            if PRONOUN_START.match(sentence) and not refers_back:
                score -= 0.5
            candidates.append(_Candidate(sentence, hit.passage.id, rank, score, stems))

    candidates.sort(key=lambda c: (-c.score, c.rank))
    if not candidates or candidates[0].score < MIN_SCORE:
        return None

    chosen: list[_Candidate] = []
    per_passage: dict[str, int] = {}
    total = 0
    for candidate in candidates:
        if len(chosen) == MAX_POINTS or candidate.score < MIN_SCORE:
            break
        if per_passage.get(candidate.passage_id, 0) >= MAX_PER_PASSAGE:
            continue
        if total + len(candidate.text) > MAX_ANSWER_CHARS:
            continue
        if any(_overlap(candidate.stems, c.stems) > DUPLICATE_OVERLAP for c in chosen):
            continue
        chosen.append(candidate)
        per_passage[candidate.passage_id] = per_passage.get(candidate.passage_id, 0) + 1
        total += len(candidate.text)

    passages = {h.passage.id: h.passage for h in hits[:MAX_PASSAGES]}
    cited_ids = list(dict.fromkeys(c.passage_id for c in chosen))
    citations = []
    for passage_id in cited_ids:
        passage = passages[passage_id]
        source = index.sources[passage.source_id]
        citations.append(
            AnswerCitation(
                id=passage.id,
                source_id=passage.source_id,
                title=source.title,
                publisher=source.publisher,
                url=source.url,
                section=passage.section,
                review_status=ClinicalReviewStatus.NOT_REVIEWED,
                approved_at=None,
            )
        )
    next_steps = NEXT_STEPS
    if topic is Topic.OVARIAN_TORSION:
        next_steps = (URGENT_STEP, *NEXT_STEPS)
    return AnswerResponse(
        reason=AnswerReason.DEVELOPMENT_EVIDENCE_UNREVIEWED,
        topic=topic,
        short_answer=chosen[0].text,
        key_points=tuple(
            AnswerKeyPoint(text=c.text, citation_ids=(c.passage_id,)) for c in chosen
        ),
        citations=tuple(citations),
        uncertainties=UNCERTAINTIES,
        next_steps=next_steps,
        suggested_clinician_questions=CLINICIAN_QUESTIONS,
        grounding=AnswerGrounding.DEVELOPMENT_UNREVIEWED,
    )


def _overlap(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
