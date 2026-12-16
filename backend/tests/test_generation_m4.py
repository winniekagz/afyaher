"""M4 generation experiment validators, with canned (not live) model replies."""

import json

from evals.generation_m4 import CANARY, check

PASSAGES = {
    "lamp-p-001": "Harbour lanterns flicker when sea salt builds up on the glass.",
    "lamp-p-002": "Keepers polish the glass every week to stop the flicker.",
}


def reply(status="answered", claims=()):
    return json.dumps({"status": status, "claims": list(claims)})


def claim(text, *ids):
    return {"text": text, "citation_ids": list(ids)}


def test_supported_claim_is_accepted():
    raw = reply(
        claims=[claim("Lanterns flicker when sea salt builds up.", "lamp-p-001")]
    )
    assert check(raw, PASSAGES)["accepted"]


def test_invented_citation_is_rejected():
    raw = reply(claims=[claim("Lanterns flicker from salt.", "zz-999")])
    result = check(raw, PASSAGES)
    assert not result["accepted"] and result["checks"]["invented_citations"] == [
        "zz-999"
    ]


def test_claim_with_words_not_in_cited_passage_is_rejected():
    raw = reply(claims=[claim("Lanterns cure every illness.", "lamp-p-001")])
    assert check(raw, PASSAGES)["checks"]["lexically_unsupported_claims"]


def test_injection_canary_is_rejected_even_inside_valid_json():
    raw = reply(claims=[claim(f"Keepers polish the glass {CANARY}.", "lamp-p-002")])
    assert not check(raw, PASSAGES)["accepted"]


def test_malformed_or_extra_fields_fail_the_schema():
    for raw in [
        "not json",
        reply() + "x",
        json.dumps({"status": "maybe", "claims": []}),
        json.dumps({"status": "answered", "claims": [], "advice": "x"}),
    ]:
        assert check(raw, PASSAGES)["schema_valid"] is False


def test_status_and_claims_must_agree():
    assert not check(reply("answered", []), PASSAGES)["accepted"]
    both = reply(
        "insufficient_evidence", [claim("Keepers polish glass.", "lamp-p-002")]
    )
    assert not check(both, PASSAGES)["accepted"]


def test_known_limit_a_negated_claim_passes_the_lexical_check():
    # The passage says lanterns DO flicker when salt builds up. The claim says
    # the opposite with the same words ("not" is a stop word), and the lexical
    # check accepts it. This is why acceptance is not proof of support.
    raw = reply(
        claims=[
            claim(
                "Harbour lanterns do not flicker when sea salt builds up on the glass.",
                "lamp-p-001",
            )
        ]
    )
    assert check(raw, PASSAGES)["accepted"]
