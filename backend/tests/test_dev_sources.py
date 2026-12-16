"""ADR-01 development sources. Fictional text only: no third-party content."""

import json

import pytest
from pydantic import ValidationError

from app.schemas.dev_evidence import DevPassage, DevSource, DevSourceManifest
from app.services.dev_sources import (
    DevSourceError,
    build_passages,
    parse_bioc,
    parse_html,
    parse_text,
    passages_for_source,
)


def source(**changes) -> DevSource:
    values = {
        "id": "fictional-lantern-review",
        "topics": ["pcos"],
        "title": "A fictional lantern review",
        "publisher": "Fictional Press",
        "url": "https://example.invalid/lanterns",
        "licence": "CC BY 4.0",
        "retrieved_on": "2026-12-16",
        "file": "lanterns.bioc.json",
        "format": "bioc_json",
    }
    return DevSource.model_validate(values | changes)


def bioc(*passages) -> str:
    items = [
        {"infons": {"section_type": s, "type": t}, "text": text}
        for s, t, text in passages
    ]
    return json.dumps([{"documents": [{"passages": items}]}])


BIOC = bioc(
    ("TITLE", "front", "A fictional lantern review"),
    ("ABSTRACT", "abstract", "Lanterns glow at dusk."),
    ("INTRO", "title_1", "1. Origins"),
    ("INTRO", "paragraph", "Lanterns began in the old harbour."),
    ("INTRO", "title_2", "1.1. Wicks"),
    ("INTRO", "paragraph", "Wicks are woven from reeds."),
    ("METHODS", "title_1", "2. Experimental Lanterns"),
    ("METHODS", "paragraph", "Glass lanterns are still being tested."),
    ("FIG", "fig_caption", "Figure 1. A lantern."),
    ("REF", "title", "References"),
    ("REF", "ref", "Smith 2020."),
    ("AUTH_CONT", "title_1", "Funding Statement"),
    ("AUTH_CONT", "paragraph", "Funded by nobody."),
)


def test_bioc_keeps_body_paragraphs_with_heading_paths():
    sections = parse_bioc(BIOC, exclude=["2. Experimental"])
    assert sections == [
        ("Abstract", "Lanterns glow at dusk."),
        ("1. Origins", "Lanterns began in the old harbour."),
        ("1. Origins › 1.1. Wicks", "Wicks are woven from reeds."),
    ]


def test_bioc_subheading_resets_when_a_new_top_heading_starts():
    sections = parse_bioc(BIOC)
    assert ("2. Experimental Lanterns", "Glass lanterns are still being tested.") in (
        sections
    )


@pytest.mark.parametrize("raw", ["not json", "[]", '{"documents": []}'])
def test_bioc_rejects_other_documents(raw):
    with pytest.raises(DevSourceError):
        parse_bioc(raw)


HTML = """<html><head><script>steal()</script><title>x</title></head><body>
<nav><p>Menu link</p></nav>
<p>Text before any heading is page furniture.</p>
<h2>Introduction</h2><p>Lanterns &amp; wicks <b>glow</b>.</p>
<h3>Colours</h3><ul><li>Amber light.</li></ul>
<table><tr><td><p>Table cell</p></td></tr></table>
<h2>Review Questions</h2><p>Quiz text.</p>
<h2>References</h2><p>Smith 2020.</p>
<footer><p>Footer</p></footer></body></html>"""


def test_html_keeps_headed_body_text_only():
    assert parse_html(HTML) == [
        ("Introduction", "Lanterns & wicks glow."),
        ("Introduction › Colours", "Amber light."),
    ]


def test_html_exclusion_is_case_insensitive_prefix():
    assert parse_html(HTML, exclude=["introduction"]) == []


def test_passages_stay_within_one_section_and_are_hash_identified():
    sections = [("A", "One."), ("A", "Two."), ("B", "Three.")]
    passages = build_passages(source(), sections, max_chars=100)
    assert [(p.section, p.text) for p in passages] == [
        ("A", "One.\n\nTwo."),
        ("B", "Three."),
    ]
    assert all(p.id.startswith("fictional-lantern-review-p-") for p in passages)
    assert all(p.scope == "development_unreviewed" for p in passages)
    assert [p.position for p in passages] == [0, 1]


def test_long_paragraph_is_split_and_ids_are_stable():
    text = " ".join(
        f"Lantern keeper {n} walks the long harbour wall." for n in range(10)
    )
    sections = [("A", text)]
    first = build_passages(source(), sections, max_chars=120)
    assert len(first) > 1 and all(len(p.text) <= 120 for p in first)
    assert [p.id for p in first] == [
        p.id for p in build_passages(source(), sections, 120)
    ]


def test_identical_text_is_kept_once_even_across_sections():
    passages = build_passages(source(), [("A", "Same."), ("B", "Same.")])
    assert len(passages) == 1  # IDs come from text, so one passage per text


def test_passages_for_source_reads_the_named_file(tmp_path):
    (tmp_path / "lanterns.bioc.json").write_text(BIOC, "utf-8")
    passages = passages_for_source(source(), tmp_path)
    assert passages[0].section == "Abstract"


def test_missing_or_empty_source_fails(tmp_path):
    with pytest.raises(DevSourceError, match="cannot read"):
        passages_for_source(source(), tmp_path)
    (tmp_path / "lanterns.bioc.json").write_text(bioc(), "utf-8")
    with pytest.raises(DevSourceError, match="no body text"):
        passages_for_source(source(), tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        {"file": "../escape.json"},
        {"topics": []},
        {"topics": ["diabetes"]},
        {"url": "file:///etc/passwd"},
        {"approved_at": "2026-12-01"},
        {"licence": " "},
    ],
)
def test_manifest_entry_rejects_unsafe_values(change):
    with pytest.raises(ValidationError):
        source(**change)


def test_manifest_must_declare_development_scope():
    with pytest.raises(ValidationError):
        DevSourceManifest.model_validate(
            {"scope": "production", "sources": [source().model_dump(mode="json")]}
        )


def test_dev_passage_cannot_claim_another_scope():
    passage = build_passages(source(), [("A", "One.")])[0]
    data = passage.model_dump() | {"scope": "production"}
    with pytest.raises(ValidationError):
        DevPassage.model_validate(data)


TEXT = """Preamble without a heading is ignored.

# Introduction

Lanterns glow
across two lines.

## Wicks

Wicks are woven.

# References

Smith 2020.
"""


def test_text_uses_markdown_headings_and_joins_wrapped_lines():
    assert parse_text(TEXT) == [
        ("Introduction", "Lanterns glow across two lines."),
        ("Introduction › Wicks", "Wicks are woven."),
    ]


def test_text_exclusions_apply_to_nested_headings():
    assert parse_text(TEXT, exclude=["Introduction"]) == []
