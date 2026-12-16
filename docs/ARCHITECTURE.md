# AfyaHer architecture

Last verified against code: 2 December 2026 (root `33c5f84`, frontend `959bada`).
Sections marked **Implemented** were checked in code; **Proposed** is not built.
Audit: [RELEASE_AUDIT_V0_1.md](audits/RELEASE_AUDIT_V0_1.md).

AfyaHer is a private, local-first prototype for adults. The Next.js frontend is
presentation only. FastAPI owns validation, source policy, retrieval, and safe
failure behavior. PostgreSQL and model generation are not part of this phase.

## System context (Implemented)

```mermaid
flowchart LR
  U["Adult visitor (browser, mobile first)"] --> FE["Next.js 16 frontend<br/>App Router, React 19<br/>presentation only"]
  FE -->|"REST /api/v1, credentials omitted"| API["FastAPI modular monolith"]
  API -->|"search only, 4 s timeout"| TS[("Typesense 30.2<br/>afyaher_knowledge_v2<br/>0 documents today")]
  API --> FILES["backend/data/<br/>sources/*.json registry<br/>approved/passages.json (empty)"]
  FE -. "hardcoded editorial content<br/>lib/content/conditions.ts" .-> FE
  API -. "no LLM, no database,<br/>no persistence" .-> X(( ))
```

Request path for Ask (Implemented): `POST /api/v1/questions` ->
`QuestionLimits` middleware (12/min per socket peer, 16 KiB cap) -> Pydantic validation
-> `screen_question` -> `load_approved_material` -> Typesense search ->
`validate_search_hit` -> canonical `EvidencePassage` -> `assess_provenance` /
`resolve_citations` re-check -> **always** a non-answer outcome. Full detail in
[AI_PIPELINE.md](engineering/AI_PIPELINE.md); contracts in
[API_CONTRACTS.md](engineering/API_CONTRACTS.md).

Deployment (Implemented, local only): `compose.yaml` runs Typesense, backend and
frontend bound to `127.0.0.1`; backend image runs as non-root; no hosting, TLS or
access control exists (Proposed: [DECISION_LOG.md](delivery/DECISION_LOG.md) D-03).

Repository layout: the frontend is a **git submodule**
(`winniekagz/frontend`); the backend and docs live in the root repository. Backend
tests read `frontend/lib/content/question-catalogue.json`, so CI checks out
submodules.

## Proposed v0.1 additions (not built)

- Extractive answer composer, citation validator and claim verifier (T-03..T-05).
- Source-driven condition pages and review badges (T-14).
- Security headers, trusted-proxy-aware rate limiting, access gate (T-09, T-10, T-11, T-12).
- Postgres/pgvector, embeddings, hosted LLM: **deferred**; not required for v0.1.

## Knowledge retrieval

**T-01 implemented 3 Dec 2026:** production retrieval and citation/provenance
validation share the frozen internal `EvidencePassage` contract. Manifest records
(`CuratedPassage`) remain authority inputs; `KnowledgeSearchHit` remains a public
projection. Explicit adapters preserve Typesense v2 IDs and fields without a
collection/API migration. Current registry and approval-record fingerprints
invalidate stale internal snapshots. Positional fixtures are isolated in named
legacy helpers. This establishes provenance only, not claim support or approval
to generate answers. Full lifecycle and internal compatibility changes:
[EVIDENCE_CONTRACT.md](engineering/EVIDENCE_CONTRACT.md).

The backend keeps source metadata in `backend/data/sources/`. Curated passage
review records live separately in `backend/data/approved/passages.json`; that
file is empty until a real passage has permission and qualified review.
`backend/app/services/typesense_store.py` is the Typesense adapter. Typesense
stores passage-level records in the versioned `afyaher_knowledge_v2`
collection. The backend admin key stays server-side.

`POST /api/v1/knowledge/search` returns retrieval candidates and source
provenance. It does not generate an answer. Candidate matches have
`evidence_sufficiency: not_assessed`; no matches abstain, and infrastructure
failures return `retrieval_unavailable`. A Typesense outage never falls back to
the local keyword searcher.

Re-indexing reconciles stored approved records against the current reviewed
passage manifest, removing records that are no longer approved.

The local keyword searcher remains for isolated development fixtures and tests.
It is not a production fallback or a source of answer evidence.

## Boundaries

- Typesense does text search only. There are no embeddings or semantic search.
- A match score ranks passages; it does not establish medical claim support.
- `POST /api/v1/education/ask` is a legacy unavailable stub that the frontend no
  longer calls; `POST /api/v1/questions` is the live question flow. No LLM is
  connected.
- Clinical, privacy, security, and regulatory release review is still required
  before any public or patient use.

## Architecture v2 (proposed, 16 Dec 2026)

**Proposed, not built.** From the 16 Dec 2026 reassessment; the related decisions
are ADR-01…ADR-10 in [DECISION_LOG.md](delivery/DECISION_LOG.md). No full rewrite:
the evidence contract, approval policy, fail-closed behaviour and tests are kept.

One FastAPI service, three workflows:

1. **Knowledge ingestion** (offline, human-gated): registry → permission evidence →
   supplied document → parse → chunk → review manifest → human review → index into
   a scope-specific Typesense collection (production or development, never mixed).
2. **Question answering** (request path): limits and validation → client-held context
   → safety input screen → query understanding → retrieval in one evidence scope →
   provenance (`EvidencePassage`) → sufficiency → **extractive** composer →
   (experimental, flagged, development only: Ollama rewrite) → deterministic
   verification → response. Fallback: rewrite fails → extractive; extractive fails
   → `insufficient_evidence`.
3. **Evaluation and regression** (offline): datasets → runners → metrics →
   committed baselines. CI runs deterministic evaluations; model experiments run
   locally with the model digest, date and hardware recorded.

Target packages (ADR-08: move modules only when a task touches them):
`app/{knowledge,ingestion,retrieval,evidence,answering,safety,inference}`,
`evals/` (not shipped in the image), `lab/` (local experiments, never imported by
`app/`).

Implemented so far: `backend/evals/` retrieval harness and synthetic baselines
(M1, 16 Dec 2026; see [PROGRESS.md](delivery/PROGRESS.md)).
