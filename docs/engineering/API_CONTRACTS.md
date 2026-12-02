# API contracts

Generated schema: [../api/openapi.json](../api/openapi.json) (verified identical to
`app.openapi()` on 2 Dec 2026). This document explains *behaviour* and separates
**Implemented** from **Proposed**. Base path `/api/v1`. No authentication exists
(Proposed: access gate, D-03).

## Implemented

| Method | Path | Purpose | Notes |
| --- | --- | --- | --- |
| GET | `/health` | Liveness | `{"status":"ok","service":"afyaher-api"}`; not a readiness probe |
| POST | `/questions` | Ask flow | Always a non-answer outcome today |
| GET | `/knowledge/sources?topic=` | Registry metadata | PCOS only; cysts/torsion return `[]` |
| POST | `/knowledge/search` | Retrieval candidates | Internal-grade; public; no rate limit (F-06) |
| POST | `/education/ask` | Legacy stub | Echoes the question; unused by frontend (F-06) |

### POST `/questions`

Request (`extra=forbid`): `{ "topic": "pcos"|"ovarian-cysts"|"ovarian-torsion", "question": string }`.
Question is trimmed, needs at least 3 non-whitespace characters, at most 2,000.

Response `QuestionResponse` (`schemas/questions.py`):

| Field | Type | Constraint today |
| --- | --- | --- |
| `status` | `insufficient_evidence` \| `clarification_needed` \| `out_of_scope` \| `urgent_guidance` \| `service_unavailable` | `answered` is **not representable** |
| `reason` | `urgent_notice`, `personal_advice`, `unsupported_topic`, `topic_mismatch`, `clarify_topic`, `no_approved_evidence`, `retrieval_unavailable`, `verification_unavailable` | status/reason pairing is re-checked by the frontend |
| `topic` | enum | echoes request topic only |
| `short_answer`, `uncertainties`, `next_steps`, `suggested_clinician_questions` | text | fixed server strings |
| `key_points`, `citations` | list | `max_length=0` |
| `grounding` | `"not_established"` | literal |
| `disclaimer` | fixed string | frontend rejects any other value |

HTTP: 200 normally, **503** with a body when `service_unavailable`, 413 body >16 KiB,
422 generic (no echo), 429 after 12 requests/60 s per client socket. Always
`Cache-Control: no-store`. The raw question is never returned.

### POST `/knowledge/search`

Request: `{topic, question, limit 1-10}`. Response `status`: `candidates_found` |
`no_matching_evidence` | `retrieval_unavailable` (503). `evidence_sufficiency` is
`not_assessed` or `insufficient`; a match score is ranking only.

T-01 (3 Dec 2026) changes internal contracts only: search hits become frozen
`EvidencePassage` snapshots, pass the whole-batch provenance/citation gate, then
project to the existing response fields. Duplicate or invalid candidates fail
closed through the existing 503 outcome. Public fields, source-level
`SourceReference` values and generated OpenAPI remain unchanged. See
[EVIDENCE_CONTRACT.md](EVIDENCE_CONTRACT.md) for internal signatures and legacy
compatibility; passage-level answer citations still require T-02.

## Proposed (not built, tracked in SPRINT_BACKLOG.md)

### `answered` outcome (T-02) - extractive design

Add `answered` only behind validation that guarantees every item below, otherwise the
service downgrades to `insufficient_evidence`:

```jsonc
{
  "status": "answered",
  "reason": "supported_by_approved_evidence",
  "topic": "pcos",
  "short_answer": "<verbatim sentence(s) from an approved passage>",
  "key_points": [{ "text": "...", "citation_ids": ["who-pcos-p-<hash>"] }],
  "citations": [{
    "id": "who-pcos-p-<hash>",   // opaque, server-issued, must resolve
    "source_id": "who-pcos", "title": "...", "publisher": "...", "url": "https://...",
    "section": "...", "review_status": "approved", "approved_at": "..."
  }],
  "uncertainties": [], "next_steps": [], "suggested_clinician_questions": [],
  "grounding": "extractive_verified"
}
```

Invariants: no citation without a matching key point; no key point without citations;
citation `id` must exist in this request's retrieved set; metadata comes from the
registry, never from model output; unknown ID => whole response replaced by
`insufficient_evidence`.

### Other proposed endpoints

| Path | Purpose | Task |
| --- | --- | --- |
| `GET /ready` | Readiness: Typesense reachable, collection schema OK, manifest loads | T-09 |
| `GET /conditions/{slug}` | Source-backed condition content with review state | not scheduled (T-14 reads the sources API instead) |
| `POST /feedback` | Structured research feedback; no free-text health content | T-20 (needs D-05) |

### Contract rules

- Additive, versioned under `/api/v1`; update `docs/api/openapi.json` via
  `backend/scripts/export_openapi.py` (run as `uv run python -m scripts.export_openapi`).
- Never stream unverified clinical text. If streaming is ever added, only the
  already-validated final answer may be streamed.
- Frontend validates every response at runtime (`frontend/lib/api.ts`); keep that.
