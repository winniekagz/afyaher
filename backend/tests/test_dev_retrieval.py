"""Development library search. Fictional passages only; topics are real labels."""

import json

import pytest

from app.schemas.dev_evidence import DevSource
from app.services.dev_retrieval import DevIndex, DevLibraryError, source_allowed
from app.services.dev_sources import build_passages, search_text
from app.services.query_understanding import Intent


def make_source(id_="fictional-torsion-notes", topics=("ovarian-torsion",), **extra):
    return DevSource.model_validate(
        {
            "id": id_,
            "topics": list(topics),
            "title": "Fictional notes",
            "publisher": "Fictional Press",
            "url": "https://example.invalid/notes",
            "licence": "CC BY 4.0",
            "retrieved_on": "2026-12-16",
            "file": "notes.txt",
            "format": "text",
        }
        | extra
    )


TORSION = make_source(search_aliases={"OT": "ovarian torsion"})
SECTIONS = [
    ("Introduction", "OT is a twisted lantern of the harbour."),
    ("Clinical presentation", "OT brings sudden lantern flicker and harbour noise."),
    ("Management", "Lantern keepers untwist the OT lantern quickly."),
    ("Unrelated", "Bakers knead bread at dawn in the market."),
]
OTHER = make_source(
    "fictional-ovary-notes", topics=("ovarian-torsion", "ovarian-cysts")
)
OTHER_SECTIONS = [("Review", "Removing one ovary changes harbour lantern timing.")]


@pytest.fixture
def index():
    passages = build_passages(TORSION, SECTIONS) + build_passages(OTHER, OTHER_SECTIONS)
    return DevIndex(passages)


def search(index, question, search, intents=(), topic="ovarian-torsion"):
    return index.search(question, search, topic, tuple(intents), limit=5)


def test_aliases_expand_search_text_but_not_display_text():
    passage = build_passages(TORSION, SECTIONS[:1])[0]
    assert passage.text == "OT is a twisted lantern of the harbour."
    assert "ovarian torsion" in passage.search_text
    assert search_text(TORSION, "Intro", "BOTH words") == "Intro\nBOTH words"


def test_section_hint_lifts_the_matching_section(index):
    hits = search(
        index, "flicker", "lantern ovarian torsion symptoms", [Intent.SYMPTOMS]
    )
    assert hits[0].passage.section == "Clinical presentation"
    assert hits[0].section_match


def test_topic_filter_excludes_other_conditions(index):
    assert search(index, "lantern", "lantern", topic="pcos") == []


def test_passage_not_about_topic_needs_two_shared_words(index):
    one_word = search(index, "timing", "timing", topic="ovarian-cysts")
    assert one_word == []
    two_words = search(
        index, "removing ovary timing", "removing ovary timing", topic="ovarian-cysts"
    )
    assert [h.passage.source_id for h in two_words] == ["fictional-ovary-notes"]


def test_unrelated_passage_is_never_returned(index):
    hits = search(index, "lantern", "lantern ovarian torsion")
    assert all("Bakers" not in h.passage.text for h in hits)


def test_no_matching_words_means_no_evidence(index):
    assert search(index, "zebra", "zebra") == []


def test_results_are_deterministic(index):
    first = search(index, "lantern", "lantern ovarian torsion")
    assert first == search(index, "lantern", "lantern ovarian torsion")


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        json.dumps({"scope": "production", "passages": []}),
        json.dumps({"scope": "development_unreviewed", "passages": [{"id": "x"}]}),
    ],
)
def test_load_rejects_bad_library_files(tmp_path, payload):
    path = tmp_path / "dev_passages.json"
    path.write_text(payload, "utf-8")
    with pytest.raises(DevLibraryError):
        DevIndex.load(path)


def test_load_missing_library_fails(tmp_path):
    with pytest.raises(DevLibraryError):
        DevIndex.load(tmp_path / "missing.json")


def test_alias_keys_are_restricted():
    with pytest.raises(ValueError):
        make_source(search_aliases={"a b(": "x"})


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("diagnosis", "diagnosed"),
        ("diagnostic", "diagnosis"),
        ("remove", "removal"),
        ("removing", "removed"),
        ("treatment", "treat"),
        ("symptoms", "symptom"),
    ],
)
def test_stem_joins_word_forms(a, b):
    from app.services.dev_retrieval import stem

    assert stem(a) == stem(b)


def test_stem_leaves_short_words_alone():
    from app.services.dev_retrieval import stem

    assert stem("pcos") == "pcos"
    assert stem("uses") == "uses"


def test_definition_questions_prefer_defining_passages():
    source = make_source("fictional-fibroid-notes", topics=("uterine-fibroids",))
    passages = build_passages(
        source,
        [
            (
                "Overview",
                "Fibroids appear in many lantern studies and harbour reports.",
            ),
            ("Basics", "Uterine fibroids are growths of lantern glass in the harbour."),
        ],
    )
    hits = DevIndex(passages).search(
        "what are fibroids", "fibroids", "uterine-fibroids", (Intent.DEFINITION,)
    )
    assert hits[0].passage.section == "Basics"


def _payload(passages, sources):
    return json.dumps(
        {
            "scope": "development_unreviewed",
            "passages": [p.model_dump(mode="json") for p in passages],
            "sources": [s.model_dump(mode="json") for s in sources],
        }
    )


def test_load_keeps_source_metadata(tmp_path):
    path = tmp_path / "dev_passages.json"
    path.write_text(_payload(build_passages(TORSION, SECTIONS), [TORSION]), "utf-8")
    loaded = DevIndex.load(path)
    assert loaded.sources[TORSION.id].title == "Fictional notes"


def test_load_rejects_passage_without_listed_source(tmp_path):
    path = tmp_path / "dev_passages.json"
    path.write_text(_payload(build_passages(TORSION, SECTIONS), []), "utf-8")
    with pytest.raises(DevLibraryError):
        DevIndex.load(path)


@pytest.mark.parametrize(
    "fields",
    [
        {"licence": "CC BY-NC-ND 4.0"},
        {"url": "https://my.clevelandclinic.org/example"},
    ],
)
def test_restricted_material_is_not_loaded(tmp_path, fields):
    source = make_source(search_index_permitted=True, **fields)
    passages = build_passages(source, [("Intro", "Fictional sample.")])
    path = tmp_path / "library.json"
    path.write_text(
        json.dumps(
            {
                "scope": "development_unreviewed",
                "sources": [source.model_dump(mode="json")],
                "passages": [p.model_dump(mode="json") for p in passages],
            }
        )
    )
    index = DevIndex.load(path)
    assert not index.sources and not index.docs


ND_ID = "statpearls-ovarian-cyst"
ND_URL = "https://www.ncbi.nlm.nih.gov/books/NBK560541/"


@pytest.mark.parametrize(
    ("fields", "allowed"),
    [
        # Owner-allowed (A-26) no-derivatives article with its flag on.
        ({"search_index_permitted": True}, True),
        # The flag alone is not enough without the owner record, and vice versa.
        ({"search_index_permitted": False}, False),
        ({"search_index_permitted": True, "url": "https://example.invalid/x"}, False),
    ],
)
def test_no_derivatives_needs_owner_record_and_flag(fields, allowed):
    source = make_source(
        ND_ID,
        topics=("ovarian-cysts",),
        **({"licence": "CC BY-NC-ND 4.0", "url": ND_URL} | fields),
    )
    assert source_allowed(source) is allowed


def test_unknown_no_derivatives_article_stays_out():
    source = make_source(
        "another-nc-nd-article", licence="CC BY-NC-ND 4.0", search_index_permitted=True
    )
    assert not source_allowed(source)


def test_cleveland_clinic_is_never_allowed():
    source = make_source(
        ND_ID,
        url="https://my.clevelandclinic.org/x",
        publisher="Cleveland Clinic",
        search_index_permitted=True,
    )
    assert not source_allowed(source)
