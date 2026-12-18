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
from functools import partial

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
    lay_terms,
    normalise,
)
from app.services.retrieval import tokenize

# Passages handed to the builder; it reads every sentence of each.
DEV_SEARCH_LIMIT = 40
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
# The sentence leans on the one before it: it opens with a pronoun or "these
# effects", or its main clause is "..., this is ...".
NEEDS_CONTEXT = re.compile(
    # "It's uncommon for ..." / "It is important to ...": a placeholder "it".
    r"^(?!it(?:'s|’s|\s+is)\s+[\w-]+\s+(?:for|to|that)\b)"
    r"(?:it|they|this|these|those|such|the latter|the former|neither|both)\b"
    r"|^(?:\S+\s+){1,3}(?:this|these|those|such)\s"
    r"|,\s+(?:this|these)\s+(?:is|are|was|were)\b",
    re.IGNORECASE,
)
# Statements about the condition in general, which make a better first line.
GENERAL = re.compile(
    # "most cysts", not the superlative "the most common tumour".
    r"\bmost\b(?!\s+(?:common|likely|frequent|prevalent|important|often|widely))"
    r"|\b(?:the majority of|almost all|nearly all|usually|typically|generally"
    r"|commonly)\b",
    re.IGNORECASE,
)
# An overview of care, which should lead a treatment answer.
TREATMENT_OVERVIEW = re.compile(
    r"\b(?:cornerstone|mainstay|first[- ]line)\b", re.IGNORECASE
)
# A statement about a subset or a hypothetical case: kept, but never first.
CONDITIONAL = re.compile(
    r"^(?:if|when|in (?:the )?(?:rare )?(?:cases?|event)|rarely)\b", re.IGNORECASE
)
# "Several approaches have been suggested": says something exists, not what.
SPECULATIVE = re.compile(
    r"\b(?:has|have) been (?:suggested|proposed|postulated|hypothesi[sz]ed)\b"
    r"|\bmight\b|\bpossibl[ey]\b",
    re.IGNORECASE,
)
# Words that frame a question rather than say what it is about.
FRAMING = frozenset(
    "affect affects affected happen happens happened help helps work works mean"
    " get gets make makes after before during about with from into their there"
    " them have does".split()
)
# A sentence longer than this loses up to LENGTH_PENALTY: long enumerations
# otherwise win simply by containing more of the question's words.
LENGTH_FREE, LENGTH_PENALTY = 150, 1.0
# Advice written to professionals rather than information for the reader.
TO_CLINICIANS = re.compile(
    r"\b(?:clinicians|physicians|healthcare providers|providers|practitioners"
    r"|surgeons|gyn(?:a)?ecologists)\s+(?:should|must|need to)\b",
    re.IGNORECASE,
)
# "this drug", "these factors": depends on a noun phrase outside the sentence.
DEMONSTRATIVE_NOUN = re.compile(
    r"\b(?:this|these|that|those|such)\s+(?:drugs?|treatments?|medications?"
    r"|approach(?:es)?|options?|methods?|procedures?|factors?|findings?|studies)\b",
    re.IGNORECASE,
)
# Commentary about the article itself, not about the condition.
META = re.compile(
    r"\b(?:this|the present|our|the current) (?:review|article|study|paper)\b"
    r"|\bwe\b|\bare summari[sz]ed\b|\bin this (?:review|article)\b"
    r"|\bwere (?:included|summari[sz]ed|reviewed|analy[sz]ed)\b",
    re.IGNORECASE,
)
# Balance for risk and "what happens after" questions (17 Dec 2026). Picking the
# best-matching quotes once returned only a review's reassuring summary while its
# body reported earlier menopause. An effect sentence now leads; reassurance
# follows. Still quotes only.
EFFECT = re.compile(
    r"\b(?:earlier|increas\w*|higher|reduc\w*|decreas\w*|lower|worse|declin\w*"
    r"|diminish\w*|loss)\b",
    re.IGNORECASE,
)
REASSURANCE = re.compile(
    r"\b(?:reassur\w*|similar|no\s+(?:significant\s+)?(?:difference|increase|effect)"
    r"|not\s+(?:affect\w*|increase\w*|reduce\w*)|unaffected|comparable"
    r"|maintains?\s+sufficient)\b",
    re.IGNORECASE,
)


# Sentences only about pregnancy ("by 14 to 16 weeks of gestation") answer a
# different question unless pregnancy was asked about.
PREGNANCY = re.compile(
    r"\b(?:pregnan\w*|gestation\w*|trimester\w*|antenatal|obstetric\w*)\b",
    re.IGNORECASE,
)


def _states_effect(trace: "SentenceTrace") -> bool:
    return bool(EFFECT.search(trace.display)) and not REASSURANCE.search(trace.display)


ORGAN = re.compile(r"ovar(?:y|ies|ian)|uterus|womb")
# Plain-language filters (17 Dec 2026). They choose sentences, never edit them,
# so no-derivatives sources stay exact quotes.
# AfyaHer is for adults; sentences about fetuses, babies or children are left out.
NOT_ADULT = re.compile(
    r"\b(?:fetal|foetal|fetus(?:es)?|foetus(?:es)?|infants?|neonat\w*|newborns?"
    r"|children|paediatric|pediatric|adolescents?)\b",
    re.IGNORECASE,
)
# Instructions to someone ("should", "must"): read as personal or clinical advice.
DIRECTIVE = re.compile(r"\b(?:should|must|mandatory|ought to)\b", re.IGNORECASE)
# Statements about the research rather than about the condition.
RESEARCH = re.compile(
    r"\b(?:studies|trials?|research(?:ers)?)\s+(?:have|has|show\w*|reveal\w*"
    r"|suggest\w*|found|report\w*|indicate\w*)\b|\black of evidence\b"
    r"|\b(?:in vitro|in vivo|animal models?|mice|rats|microbiota)\b",
    re.IGNORECASE,
)
# Two or more very long words usually means specialist jargon.
LONG_WORD = re.compile(r"\b[A-Za-z-]{14,}\b")
MAX_LONG_WORDS = 1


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
    # A proportion; "common" itself is the question's own word.
    Intent.PREVALENCE: re.compile(
        r"\d+(?:\s*[–-]\s*\d+)?\s*%|\bone in \w+\b|\b\d+ (?:in|out of) \d+"
    ),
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
    "common": ("prevalence", "prevalent", "frequent"),
}
# Never split after an abbreviation: "(49.6 vs. 50.7 years)" is one claim.
_SENTENCE_END = re.compile(
    r"(?<=[.!?])(?<!\bvs\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bal\.)(?<!\bFig\.)"
    r"(?<!\bcf\.)(?<!\bDr\.)(?<!\bca\.)(?<!\bapprox\.)(?<!\bno\.)"
    r"\s+(?=[A-Z0-9\"“(])"
)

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
# Editorial preference recorded per source in the local manifest. A tie-breaker
# only: at +/-1 it outweighed a matched intent word, so generic public text beat
# directly relevant research sentences (M2 answer-quality evaluation).
AUDIENCE_WEIGHT = {
    SourceAudience.PUBLIC: 0.3,
    SourceAudience.CLINICIAN: 0.0,
    SourceAudience.RESEARCH: -0.3,
}
# The answer must touch at least this share of the question's own concepts
# when the question has two or more ("colour of the sea" is not answered by
# a sentence about sea salt).
MIN_CONCEPT_SHARE = 0.5


@dataclass(frozen=True)
class SentenceTrace:
    """Why one sentence was kept or rejected. In memory only; never stored.

    ``display`` is what would be shown: the sentence itself, or the preceding
    sentence and this one when this one refers back ("..., this is ...").
    """

    passage_id: str
    rank: int
    text: str
    rejected: str | None
    parts: tuple[tuple[str, float], ...] = ()
    display: str = ""
    concepts: frozenset[str] = frozenset()
    conditional: bool = False
    stems: frozenset[str] = frozenset()
    definition: bool = False

    @property
    def score(self) -> float:
        return sum(v for _, v in self.parts)


def rejection(sentence: str) -> str | None:
    if not MIN_CHARS <= len(sentence) <= MAX_CHARS:
        return "length"
    if sentence[-1] not in ".!?":
        return "no_sentence_end"
    if DOSE.search(sentence):
        return "dose"
    if DANGLING_START.match(sentence):
        return "dangling_connective"
    if META.search(sentence):
        return "meta_commentary"
    # A fragment ("... (49.6 vs.") would show part of a claim.
    if sentence.count("(") != sentence.count(")") or sentence.count(
        "["
    ) != sentence.count("]"):
        return "fragment"
    if NOT_ADULT.search(sentence):
        return "not_adult_audience"
    if DIRECTIVE.search(sentence):
        return "directive"
    if RESEARCH.search(sentence):
        return "research_commentary"
    if len(LONG_WORD.findall(sentence)) > MAX_LONG_WORDS:
        return "technical"
    return None


def sentences(text: str) -> list[str]:
    """Split passage text into display sentences without changing their words."""
    out: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        cleaned = REFERENCE_MARK.sub("", " ".join(paragraph.split()))
        out.extend(s.strip() for s in _SENTENCE_END.split(cleaned) if s.strip())
    return out


def usable(sentence: str) -> bool:
    return rejection(sentence) is None


# "X is more likely ...", "X is considered ...", "X is unknown": statements
# about the condition that do not say what it is.
NOT_DEFINING = (
    # "are the most likely to ...", "is the fifth most common ...": a ranking.
    r"(?:the\s+(?:\w+\s+)?(?:most|least)\b|more|less|most|likely|unlikely|not|also|often|usually|frequently"
    r"|typically|rarely|sometimes|common(?:ly)?|uncommon|rare|unknown|thought"
    r"|believed|due|present|responsible|able|unable|seen|found|known|estimated"
    r"|reported|observed|suspected|considered|associated|linked|related|caused"
    r"|diagnosed|treated|managed|benign|malignant|harmless|still|then|there)\b"
)


def _definition_pattern(topic: Topic) -> re.Pattern[str]:
    """The condition is the subject of "is/are", near the start of the sentence."""
    return re.compile(
        # Optional "A"/"The" or "Anatomically,", then at most two words such as
        # "ovarian" or an alias left by expansion ("ot ovarian torsion is ...").
        # The strict ending below rejects "the exact cause of PCOS is unknown".
        r"^(?:(?:a|an|the)\s+|\w+ly,\s+)?(?:[\w-]+\s+){0,2}"
        rf"(?:{TOPIC_PATTERNS[topic].pattern})(?:\s+[\w-]+){{0,2}}?"
        r"(?:\s*\([^)]{0,80}\))?\s+(?:(?:is|are)\s+(?!" + NOT_DEFINING + r")"
        r"|refers\s+to|describes|means)\b"
    )


def question_concepts(
    question: str, topic: Topic, intents: tuple[Intent, ...] = ()
) -> dict[str, frozenset[str]]:
    """The question's own content words, each with the words that answer it.

    A concept counts once however many of its synonyms a sentence uses, so
    "malignant ... cancer" does not outscore "most ... are benign". A word that
    signals the question type ("treated") also accepts that type's vocabulary
    ("management").
    """
    topic_stems = {stem(w) for w in TOPIC_SEARCH_TERMS[topic]}
    concepts: dict[str, frozenset[str]] = {}
    lay = lay_terms(normalise(question))
    for word in tokenize(normalise(question)):
        if (
            word in QUESTION_WORDS
            or word in FRAMING
            or len(word) <= 2
            or TOPIC_PATTERNS[topic].fullmatch(word)
            or stem(word) in topic_stems
            # Everyday words for the condition itself ("twisted" for torsion)
            # name the topic; they are not part of what is being asked.
            or topic_stems & {stem(t) for t in lay.get(word, ())}
            # The organ alone ("ovary") is context, unless part of an everyday
            # phrase such as "one ovary".
            or (ORGAN.fullmatch(word) and word not in lay)
        ):
            continue
        related = {stem(w) for w in (*RELATED.get(word, ()), *lay.get(word, ()))}
        for intent in intents:
            vocabulary = {stem(w) for w in INTENT_RULES[intent][1]}
            if stem(word) in vocabulary:
                related |= vocabulary
        concepts[stem(word)] = frozenset({stem(word), *related})
    return concepts


def trace_sentences(
    understanding: QuestionUnderstanding,
    question: str,
    hits: list[DevHit],
    index: DevIndex,
) -> list[SentenceTrace]:
    """Score every sentence of the retrieved passages, recording the reasons."""
    topic = understanding.topic
    concepts = question_concepts(question, topic, understanding.intents)
    concept_stems = set().union(*concepts.values()) if concepts else set()
    intent_stems = {
        stem(w) for i in understanding.intents for w in INTENT_RULES[i][1]
    } - concept_stems
    specific = [i for i in understanding.intents if i is not Intent.DEFINITION]
    # "What are the symptoms ...?" asks for symptoms, not a definition.
    defining = Intent.DEFINITION in understanding.intents and not specific
    defines = _definition_pattern(topic)

    traces: list[SentenceTrace] = []
    for rank, hit in enumerate(hits[:MAX_PASSAGES]):
        source = index.sources.get(hit.passage.source_id)
        if source is None:
            continue

        def expand(text: str, source=source) -> str:
            return normalise(search_text(source, "", text))

        named_before = False
        previous: str | None = None
        for sentence in sentences(hit.passage.text):
            expanded = expand(sentence)
            names_topic = bool(TOPIC_PATTERNS[topic].search(expanded))
            prior, prior_named = previous, named_before
            previous, named_before = sentence, named_before or names_topic
            trace = partial(SentenceTrace, hit.passage.id, rank, sentence)
            reason = rejection(sentence)
            if reason:
                traces.append(trace(reason))
                continue
            display, about_topic = sentence, names_topic
            if NEEDS_CONTEXT.search(sentence):
                # Show the sentence it leans on, or do not show it at all.
                if (
                    prior is None
                    or rejection(prior) is not None
                    or NEEDS_CONTEXT.search(prior)
                    or not prior_named
                ):
                    traces.append(trace("unresolved_antecedent"))
                    continue
                display, about_topic = f"{prior} {sentence}", True
            stems = frozenset(terms_of(expanded))
            matched = frozenset(k for k, c in concepts.items() if c & stems)
            intent = len(intent_stems & stems)
            is_definition = defining and bool(defines.search(expanded))
            section = hit.section_match and about_topic
            shaped = any(
                ANSWER_SHAPES[i].search(expanded)
                for i in understanding.intents
                if i in ANSWER_SHAPES
            )
            if not (
                matched
                or is_definition
                or (intent and about_topic)
                or (defining and section)
            ):
                traces.append(trace("unrelated"))
                continue
            parts = {
                "concepts": 2.0 * len(matched),
                "intent_words": float(intent),
                "about_topic": 1.5 * about_topic,
                "definition": 2.0 * is_definition,
                "answer_shape": 1.5 * shaped,
                # Passage-level signals break ties; sentence evidence decides.
                # A "what is" question has no content words, so there the
                # matching section (Introduction, Definition) is the evidence.
                "section": (1.5 if defining else 0.5) * section,
                "general": 1.0
                * bool(
                    # About the subject: "Most cysts ...", not "... for most women".
                    GENERAL.search(" ".join(sentence.split()[:8]))
                    or (
                        Intent.TREATMENT in understanding.intents
                        and TREATMENT_OVERVIEW.search(sentence)
                    )
                ),
                "rank": max(0.0, 0.5 - 0.05 * rank),
                "length": -min(
                    LENGTH_PENALTY, max(0, len(sentence) - LENGTH_FREE) / LENGTH_FREE
                ),
                "audience": AUDIENCE_WEIGHT[source.audience],
                "speculative": -1.0 * bool(SPECULATIVE.search(sentence)),
                "to_clinicians": -2.0 * bool(TO_CLINICIANS.search(sentence)),
                "demonstrative": -1.5
                * bool(display == sentence and DEMONSTRATIVE_NOUN.search(sentence)),
            }
            traces.append(
                trace(
                    None,
                    tuple((k, v) for k, v in parts.items() if v),
                    display,
                    matched,
                    bool(CONDITIONAL.match(sentence)),
                    frozenset(terms_of(expand(display))),
                    is_definition,
                )
            )
    return traces


def _select(
    traces: list[SentenceTrace],
    concept_count: int,
    multi_part: bool,
    risk: bool = False,
    pregnancy_asked: bool = True,
) -> list[SentenceTrace]:
    ranked = sorted(
        (t for t in traces if t.rejected is None), key=lambda t: (-t.score, t.rank)
    )
    if not ranked or ranked[0].score < MIN_SCORE:
        return []
    chosen: list[SentenceTrace] = []
    for candidate in ranked:
        if len(chosen) == MAX_POINTS or candidate.score < MIN_SCORE:
            break
        # A sentence shown with its context replaces the bare context sentence.
        merged = next((c for c in chosen if c.display in candidate.display), None)
        others = [c for c in chosen if c is not merged]
        if any(candidate.display in c.display for c in others):
            continue
        if sum(c.passage_id == candidate.passage_id for c in others) >= MAX_PER_PASSAGE:
            continue
        if sum(len(c.display) for c in others) + len(candidate.display) > (
            MAX_ANSWER_CHARS
        ):
            continue
        if merged is None and any(
            _overlap(candidate.stems, c.stems) > DUPLICATE_OVERLAP for c in chosen
        ):
            continue
        if merged is not None:
            chosen[chosen.index(merged)] = candidate
        else:
            chosen.append(candidate)
    if not pregnancy_asked:
        general = [c for c in chosen if not PREGNANCY.search(c.display)]
        if general:
            chosen = general
    # Ordering. A definition answers "what is" first. A hypothetical or a
    # subset ("If ...", "Rarely, ...") stays in the answer but never leads.
    for prefer in (lambda c: c.definition, lambda c: not c.conditional):
        if chosen and not prefer(chosen[0]):
            lead = next((c for c in chosen if prefer(c)), None)
            if lead is not None:
                chosen.remove(lead)
                chosen.insert(0, lead)
    # Balance: an effect sentence leads a risk answer that is otherwise only
    # reassurance, but never one that answers less of the question.
    if risk and chosen and not any(_states_effect(c) for c in chosen[:2]):
        floor = max(
            len(chosen[0].concepts),
            MIN_CONCEPT_SHARE * concept_count if concept_count >= 2 else 0,
        )
        later = next(
            (c for c in chosen[2:] if _states_effect(c) and len(c.concepts) >= floor),
            None,
        )
        effect = later or next(
            (
                t
                for t in ranked
                if t.score >= MIN_SCORE
                and _states_effect(t)
                and len(t.concepts) >= floor
                and not any(
                    t.display in c.display
                    or c.display in t.display
                    or _overlap(t.stems, c.stems) > DUPLICATE_OVERLAP
                    for c in chosen
                )
            ),
            None,
        )
        if effect is not None:
            if effect in chosen:
                chosen.remove(effect)
            chosen = [effect, *chosen][:MAX_POINTS]
    elif risk and chosen and REASSURANCE.search(chosen[0].display):
        lead = next(
            (
                c
                for c in chosen[:2]
                if _states_effect(c) and len(c.concepts) >= len(chosen[0].concepts)
            ),
            None,
        )
        if lead is not None:
            chosen.remove(lead)
            chosen.insert(0, lead)
    # Abstain when the answer misses most of what was asked: the first sentence
    # must address it, or for a two-part question the answer as a whole.
    if chosen and concept_count >= 2:
        covered = (
            set().union(*(c.concepts for c in chosen))
            if multi_part
            else chosen[0].concepts
        )
        if len(covered) < MIN_CONCEPT_SHARE * concept_count:
            return []
    return chosen


def compose_dev_answer(
    understanding: QuestionUnderstanding,
    question: str,
    hits: list[DevHit],
    index: DevIndex,
) -> AnswerResponse | None:
    """Return a cited answer, or None when the evidence does not clear the bar."""
    topic = understanding.topic
    traces = trace_sentences(understanding, question, hits, index)
    chosen = _select(
        traces,
        len(question_concepts(question, topic, understanding.intents)),
        multi_part=sum(i is not Intent.DEFINITION for i in understanding.intents) > 1,
        risk=Intent.COMPLICATIONS in understanding.intents,
        pregnancy_asked=bool(PREGNANCY.search(question))
        or Intent.FERTILITY in understanding.intents,
    )
    if not chosen:
        return None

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
        short_answer=chosen[0].display,
        key_points=tuple(
            AnswerKeyPoint(text=c.display, citation_ids=(c.passage_id,)) for c in chosen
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
