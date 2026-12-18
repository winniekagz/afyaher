"""Development-only evidence (ADR-01): real but clinically unreviewed sources.

Kept apart from production evidence on purpose: these models carry no approval
fields, and their passages are never eligible for production retrieval. Any
answer built from them must use grounding ``development_unreviewed``.
Source text lives only in the git-ignored ``backend/.local/`` folder.
"""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from app.schemas.educational import Topic
from app.schemas.evidence import ExactText, Sha256
from app.schemas.knowledge import SourceId

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
DEV_SCOPE = "development_unreviewed"


class DevSourceFormat(StrEnum):
    BIOC_JSON = "bioc_json"  # NCBI BioC API output for PMC open-access articles
    HTML = "html"  # a page saved from a browser
    TEXT = "text"  # plain text; "#" lines are headings, blank lines split paragraphs


class SourceAudience(StrEnum):
    PUBLIC = "public"  # written for patients
    CLINICIAN = "clinician"  # clinical review or reference
    RESEARCH = "research"  # research-level review; least suited to lay answers


class DevSource(BaseModel):
    """One entry of the local manifest. Licence is recorded as the page states it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: SourceId
    topics: tuple[Topic, ...] = Field(min_length=1)
    title: Text
    publisher: Text
    url: HttpUrl
    licence: Text
    retrieved_on: date
    file: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]+$")]
    format: DevSourceFormat
    audience: SourceAudience = SourceAudience.CLINICIAN
    exclude_headings: tuple[Text, ...] = ()
    # Abbreviations the source uses, e.g. {"OT": "ovarian torsion"}. Expanded in the
    # search text only; displayed text is never changed. Matched case-sensitively.
    search_aliases: dict[
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9-]{0,15}$")], Text
    ] = Field(default_factory=dict)
    notes: str = ""
    # Owner decision per source: may its text be copied into the local development
    # search index (Typesense, embeddings)? Off unless set in the local manifest.
    search_index_permitted: bool = False


class DevSourceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: Literal["development_unreviewed"]
    sources: tuple[DevSource, ...] = Field(min_length=1)


class DevPassage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    source_id: SourceId
    topics: tuple[Topic, ...] = Field(min_length=1)
    section: Text
    position: int = Field(ge=0)
    text: ExactText
    content_hash: Sha256
    search_text: str  # section + text with aliases expanded; used only for search
    scope: Literal["development_unreviewed"] = DEV_SCOPE
