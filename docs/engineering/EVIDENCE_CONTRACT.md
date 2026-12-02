# Canonical evidence passage contract (T-01)

Implemented 3 December 2026 for release-audit finding **F-03**. This is an internal
engineering contract, not medical claim validation or clinical approval. The real
approved manifest remains empty. All new test prose and approval-shaped metadata
are fictional and isolated from application data.

## Before and after

| Boundary | Stored/input representation | Required fields and authority | Internal output |
| --- | --- | --- | --- |
| Source registration | `KnowledgeSource` in `data/sources/*.json` | ID/topic, publisher/URL, dates, scope, permission evidence, source review, ingested state | Validated source metadata; no passage approval implied |
| Passage review | `CuratedPassage` in `data/approved/passages.json` | Source ID/topic, exact text, section, optional publication date, actual review status/timestamp/qualification | Authoritative approval record, not a retrieved passage |
| Indexing | `make_index_document` | Revalidates source and manifest models, matches source/topic, requires production eligibility and passage approval | `EvidencePassage` -> unchanged Typesense v2 document |
| Search | SDK response with document + integer ranking score | Every v2 provenance field must match the current manifest/registry; index approval flag alone is insufficient | `validate_search_hit` returns `EvidencePassage`; ranking remains separate |
| Provenance assessment | Entire retrieved canonical batch + current source/approval maps + expected topic | Revalidates snapshots and duplicates through `resolve_citations`; any bad item rejects the batch | `EvidenceResult` with canonical candidates or empty abstention |
| Citation resolution | Exact cited IDs, request's retrieved canonical set, current authority maps, expected topic | Recompute current approved snapshot and require complete equality; ID must be in retrieved set | Registry-derived `SourceReference` values, deduplicated by source in citation order |
| API response | `KnowledgeSearchHit` | Projection only after the whole batch passes | Existing public fields and OpenAPI remain unchanged |
| Legacy chunking | `SourcePassage` / `RetrievedPassage` with positional IDs | Fixture/local development format only; not production citation evidence | Explicit legacy helper, or approval-aware `from_legacy_passage` conversion |

Previously the resolver accepted only `<source>-p<position>` while the deployed
index emitted `<source>-p-<24 hex>`. The production resolver now consumes one
canonical shape and accepts the deployed identifiers without repairing them.

## Canonical Pydantic model

`backend/app/schemas/evidence.py` defines frozen, strict, extra-forbidden
`EvidencePassage` and nested `ApprovalProvenance`:

| Field | Meaning |
| --- | --- |
| `id` | Existing v2 deterministic passage ID, opaque to citation callers |
| `source_id` | Registry source ID; must also match the approved record |
| `topic` | Existing `Topic` enum; must match request, registry and manifest |
| `section` | Source location available in today's manifest; no invented page numbers/offsets |
| `text` | Exact approved text; canonical validation does not strip/repair it |
| `content_hash` | Full SHA-256 of UTF-8 text |
| `source_version` | SHA-256 of canonical JSON for the validated registry record |
| `publication_date` | Manifest passage date, or `null` if unknown |
| `approval.approved_at` | Timezone-aware timestamp from the manifest |
| `approval.reviewer_qualification` | Qualification from the manifest; never from the index |
| `approval.record_hash` | SHA-256 of canonical JSON for the complete validated approval record |

`source_version` is a **local metadata snapshot fingerprint**, not a publisher's
revision number or a fingerprint of the full source document. The repository
stores no publisher revision or full-source snapshot. No date, version or review
is invented to fill that gap. Source publication and verification dates are
included in this fingerprint alongside permission/review metadata.

Approval and source fingerprints detect stale internal snapshots even when the
passage ID remains stable. Changing a timestamp, reviewer, permission record,
source title or recorded source date invalidates a previously retrieved snapshot
against the updated authority records. Changing passage text/section/topic/source
also changes its v2 ID. Removing approval or making the source ineligible fails
closed regardless of what an old index document says.

## Explicit adapters and validation

`backend/app/services/evidence_passages.py` owns identity and conversion:

- `from_approved_passage(record, source)` revalidates Pydantic instances (including
  models altered with `model_copy`), verifies source eligibility and approval,
  and builds the immutable snapshot. Normalisation of corrupted instances is
  rejected rather than silently accepted.
- `to_index_document(passage, source)` is the v2 storage projection, used after
  approval validation by `make_index_document`.
- `from_typesense_hit(document, sources, topic, approved_passages)` looks up the
  current record by the exact ID, builds the expected canonical snapshot and
  compares every v2 provenance value and its type. The result is enriched from
  the authoritative records, not index-controlled reviewer/version metadata.
- `validate_evidence_passage(...)` reconstructs the expected snapshot against
  the supplied current records and requires full equality at consumption time.
- `from_legacy_passage(legacy, record, source)` is an explicit migration adapter.
  It requires a valid positional ID, exact text/source/topic match and a real
  eligible approval record; it never infers approval, section or a replacement
  ID from unrelated evidence. Callers cite the returned canonical ID afterwards.

The existing `passage_document_id` and `passage_content_hash` imports remain
available from `typesense_store.py` as compatibility re-exports; their single
implementation now lives with these adapters. V2 identity remains:

```text
text_hash = SHA256(UTF8(text))
identity = source_id + NUL + topic + NUL + section + NUL + text_hash
id = source_id + "-p-" + first_24_hex(SHA256(UTF8(identity)))
```

No Typesense collection migration, schema revision, reindex command, manifest
format change, network API change or database migration is required for T-01.
If a fresh request's current approval authorises the same indexed text and v2
metadata, it is validated against that current approval; historical index review
metadata is never treated as an independent authority.

## Resolver and provenance interfaces

```python
resolve_citations(ids, retrieved, sources, approved_passages, *, topic)
assess_provenance(topic, retrieved, sources, approved_passages)
```

`retrieved` contains `EvidencePassage`, not `KnowledgeSearchHit`, `SourcePassage`
or a bare search document. `sources` and `approved_passages` are authoritative
maps loaded for the request by `load_approved_material`; the latter remains a
map of manifest records, not a second editable canonical store. Consumers
retaining candidates must supply refreshed authority records before resolving
them. Validation does not read files, log, print, persist or fetch source content.
Model serialization warnings are suppressed during defensive revalidation so
corrupted values cannot be leaked through warning output; errors are generic.

Every retrieved candidate is checked, including uncited ones. Duplicate retrieved
IDs, malformed records, missing metadata, source/ID mismatch, wrong topic, altered
content, stale metadata fingerprints and withdrawn approval reject the entire
batch. Unknown cited IDs fail; repeated valid citations to the same source
retain the established source-deduplication behaviour.

`search_approved_knowledge` calls `assess_provenance` before API projection. The
same path is used by `/knowledge/search` and `/questions` retrieval. An invalid
batch becomes `InvalidIndexedPassage`, handled by the existing safe 503 outcomes.
An empty batch still abstains. Valid batches remain `support_assessment_required`
internally and `not_assessed` in the search API. `/questions` still ends in
`verification_unavailable` for valid candidates and cannot publish an answer.

`SourceReference.id` remains a **source-level** identifier for backwards
compatibility. T-02 must define passage-level public citations when an answered
contract is designed; this task does not silently change that public shape.

## Internal breaking changes and legacy compatibility

- `validate_search_hit` returns `EvidencePassage` instead of an API-shaped dict.
- Production `resolve_citations` and `assess_provenance` require current source
  and approval maps plus the expected topic; they reject legacy model inputs.
- Old positional behaviour is retained as `resolve_legacy_citations` in
  `services/legacy_citations.py` and `assess_legacy_provenance` /
  `LegacyEvidenceResult` in `services/legacy_evidence.py`. These historical
  helpers do not establish passage-level approval and are fixture compatibility
  only; production modules do not call them.
- Existing legacy tests retain every assertion, with explicit helper imports.
  New regressions independently test the production contracts. No safety test or
  strict expected failure was removed or relaxed.

## Tradeoffs, limits and remaining gates

Keeping storage inputs and public DTOs separate avoids a Typesense/API migration
while removing their competing roles as internal evidence models. Frozen snapshots
help prevent accidental changes; revalidation, not Python immutability, supplies
the trust check. Fingerprints are change detectors, not signatures or evidence of
an actual qualified review. They cannot detect a publisher changing an upstream
page unless the authoritative local records are updated. Requests use local
registry/manifest snapshots; there is no atomic remote revocation feed. A retained
candidate must be rechecked with current records before later use.

The integration tests execute the real `TypesenseKnowledgeStore`, index adapter,
canonical adapter, provenance gate and citation resolver. The SDK transport is
mocked with fictional responses; no live Typesense engine, medical corpus or
clinical behaviour was validated. Existing question tests retain all abstention
and urgent-before-retrieval checks.

F-03 is resolved at the internal engineering contract boundary. F-01 (no approved
corpus), F-02 (no answered contract), F-04/F-05 (clinical safety/review), F-16
(claim-support and retrieval evaluation), and all deployment/access gates remain
outstanding. This change enables none of them automatically. Next engineering
task: T-02, keeping answer generation disabled while its invariants are defined.
The human source-permission and qualified-review tasks remain prerequisites.
