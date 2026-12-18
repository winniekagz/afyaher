"""Search the local development library (ADR-01). In memory; no extra service.

Ranking is BM25 over each passage's search text, boosted when the passage's
section heading fits the kind of question (causes → "Etiology", symptoms →
"Clinical presentation"). A passage only counts as evidence if it is about the
selected condition or shares at least two content words with the question.
An empty result means insufficient evidence, never permission to answer anyway.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from app.schemas.dev_evidence import DevPassage, DevSource
from app.schemas.educational import Topic
from app.services.query_understanding import (
    QUESTION_WORDS,
    TOPIC_PATTERNS,
    TOPIC_SEARCH_TERMS,
    Intent,
    normalise,
)
from app.services.retrieval import tokenize

# Heading fragments (casefolded) that usually hold the answer to each intent.
SECTION_HINTS: dict[Intent, tuple[str, ...]] = {
    Intent.DEFINITION: (
        "introduction",
        "abstract",
        "key content",
        "overview",
        "what is",
        "what are",
    ),
    Intent.CAUSES: ("etiolog", "aetiolog", "cause", "risk factor", "pathophysiolog"),
    Intent.SYMPTOMS: ("presentation", "symptom", "history and physical", "signs"),
    Intent.DIAGNOSIS: ("evaluation", "diagnos", "ultrasound", "imaging"),
    Intent.TREATMENT: ("treatment", "management", "therap"),
    Intent.COMPLICATIONS: ("complication", "prognosis", "long-term"),
    Intent.FERTILITY: ("fertil", "pregnan", "reproduct"),
    Intent.PREVALENCE: ("epidemiolog", "prevalen", "incidence", "risk factor"),
    Intent.LIFESTYLE: ("lifestyle", "diet"),
}
SECTION_BOOST = 1.6
OWN_WORDS_WEIGHT = 2  # documented; applied as bm25(all) + bm25(own words)
MIN_SHARED_WORDS = 2
_K1, _B = 1.2, 0.75


_SUFFIXES = (
    "ations",
    "ation",
    "ative",
    "ments",
    "ment",
    "ings",
    "ing",
    "tic",
    "ed",
    "es",
    "is",
    "al",
    "s",
    "e",
)


def stem(word: str) -> str:
    """Light suffix stripping so diagnosis/diagnosed and remove/removal meet.

    At most two strips; stems shorter than four letters are left alone."""
    for _ in range(2):
        for suffix in _SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 4:
                word = word[: -len(suffix)]
                break
        else:
            break
    return word


def terms_of(text: str) -> list[str]:
    return [stem(t) for t in tokenize(text)]


# No-derivatives articles the owner allowed for private development search on
# 17 Dec 2026 (A-26): exact quotes with credit, never reworded. Each needs both
# this record and search_index_permitted in the manifest. All-rights-reserved
# sources such as Cleveland Clinic are never allowed.
OWNER_ALLOWED_NC_ND = {
    "pmc7938940-one-ovary-review": "https://pmc.ncbi.nlm.nih.gov/articles/PMC7938940/",
    "pmc9277653-fibroids-review": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9277653/",
    "statpearls-ovarian-cyst": "https://www.ncbi.nlm.nih.gov/books/NBK560541/",
    "mension2024-fibroids-review": "https://doi.org/10.1016/j.jeud.2024.100080",
}


def is_no_derivatives(source: DevSource) -> bool:
    return "nc-nd" in source.licence.casefold()


def source_allowed(source: DevSource) -> bool:
    if "clevelandclinic.org" in (source.url.host or "") or (
        "cleveland clinic" in source.publisher.casefold()
    ):
        return False
    if is_no_derivatives(source):
        return source.search_index_permitted and (
            OWNER_ALLOWED_NC_ND.get(source.id) == str(source.url)
        )
    return True


class DevLibraryError(RuntimeError):
    """The local development library is missing or unreadable."""


@dataclass(frozen=True)
class DevHit:
    passage: DevPassage
    score: float
    section_match: bool


@dataclass(frozen=True)
class _Doc:
    passage: DevPassage
    counts: Counter[str]
    length: int
    lowered: str


class DevIndex:
    def __init__(
        self, passages: list[DevPassage], sources: list[DevSource] | None = None
    ) -> None:
        self.sources = {s.id: s for s in sources or []}
        self.docs: list[_Doc] = []
        for passage in passages:
            counts = Counter(terms_of(passage.search_text))
            lowered = normalise(passage.search_text)
            self.docs.append(_Doc(passage, counts, sum(counts.values()), lowered))
        self.frequency = Counter(t for d in self.docs for t in d.counts)
        total = sum(d.length for d in self.docs)
        self.average_length = total / len(self.docs) if self.docs else 1.0

    @classmethod
    def load(cls, path: Path) -> "DevIndex":
        try:
            payload = json.loads(path.read_text("utf-8"))
            if payload.get("scope") != "development_unreviewed":
                raise ValueError("wrong scope")
            passages = [DevPassage.model_validate(p) for p in payload["passages"]]
            sources = [DevSource.model_validate(s) for s in payload.get("sources", [])]
            known = {s.id for s in sources}
            if any(p.source_id not in known for p in passages):
                raise ValueError("passage without a listed source")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise DevLibraryError(
                f"Cannot load development library: {error}"
            ) from error
        # Keep rights-restricted local files out of both BM25 and Typesense.
        sources = [s for s in sources if source_allowed(s)]
        allowed = {s.id for s in sources}
        return cls([p for p in passages if p.source_id in allowed], sources)

    def _bm25(self, doc: _Doc, terms: set[str]) -> float:
        n = len(self.docs)
        score = 0.0
        for term in terms:
            frequency = doc.counts.get(term, 0)
            if not frequency:
                continue
            df = self.frequency[term]
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            norm = _K1 * (1 - _B + _B * doc.length / self.average_length)
            score += idf * frequency * (_K1 + 1) / (frequency + norm)
        return score

    def search(
        self,
        question: str,
        search_text: str,
        topic: Topic,
        intents: tuple[Intent, ...],
        limit: int = 5,
    ) -> list[DevHit]:
        """Rank passages for ``topic``. ``question`` decides relevance;
        ``search_text`` (from question understanding) decides ranking."""
        terms = set(terms_of(search_text))
        topic_words = {stem(w) for w in TOPIC_SEARCH_TERMS[topic]}
        content = {
            w
            for w in tokenize(normalise(question))
            if w not in QUESTION_WORDS
            and w not in topic_words
            and len(w) > 2
            and not TOPIC_PATTERNS[topic].fullmatch(w)
        }
        hints = tuple(h for i in intents for h in SECTION_HINTS.get(i, ()))
        # "X ... is/are ..." within one sentence: a passage that defines the topic.
        defines = (
            re.compile(
                rf"(?:{TOPIC_PATTERNS[topic].pattern})[^.]{{0,60}}?"
                r"\b(?:is|are|refers to|describes)\b"
            )
            if Intent.DEFINITION in intents
            else None
        )

        hits: list[DevHit] = []
        for doc in self.docs:
            if topic not in doc.passage.topics:
                continue
            about_topic = bool(TOPIC_PATTERNS[topic].search(doc.lowered))
            shared = sum(1 for w in content if w in doc.counts)
            if not about_topic and shared < MIN_SHARED_WORDS:
                continue
            # The user's own words count double; added topic/intent words once.
            score = self._bm25(doc, terms | content) + self._bm25(doc, content)
            if score <= 0:
                continue
            section = doc.passage.section.casefold()
            section_match = any(h in section for h in hints)
            if section_match:
                score *= SECTION_BOOST
            if defines is not None and defines.search(doc.lowered):
                score *= SECTION_BOOST
            hits.append(DevHit(doc.passage, round(score, 4), section_match))
        hits.sort(key=lambda h: (-h.score, h.passage.source_id, h.passage.position))
        return hits[:limit]
