"""Resolve production hash-ID citations from current eligible evidence snapshots.

A reference proves provenance only, never medical claim support. Display metadata
comes from the authoritative registry. Legacy positional fixtures have an explicit
separate interface in legacy_citations and cannot enter this production resolver.
"""

from collections.abc import Iterable, Mapping

from app.schemas.educational import SourceReference, Topic
from app.schemas.evidence import EvidencePassage
from app.schemas.knowledge import CuratedPassage, KnowledgeSource
from app.services.evidence_passages import validate_evidence_passage


class CitationError(ValueError):
    """A citation cannot be traced to current eligible retrieved evidence."""


def resolve_citations(
    cited_passage_ids: Iterable[str],
    retrieved: Iterable[EvidencePassage],
    sources: Mapping[str, KnowledgeSource],
    approved_passages: Mapping[str, CuratedPassage],
    *,
    topic: Topic,
) -> list[SourceReference]:
    """Validate the whole eligible set, then resolve IDs in first-cited order.

    Caller supplies current authoritative records, not index flags or metadata.
    A changed/revoked approval or registry snapshot invalidates stale evidence.
    Never infer a source by parsing or repairing an unknown passage identifier.
    """
    passages: dict[str, EvidencePassage] = {}
    for passage in retrieved:
        if not isinstance(passage, EvidencePassage):
            raise CitationError("Production citations require EvidencePassage records")
        try:
            checked = validate_evidence_passage(
                passage, sources, approved_passages, topic
            )
        except ValueError:
            raise CitationError(
                "Retrieved passage failed current provenance checks"
            ) from None
        if checked.id in passages:
            raise CitationError("Duplicate retrieved passage ID")
        passages[checked.id] = checked

    references: dict[str, SourceReference] = {}
    for passage_id in cited_passage_ids:
        if not isinstance(passage_id, str) or passage_id not in passages:
            raise CitationError("Cited passage was not retrieved in the eligible set")
        passage = passages[passage_id]
        source = sources[passage.source_id]
        if source.id not in references:
            references[source.id] = SourceReference(
                id=source.id,
                title=source.title,
                publisher=source.publisher,
                url=source.url,
            )
    return list(references.values())
