# Sprint backlog: v0.1 research release (Thu 3 Dec to Sun 6 Dec 2026)

Created 2 Dec 2026 from [RELEASE_AUDIT_V0_1.md](../audits/RELEASE_AUDIT_V0_1.md). Effort is
a rough single-agent estimate in hours including tests, not a commitment. **Status** is
verified against code on 2 Dec. Owners: **CC** Claude Code, **CX** Codex, **HUMAN**
(product/clinical/legal; agents must not do these). Lane and parallelism rules:
[AGENT_OWNERSHIP.md](AGENT_OWNERSHIP.md). Release gates: [RELEASE_CHECKLIST.md](../quality/RELEASE_CHECKLIST.md).

Dependencies on a human decision are shown as `D-nn` ([DECISION_LOG.md](DECISION_LOG.md)).
Every task: tests with synthetic data only; no secrets; no new dependency without
approval (marked **needs approval**); do not mark anything clinically approved.

## Critical path (not engineering)

| ID | Task | Owner | Why it dominates |
| --- | --- | --- | --- |
| T-25 | Appoint clinical reviewer; supply red-flag list; approve condition copy + passages | HUMAN | Without it the release is Mode A (non-clinical demo) |
| T-26 | Verify reuse permission for each source; choose cysts/torsion sources (D-04) | HUMAN | 0 sources are permitted today |
| T-27 | Decide hosting and tester access (D-03), release mode (D-02) | HUMAN | Blocks T-11 |

## P0: evidence-backed Q&A (backend, CC lane B1)

### T-01 Unify the passage and citation contract
- **Problem:** Three passage shapes; `resolve_citations` cannot validate production IDs (F-03).
- **Outcome:** One immutable `EvidencePassage` (id, source_id, topic, section, exact text/hash, source metadata fingerprint, publication_date, nested approval provenance) shared by indexing/retrieval, `resolve_citations` and `assess_provenance`. Legacy positional fixtures are isolated behind explicit helpers and an approval-aware adapter.
- **Status:** Implemented 3 Dec 2026 for the explicit user-assigned T-01 task (Codex). F-03 resolved at the internal contract boundary; no medical answer/citation display enabled. Verification: see [PROGRESS.md](PROGRESS.md), [contract](../engineering/EVIDENCE_CONTRACT.md).
- **Files:** `backend/app/schemas/evidence.py`; `services/{evidence_passages,citations,evidence,knowledge_search,typesense_store,legacy_citations,legacy_evidence}.py`; schema boundary comments; `tests/test_evidence_contract.py`; legacy test imports only in `test_passages.py`, `test_evidence.py`, `test_retrieval.py`; architecture/pipeline/API/decision/progress documentation.
- **Depends:** none.
- **Acceptance:** a hit from `validate_search_hit` round-trips to `EvidencePassage`; a real hash-ID resolves; unknown, duplicate, wrong-topic, synthetic, unapproved and mutated IDs each raise `CitationError`; no existing test weakened.
- **Tests:** new unit tests for each rejection above; property-style test that any single-character ID mutation fails.
- **Safety:** unknown ID fails closed; display metadata only from registry.
- **Effort:** 5 h. **Owner:** CC.

### T-02 Answered response contract
- **Problem:** `answered` cannot be represented (F-02), so no answer can ship even when evidence exists.
- **Outcome:** `AnswerResponse` per [API_CONTRACTS.md](../engineering/API_CONTRACTS.md): key points each carrying citation IDs; citations carrying section and review status; invariants enforced by validators; `QuestionResponse` stays strict for non-answers. OpenAPI regenerated.
- **Status:** Schema implemented, not exposed (16 Dec 2026). `AnswerResponse` and its invariants are in `schemas/questions.py`, with 28 tests in `tests/test_answer_contract.py`. **Deviations:** (1) the route's `response_model` and `docs/api/openapi.json` are unchanged until T-05, because publishing a status that nothing returns would mislead the frontend; (2) `grounding` also accepts `development_unreviewed` (paired with reason `development_evidence_unreviewed`), and then *no* citation may present approval. This is for the proposed ADR-01 development library, and it is never production-eligible. `extractive_verified` requires every citation to be `approved` with `approved_at`.
- **Files:** `backend/app/schemas/questions.py`, `docs/api/openapi.json`, `tests/test_questions.py`, `tests/test_openapi.py`.
- **Depends:** T-01.
- **Acceptance:** schema rejects an answered response with an uncited key point, a citation without a key point, empty citations, or `grounding` other than `extractive_verified`.
- **Tests:** schema-level negative tests; OpenAPI in-sync test.
- **Safety:** schema is the last line of defence; keep `extra=forbid`.
- **Effort:** 3 h. **Owner:** CC.

### T-03 Sufficiency gate and extractive answer composer
- **Problem:** Retrieval ends at `not_assessed` (stage 7-8 of the pipeline).
- **Outcome:** `services/extractive.py`: given eligible passages, require a minimum evidence threshold (documented constants), then compose `short_answer`/`key_points` from **verbatim** sentences with passage IDs. No model.
- **Status:** Not started.
- **Files:** `backend/app/services/extractive.py` (new), `tests/test_extractive.py` (new).
- **Depends:** T-01, T-02.
- **Acceptance:** insufficient overlap returns "insufficient"; composed text is a substring of a cited passage; deterministic output.
- **Tests:** synthetic passages only; boundary cases at the threshold; empty and one-passage inputs.
- **Safety:** never paraphrase; never concatenate across passages to form a new claim.
- **Effort:** 6 h. **Owner:** CC.

### T-04 Answer validator
- **Problem:** No citation or claim validation on the request path (F-03, F-16).
- **Outcome:** `services/answer_validation.py`: every citation ID in this request's retrieved set; each key point is a verbatim span of a cited passage; no unknown IDs; blocklist for personalised/dosing/diagnostic phrasing; any failure returns a single `invalid` verdict.
- **Status:** Not started.
- **Files:** `backend/app/services/answer_validation.py` (new), `tests/test_answer_validation.py` (new).
- **Depends:** T-01, T-02.
- **Acceptance:** unknown ID, cross-request ID, altered span, uncited point, blocklisted phrase each fail; a clean answer passes.
- **Tests:** mutation tests over a synthetic answer.
- **Safety:** a pass proves traceability and verbatim support only, not clinical correctness.
- **Effort:** 5 h. **Owner:** CC.

### T-05 Wire the answer path behind a flag
- **Problem:** Nothing calls the gate, composer or validator.
- **Outcome:** `answer_question` uses T-03/T-04 when `AFYAHER_ANSWERS_ENABLED=true` (**default false**); any validator failure becomes `insufficient_evidence`. Flag stays off unless the release is Mode B.
- **Status:** Not started.
- **Files:** `backend/app/services/questions.py`, `backend/app/api/v1/questions.py`, `backend/app/core/config.py` (append-only), `tests/test_questions.py`.
- **Depends:** T-03, T-04.
- **Acceptance:** with flag off behaviour is byte-identical to today; with flag on and synthetic eligible passages returns `answered` with valid citations; validator failure and Typesense failure each fall back safely; urgent screen still precedes retrieval.
- **Tests:** end-to-end with a fake `SearchStore`; flag matrix.
- **Safety:** release gate G-C3 must pass before the flag is turned on anywhere reachable by testers.
- **Effort:** 4 h. **Owner:** CC.

## P0: safety, evaluation, hardening

### T-06 Safety screen: rules as data, known gaps, over-trigger fixes
- **Problem:** F-04: verified false negatives and false positives.
- **Outcome:** Rules moved into a declarative, testable structure; the 3 strict-xfail gaps and the two over-trigger cases become real tests; non-English input gets an explicit "English only, please seek care if urgent" outcome (D-07). **Clinical red-flag content is a placeholder until T-25 supplies it; label rules `provisional`.**
- **Status:** Partial (regex, 3 xfail).
- **Files:** `backend/app/services/question_safety.py`, `tests/test_question_catalogue.py`, `tests/test_safety_screen.py` (new).
- **Depends:** T-25 for final rules; engineering part has none.
- **Acceptance:** all listed gap/over-trigger questions behave as the audit expects; catalogue tests still pass; strict xfails removed only when passing.
- **Tests:** table-driven, including negation ("no pain") and hypotheticals; assert no input is echoed.
- **Safety:** conservative direction; non-match never reassures; reviewer must approve before any real user.
- **Effort:** 6 h. **Owner:** CX.

### T-07 Evaluation harness and golden sets
- **Problem:** F-16: no measured quality.
- **Outcome:** `backend/evals/` with JSONL suites and a runner as in [AI_EVALUATIONS.md](../quality/AI_EVALUATIONS.md); CI job fails on safety regressions; prints a metrics table.
- **Status:** Partial (16 Dec 2026, M1): `backend/evals/` retrieval harness, synthetic dataset, recall@k/MRR/no-answer metrics and a CI-checked keyword baseline. Safety, citation and answer suites not started.
- **Files:** `backend/evals/**` (new), `backend/pyproject.toml` (marker only), `.github/workflows/backend.yml` (one step).
- **Depends:** T-06 (cases); T-05 for answer suites.
- **Acceptance:** `uv run pytest -m eval` runs red-flag, personal, insufficient-evidence, injection and citation-integrity suites; report lists counts; no real patient text.
- **Tests:** harness self-tests (a deliberately wrong expectation fails).
- **Safety:** golden set requires clinician sign-off before it is cited as evidence.
- **Effort:** 6 h. **Owner:** CX.

### T-08 Lock down legacy and internal endpoints; expose dates
- **Problem:** F-06, F-10: `/education/ask` echoes raw input; `/knowledge/search` is public; catalogue omits dates the frontend needs.
- **Outcome:** `/education/ask` no longer echoes the question (or is removed from OpenAPI with a deprecation note); `/knowledge/search` disabled unless `AFYAHER_EXPOSE_KNOWLEDGE_SEARCH=true`; `/knowledge/sources` returns `publication_date` and `last_verified_date`.
- **Status:** Not started.
- **Files:** `backend/app/api/v1/education.py`, `api/v1/knowledge.py`, `schemas/catalogue.py`, `docs/api/openapi.json`, related tests.
- **Depends:** none. (**Needs approval** for any removal or contract change; recommended: deprecate, do not delete.)
- **Acceptance:** default config returns 404 for search; sources response includes dates (nullable); frontend contract tests updated in T-14.
- **Tests:** endpoint matrix; OpenAPI sync.
- **Safety:** removes an input-reflection path and a public passage dump.
- **Effort:** 4 h. **Owner:** CX.

### T-09 Backend platform hardening
- **Problem:** F-08, F-17: no security headers, no readiness, no request ID, no safe logging.
- **Outcome:** Middleware adding `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control` defaults; `GET /api/v1/ready` (Typesense reachable, schema OK, manifest loads); request-ID header; JSON logs limited to request ID, route, status, latency, outcome reason.
- **Status:** Not started.
- **Files:** `backend/app/main.py`, `api/v1/health.py`, `core/logging.py` (new), tests.
- **Depends:** none.
- **Acceptance:** headers present on every response; readiness red when Typesense is down; a test asserts logs contain no question text.
- **Tests:** TestClient header test; log-capture privacy test.
- **Safety:** privacy-by-construction logging.
- **Effort:** 5 h. **Owner:** CX.

### T-10 Proxy-aware rate limiting
- **Problem:** F-07: one user behind a proxy can throttle everyone.
- **Outcome:** Limiter keyed on a trusted forwarded address only when `AFYAHER_TRUSTED_PROXY_HOPS` is set; extends to `/knowledge/search` if enabled; documented single-worker limitation or a shared store decision.
- **Status:** Not started.
- **Files:** `backend/app/core/question_limits.py`, `core/config.py` (append-only), `tests/test_questions.py`.
- **Depends:** none.
- **Acceptance:** spoofed `X-Forwarded-For` ignored by default; per-hop key works when configured; 429 and `Retry-After` preserved.
- **Tests:** header-spoof matrix.
- **Safety:** protects availability of the urgent-guidance path.
- **Effort:** 3 h. **Owner:** CX.

### T-11 Restricted-access deployment artefacts
- **Problem:** F-08: "restricted release" has no mechanism.
- **Outcome:** `deploy/` with a reverse-proxy config (TLS, invite-only access via basic auth or SSO per D-03), a restricted compose file, `.env.example`, and a runbook. **Not deployed by this task.**
- **Status:** Not started; hosting undecided.
- **Files:** `deploy/**` (new), `docs/delivery/RUNBOOK.md` (new).
- **Depends:** D-03, T-09, T-12.
- **Acceptance:** `docker compose config` validates; frontend and API are unreachable without credentials in a local dry run.
- **Tests:** compose lint; curl matrix in the runbook.
- **Safety:** prevents public exposure of unreviewed content.
- **Effort:** 5 h. **Owner:** CC.

## P0: frontend

### T-12 Frontend hardening and configuration
- **Problem:** F-08: no security headers, `/dev/status` in production, API URL baked at build time.
- **Outcome:** Headers and a CSP in `next.config.ts`; `/dev/status` 404 in production; documented build-arg for the API URL; keep `output: "standalone"`.
- **Status:** Not started.
- **Files:** `frontend/next.config.ts`, `frontend/app/dev/status/page.tsx`, `frontend/Dockerfile`, tests.
- **Depends:** none.
- **Acceptance:** headers verified by an e2e test; status page absent in production build; existing 30 e2e tests still pass.
- **Tests:** Playwright response-header assertions; unit test for the gate.
- **Safety:** reduces data exposure surface.
- **Effort:** 3 h. **Owner:** CX (frontend lane F3).

### T-13 Ask UI: answered state with citations
- **Problem:** The UI can only show non-answers; it rejects citations by design (`lib/api.ts:245`).
- **Outcome:** `submitQuestion` validates the `answered` shape strictly (every citation maps to a key point, URL is http(s), counts match); a new `AnswerView` renders key points with numbered citations and the review badge; non-answer states unchanged; focus and `aria-live` handling preserved.
- **Status:** Not started.
- **Files:** `frontend/lib/api.ts`, `frontend/components/questions/question-experience.tsx`, `components/questions/answer-view.tsx` (new), `tests/questions*.test.ts(x)`.
- **Depends:** T-02 (contract).
- **Acceptance:** any malformed or mismatched answered payload shows the safe error and no content; with citations, each is a link to the source detail; torsion urgent flow unaffected.
- **Tests:** vitest contract and render tests; one Playwright test with a stubbed route.
- **Safety:** frontend is a second validator; unknown citation ID is dropped to an error state, not rendered.
- **Effort:** 6 h. **Owner:** CC (frontend lane F1).

### T-14 Single source of truth for sources and review state
- **Problem:** F-05, F-10, R-08: hardcoded sources and dates; static "review pending" text.
- **Outcome:** `/sources/[id]` reads the API catalogue; frontend `sources` array and dates removed; review badge derived from `clinical_review_status`; one shared urgent-guidance string module.
- **Status:** Not started.
- **Files:** `frontend/lib/content/conditions.ts`, `lib/sources.ts` (new; `lib/api.ts` is owned by T-13 and not edited here), `app/sources/**`, `components/education/*`, `components/ui/primitives.tsx`, tests.
- **Depends:** T-08, T-24.
- **Acceptance:** no hardcoded publication date remains; an `approved` badge is impossible without an API value of `approved`.
- **Tests:** unit and e2e; failing API shows an honest unavailable state.
- **Safety:** prevents over-claiming review status.
- **Effort:** 5 h. **Owner:** CX. **Conflict note:** `lib/api.ts` is shared with T-13; CX adds new exports only in `lib/sources.ts` (new) and avoids editing `api.ts`.

### T-15 Frontend lint and e2e reliability
- **Problem:** F-14: `npm run lint` exits 1 locally; 6/30 e2e fail in dev-server mode.
- **Outcome:** `.next-*/**` added to ESLint ignores; dev-mode e2e failures root-caused (likely hydration timing) and fixed or the config switched to the production build for e2e.
- **Status:** Not started.
- **Files:** `frontend/eslint.config.mjs`, `frontend/playwright.config.ts`, `frontend/e2e/*.spec.ts`.
- **Depends:** none.
- **Acceptance:** `npm run lint` exit 0 on a dirty tree; `npm run test:e2e` 30/30 locally, twice in a row.
- **Tests:** the suite itself.
- **Safety:** none direct; protects regression detection.
- **Effort:** 2 h. **Owner:** CX.

### T-16 Accessibility and performance baseline
- **Problem:** F-15: unmeasured.
- **Outcome:** Automated axe scan of every route at 320 and 390 px plus keyboard checks; Lighthouse mobile run with recorded scores; fixes for any serious or critical violations; budget proposal recorded in the checklist.
- **Status:** Not started. **Needs approval:** `@axe-core/playwright` and Lighthouse as dev dependencies.
- **Files:** `frontend/e2e/a11y.spec.ts` (new), `frontend/package.json`, CSS/components for fixes, `docs/quality/ACCESSIBILITY.md` (new, results).
- **Depends:** T-13, T-14, T-15 (avoid CSS churn); run late Saturday.
- **Acceptance:** 0 serious/critical axe violations on all routes; no horizontal scroll at 320 px; contrast failures fixed; results stored with command and date.
- **Tests:** the scan is the test.
- **Safety:** urgent guidance must remain perceivable by screen reader and at 200% zoom.
- **Effort:** 6 h. **Owner:** CX.

## P0: data (blocked on humans)

### T-24 Source registries for cysts and torsion (metadata only)
- **Problem:** F-01, F-10: no registry for two of three topics.
- **Outcome:** `backend/data/sources/ovarian-cysts.json`, `ovarian-torsion.json` with `not_reviewed`/`not_verified`, `metadata_only`, real URLs; no text ingested.
- **Status:** Not started.
- **Files:** those two JSON files, `tests/test_catalogue.py`.
- **Depends:** D-04 (which sources).
- **Acceptance:** registry validates; sources endpoint returns them; none eligible for retrieval.
- **Tests:** schema + eligibility tests.
- **Safety:** nothing approved by automation.
- **Effort:** 2 h. **Owner:** CC.

### T-10b Seed passages (HUMAN-gated)
Folded into T-25/T-26: a human creates or approves passages in `backend/data/approved/passages.json`; agents may draft `pending_review` entries only when permission is recorded. Run `scripts.index_approved_passages` afterwards. **Owner:** HUMAN + CC for tooling.

## P1

### T-17 Prepare: five questions per topic
- **Problem:** R-05 asks for five; three exist (F-12).
- **Outcome:** Five general prompts per topic, shared from one content module, still editable and in-memory.
- **Status:** 3/topic. **Files:** `frontend/lib/content/conditions.ts` (after T-14), `components/appointment/appointment-editor.tsx`, tests. **Depends:** T-14, T-25 (wording). **Acceptance:** five per topic; cap and copy unchanged; no personal-data field. **Tests:** existing appointment tests updated. **Safety:** prompts must not imply a diagnosis. **Effort:** 2 h. **Owner:** CX.

### T-18 Learning module schema and renderer
- **Problem:** Learn flow does not exist.
- **Outcome:** Typed module schema (steps: concept, check question, source ID, review status), validator, `/learn` and `/learn/[module]` routes rendering from JSON, progress in memory only.
- **Status:** Not started. **Files:** `frontend/app/learn/**`, `components/learn/**`, `lib/learn/**` (all new), tests. **Depends:** none for renderer (uses fixture module). **Acceptance:** invalid module JSON rejected at build/test time; a step with unknown source ID or `approved` without a review record is rejected; keyboard operable. **Tests:** vitest + one e2e. **Safety:** modules display review state from data. **Effort:** 8 h. **Owner:** CC.

### T-19 One reviewed learning journey
- **Outcome:** "What is PCOS?" 4-5 steps citing approved passages. **Status:** Not started. **Files:** `frontend/lib/content/modules/pcos-basics.json` (new). **Depends:** T-18, T-25, approved passages. **Acceptance:** each step cites an approved source; reviewer record present; otherwise the module is shipped as `draft` and hidden. **Tests:** schema test. **Safety:** hidden unless reviewed. **Effort:** 3 h. **Owner:** HUMAN content, CC assembly.

### T-20 Research feedback
- **Outcome:** Optional, anonymous, structured feedback (rating + fixed categories, no free text about health). **Status:** Not started. **Files:** `backend/app/api/v1/feedback.py` (new), `schemas/feedback.py` (new), `frontend/app/feedback/**`, `main.py` (one-line router include). **Depends:** D-05. **Acceptance:** stores nothing identifying; no question text; rate-limited. **Tests:** API + UI. **Safety:** free text disabled by default. **Effort:** 5 h. **Owner:** CX.

## Housekeeping

### T-21 Documentation sync
Update `README.md`, `docs/API_INTEGRATION.md`, `docs/ARCHITECTURE.md` and the OpenAPI description after each merged task; keep [PROGRESS.md](PROGRESS.md) current. Banner older docs as historical. **Files:** docs only. **Effort:** 1 h per wave. **Owner:** whichever agent merged the change (CC default).

### T-22 Secrets hygiene
Remove unused provider keys from `backend/.env`; pass only needed variables in `compose.yaml` instead of the whole `env_file`. **Files:** `compose.yaml`, `backend/.env.example`. **Depends:** none. **Acceptance:** container env lists only Typesense and CORS variables. **Safety:** F-09. **Effort:** 1 h. **Owner:** CX; the `.env` edit itself is HUMAN.

### T-23 Retrieval quality baseline
Only after approved passages exist: measure top-3 hit rate on the in-scope eval set; consider query normalisation and Typesense options. **Files:** `typesense_store.py`, `typesense_schema.py`, evals. **Depends:** T-07, passages. **Effort:** 4 h. **Owner:** CC. **Needs approval** for any schema/collection change.
**Update 16 Dec 2026 (M1):** on the synthetic set, production Typesense query settings scored recall@5 0.160 vs 0.800 for the in-process keyword retriever, because natural-language questions are matched with all-token semantics and right-to-left token dropping. Query-parameter tuning can now be measured on synthetic data before approved passages exist; changing production search behaviour still needs a measured before/after.
**Update 16 Dec 2026 (M3):** `/questions` now searches with the understood
content text; on the synthetic set Typesense recall@5 rose from 0.16 to 0.52 and
no-answer accuracy from 0.14 to 0.43 with default settings. Remaining: measure on a
development medical corpus; revisit `drop_tokens_mode` and stopword handling there.

## Not in v0.1 (P2, blocked until P0 gates pass)

Expo preview, offline learning, personalisation, 3D anatomy, local-language support.
