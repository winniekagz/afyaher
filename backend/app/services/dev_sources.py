"""Turn locally saved development sources into passages (ADR-01).

Does not fetch anything. Input is text the owner saved under ``backend/.local``.
Retrieved documents are untrusted data: text is only split, never interpreted.
"""

import json
import re
from collections.abc import Iterable
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path

from app.schemas.dev_evidence import (
    DevPassage,
    DevSource,
    DevSourceFormat,
    DevSourceManifest,
)
from app.services.chunking import DEFAULT_MAX_CHARS, split_paragraph

LOCAL_DIR = Path(__file__).resolve().parents[2] / ".local"
DEV_SOURCES_DIR = LOCAL_DIR / "dev_sources"
DEV_PASSAGES_FILE = LOCAL_DIR / "dev_passages.json"

# Headings that never hold educational body text, in any source.
ALWAYS_EXCLUDED = (
    "references",
    "review questions",
    "continuing education activity",
    "disclosure",
    "acknowledg",
    "funding",
    "author contribution",
    "authors' contribution",
    "authorsʼ contribution",
    "conflict",
    "data availability",
    "institutional review board",
    "informed consent",
    "comment on this article",
)

# BioC passages worth reading: body sections, abstract and plain paragraphs only.
_BIOC_SECTIONS = {"ABSTRACT", "INTRO", "METHODS", "RESULTS", "DISCUSS", "CONCL"}
_BIOC_TEXT_TYPES = {"abstract", "paragraph"}


class DevSourceError(ValueError):
    """A manifest or saved source cannot be processed."""


Section = tuple[str, str]  # (heading path, paragraph text)


def load_manifest(path: Path) -> DevSourceManifest:
    try:
        return DevSourceManifest.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise DevSourceError(f"Cannot read manifest {path.name}: {error}") from error


def _excluded(path: Iterable[str], extra: Iterable[str]) -> bool:
    lowered = [heading.casefold() for heading in path]
    prefixes = [p.casefold() for p in (*ALWAYS_EXCLUDED, *extra)]
    return any(h.startswith(p) for h in lowered for p in prefixes)


def parse_bioc(raw: str, exclude: Iterable[str] = ()) -> list[Section]:
    """Paragraphs with their heading path from NCBI BioC JSON."""
    try:
        collection = json.loads(raw)
        if isinstance(collection, list):
            collection = collection[0]
        passages = collection["documents"][0]["passages"]
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise DevSourceError("Not a BioC JSON document") from error

    exclude = tuple(exclude)
    headings: dict[int, str] = {}
    sections: list[Section] = []
    for passage in passages:
        infons = passage.get("infons", {})
        kind = infons.get("type", "")
        text = " ".join(str(passage.get("text", "")).split())
        if not text:
            continue
        if kind.startswith("title_") and kind[6:].isdigit():
            level = int(kind[6:])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = text
            continue
        if infons.get("section_type") not in _BIOC_SECTIONS:
            continue
        if kind not in _BIOC_TEXT_TYPES:
            continue
        path = [headings[k] for k in sorted(headings)] or ["Abstract"]
        if kind == "abstract":
            path = ["Abstract"]
        if _excluded(path, exclude):
            continue
        sections.append((" › ".join(path), text))
    return sections


class _ArticleHTML(HTMLParser):
    """Collect h2–h4 headings and p/li text; skip page furniture."""

    _SKIP = {"script", "style", "nav", "header", "footer", "aside", "table", "figure"}
    _BLOCKS = {"p", "li"}
    _HEADINGS = {"h2": 2, "h3": 3, "h4": 4}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.current: list[str] | None = None
        self.current_tag = ""
        self.headings: dict[int, str] = {}
        self.items: list[tuple[list[str], str]] = []

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in self._SKIP:
            self.skip_depth += 1
        elif not self.skip_depth and (tag in self._BLOCKS or tag in self._HEADINGS):
            if self.current is None:
                self.current, self.current_tag = [], tag

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in self._SKIP and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.current is None or tag != self.current_tag:
            return
        text = " ".join("".join(self.current).split())
        self.current = None
        if not text:
            return
        if tag in self._HEADINGS:
            level = self._HEADINGS[tag]
            self.headings = {k: v for k, v in self.headings.items() if k < level}
            self.headings[level] = text
        elif self.headings:  # body text starts at the first heading
            self.items.append(([self.headings[k] for k in sorted(self.headings)], text))

    def handle_data(self, data):  # noqa: ANN001
        if self.current is not None and not self.skip_depth:
            self.current.append(data)


def parse_html(raw: str, exclude: Iterable[str] = ()) -> list[Section]:
    parser = _ArticleHTML()
    parser.feed(raw)
    parser.close()
    exclude = tuple(exclude)
    return [
        (" › ".join(path), text)
        for path, text in parser.items
        if not _excluded(path, exclude)
    ]


def parse_text(raw: str, exclude: Iterable[str] = ()) -> list[Section]:
    """Plain text where "#", "##", ... lines are headings (Markdown style)."""
    exclude = tuple(exclude)
    headings: dict[int, str] = {}
    sections: list[Section] = []
    for block in re.split(r"\n\s*\n", raw):
        block = block.strip()
        heading = re.fullmatch(r"(#{1,6})\s+(.+)", block)
        if heading:
            level = len(heading.group(1))
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = " ".join(heading.group(2).split())
            continue
        text = " ".join(block.split())
        if not text or not headings:
            continue
        path = [headings[k] for k in sorted(headings)]
        if not _excluded(path, exclude):
            sections.append((" › ".join(path), text))
    return sections


def search_text(source: DevSource, section: str, text: str) -> str:
    """Section and text, with the source's abbreviations expanded for search."""
    combined = f"{section}\n{text}"
    for short, full in source.search_aliases.items():
        combined = re.sub(rf"\b{re.escape(short)}\b", f"{short} {full}", combined)
    return combined


def _passage_id(source_id: str, text: str) -> str:
    return f"{source_id}-p-{sha256(text.encode()).hexdigest()[:12]}"


def build_passages(
    source: DevSource, sections: list[Section], max_chars: int = DEFAULT_MAX_CHARS
) -> list[DevPassage]:
    """Pack paragraphs of the same section into passages of <= max_chars."""
    chunks: list[tuple[str, str]] = []
    current_section, current = "", ""
    for section, paragraph in sections:
        for piece in split_paragraph(paragraph, max_chars):
            joined = f"{current}\n\n{piece}" if current else piece
            if section == current_section and len(joined) <= max_chars:
                current = joined
                continue
            if current:
                chunks.append((current_section, current))
            current_section, current = section, piece
    if current:
        chunks.append((current_section, current))

    passages: list[DevPassage] = []
    seen: set[str] = set()
    for section, text in chunks:
        passage_id = _passage_id(source.id, text)
        if passage_id in seen:  # identical repeated text adds nothing
            continue
        seen.add(passage_id)
        passages.append(
            DevPassage(
                id=passage_id,
                source_id=source.id,
                topics=source.topics,
                section=section,
                position=len(passages),
                text=text,
                content_hash=sha256(text.encode()).hexdigest(),
                search_text=search_text(source, section, text),
            )
        )
    return passages


def passages_for_source(source: DevSource, directory: Path) -> list[DevPassage]:
    path = directory / source.file
    try:
        raw = path.read_text("utf-8")
    except OSError as error:
        raise DevSourceError(f"{source.id}: cannot read {source.file}") from error
    parse = {
        DevSourceFormat.BIOC_JSON: parse_bioc,
        DevSourceFormat.HTML: parse_html,
        DevSourceFormat.TEXT: parse_text,
    }[source.format]
    sections = parse(raw, source.exclude_headings)
    if not sections:
        raise DevSourceError(f"{source.id}: no body text found in {source.file}")
    return build_passages(source, sections)
