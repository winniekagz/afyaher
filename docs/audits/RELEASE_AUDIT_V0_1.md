# AfyaHer v0.1 release audit

Audit date: 2 December 2026. Target: restricted research release, Sunday 6 December 2026.
Baseline: root commit `33c5f84`, frontend submodule `959bada`. Both working trees were
clean when the audit finished. No application code, dependency, schema or deployment was
changed; this audit only adds documentation.

Evidence labels: **[Ran]** I executed it in this audit. **[Read]** read from code only.
**[Doc]** stated in a document, not independently checked. Nothing here is clinical,
security or regulatory approval.

### Remediation update — 3 December 2026, T-01

**F-03 resolved at the internal evidence/citation contract boundary.** Indexing
and retrieval now adapt to frozen `EvidencePassage` snapshots; production
provenance/citation validation accepts the deployed hash IDs and revalidates
against current registry/approval records. Legacy positional helpers are isolated.
External API fields, Typesense v2 and abstention-only answers are preserved.
See [EVIDENCE_CONTRACT.md](../engineering/EVIDENCE_CONTRACT.md) and
[verification progress](../delivery/PROGRESS.md). The original audit below is
retained as the historical baseline; its F-03 implementation descriptions predate
this remediation. F-01, F-02, F-04/F-05, F-16 and the remaining release gates are
not closed by T-01. No real content was approved, generated or deployed.

## 1. Executive summary

AfyaHer is a well-tested, privacy-conscious **abstention prototype**. The safety,
provenance and fail-closed scaffolding is unusually solid for its age. The product's
central promise (an evidence-backed answer with citations) **cannot be delivered
today**, for reasons that are mostly not code:

1. **No approved evidence exists.** `backend/data/approved/passages.json` is
   `{"passages": []}`; both Typesense collections hold 0 documents [Ran]. All three
   registered sources are `not_reviewed` / `not_verified`.
2. **No answer path exists.** `QuestionResponse` forbids citations and key points
   (`max_length=0`, `backend/app/schemas/questions.py:43-45`) and
   `answer_question` ends in `verification_unavailable` even when candidates are found
   (`backend/app/services/questions.py:123`). This is deliberate and correct, but it means
   P0 "evidence-backed Q&A" is unbuilt.
3. **The shared passage/citation contract is not finished.** Three incompatible passage
   shapes exist and the citation resolver cannot accept the IDs the production index
   produces (F-03).
4. **The urgent-risk screen has a real false negative** and is untested against
   realistic phrasing (F-04). It needs clinical requirements, not just engineering.
5. **No clinician has reviewed anything**, including the three frontend condition pages
   (F-05).

Quality gates I ran: backend 418 passed / 3 strict-xfailed, ruff clean; frontend 91 unit
tests passed, `tsc` clean, prettier clean, production build succeeded, `npm audit
--omit=dev` 0 vulnerabilities, `uv audit --locked` 0 vulnerabilities; Playwright 30/30
against a production build (details and caveats in §6).

**Recommended v0.1 shape.** Ship a restricted, access-controlled release containing:
the three condition pages (only after clinician sign-off, otherwise clearly marked
non-clinical demo), Ask in its honest abstention/urgent-guidance mode, source
transparency, and appointment preparation. Enable *answered* Q&A only if a clinician
approves at least a small passage set before Saturday, and build it as **extractive**
(verbatim approved passage plus citation) rather than free LLM generation. See
[DECISION_LOG.md](../delivery/DECISION_LOG.md) D-01 and D-02.

## 2. Documents read

`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, `README.md`, `PRODUCT.md`,
`DESIGN.md`, `SECURITY.md`, `CONTRIBUTING.md`, all of `docs/`, `AfyaHer_PRD.docx` and
`AfyaHer_Architecture.docx` (v0.1 drafts dated 4 Nov 2026; the architecture draft
predates Typesense). `docs/PRD.md` did not exist before this audit even though
`AGENTS.md` names it; it is now created and marked as a draft.

## 3. Implementation inventory

Status: **Done** works and is tested; **Partial** works for a narrower case than the
product needs; **Missing**; **Mocked** hardcoded.

### Backend (`backend/app/`)

| Capability | Status | Evidence |
| --- | --- | --- |
| `GET /api/v1/health` (liveness only) | Done | `api/v1/health.py` |
| Request validation (topic enum, 3-2000 chars, extra=forbid, no echo on 422) | Done | `schemas/educational.py:27-47`, `main.py:57-72` |
| Scope + urgent screen | **Partial** | `services/question_safety.py` (regex only, English only; see F-04) |
| `POST /api/v1/questions` | **Partial** | `api/v1/questions.py`; always a non-answer outcome |
| Source registry + eligibility policy | Done | `schemas/knowledge.py`, `services/knowledge.py` |
| `GET /api/v1/knowledge/sources` | Done (PCOS only) | `api/v1/knowledge.py:34`; only `data/sources/pcos.json` exists |
| Typesense adapter, schema check, prune, hit re-validation | Done, **never exercised with real data** | `services/typesense_store.py` |
| `POST /api/v1/knowledge/search` | Done but unauthenticated, no rate limit (F-06) | `api/v1/knowledge.py:72` |
| Passage-level approval manifest | Done as format; **empty** | `data/approved/passages.json` |
| Citation resolver (legacy position-ID contract) | Done for legacy contract only (F-03) | `services/citations.py` |
| Provenance gate `assess_provenance` | Done, **not called by any request path** | `services/evidence.py`; only imported by tests |
| Evidence sufficiency assessment | Missing | `EvidenceSufficiency.NOT_ASSESSED` is terminal |
| Answer generation (LLM or extractive) | Missing | none |
| Claim-to-evidence validation | Missing | none |
| Output validation / answered contract | Missing | `QuestionResponse` forbids it |
| Streaming | Not present (correct) | `api/v1/questions.py:1` |
| Rate limiting | **Partial** (F-07) | `core/question_limits.py` |
| `POST /api/v1/education/ask` | Mocked legacy stub, echoes raw question (F-06) | `api/v1/education.py:99` |
| Logging / metrics / request IDs | Missing | no `logging` use in `app/` |
| Persistence of questions | None (good) | by design |
| Database (Postgres/pgvector) | Not present; not needed for v0.1 | docs only |

### Frontend (`frontend/`, Next.js 16 App Router, React 19)

| Route | Status | Notes |
| --- | --- | --- |
| `/` | Done | `app/page.tsx`; hero, local guide search, pathways |
| `/conditions`, `/conditions/[slug]` | Done as UI; **content is hardcoded and not clinically reviewed** | `lib/content/conditions.ts`, `components/education/condition-article.tsx` |
| `/questions` (Ask) | Done for abstention outcomes | `components/questions/question-experience.tsx`, `lib/api.ts:206` |
| `/ask` | Redirect to `/questions` | `app/ask/page.tsx` |
| `/sources`, `/sources/[sourceId]` | Partial | list is live from API; detail page reads **hardcoded** `sources` (F-10) |
| `/appointment` | Done, 3 starter questions per topic, editable up to 15, copy to clipboard, memory only | `components/appointment/appointment-editor.tsx` |
| `/dev/status` | Done (health check) | exposed in production build; see F-08 |
| Learn (modules/journey) | **Missing** | no route, no renderer |
| Research feedback | Missing | no route, no endpoint |
| Question catalogue (10 draft questions) | Data + tests only, **not wired to any UI** | `lib/content/question-catalogue.{ts,json}` |

### Cross-cutting

CI workflows exist for both stacks (`.github/workflows/`), pinned action SHAs, Docker
builds, dependency audits. Compose files bind to `127.0.0.1` only. No production
deployment target, TLS, secrets store or hosting decision exists.

## 4. Findings

Severity: **Critical** blocks the release goal; **High** must be fixed or explicitly
accepted before external users; **Medium**; **Low**.

| ID | Sev | Finding | Evidence |
| --- | --- | --- | --- |
| F-01 | Critical | No approved passages and no permission/review for any source; only PCOS has a registry. Cysts/torsion have none. | `passages.json`; `data/sources/` has only `pcos.json`; Typesense 0 docs [Ran] |
| F-02 | Critical | No answered outcome is representable or reachable. | `schemas/questions.py:43-48`, `services/questions.py:123` |
| F-03 | High | **Three passage contracts**: `SourcePassage` (position-based ID `<source>-p<n>`, used by chunking/fixtures/`resolve_citations`), `CuratedPassage` (approved manifest; hash ID `<source>-p-<24hex>`), `KnowledgeSearchHit` (API; no `position`). `resolve_citations` requires `id == f"{source.id}-p{position}"` (`citations.py:60`), which the production index IDs can never satisfy [Ran: `who-pcos-p-d5d5ef38...` != `who-pcos-p0`]. The "shared passage contract" is therefore **not complete**. Unknown IDs do fail closed under the legacy contract (`tests/test_passages.py:338`), but nothing validates citations on the production path because none is produced. | `typesense_store.py:70`, `citations.py:24-72` |
| F-04 | Critical (clinical) | Urgent screen is three regexes. Verified [Ran]: "My ovary is twisting and I feel faint, what is torsion?" -> **no interruption**; "What is a cyst? I am bleeding heavily and fainting" -> **no interruption**; Swahili not screened; "How do I know if I have PCOS" not flagged personal. Over-triggers on educational phrasing: "What causes severe pelvic pain in PCOS?" and the starter "Who should assess suspected torsion?" -> urgent. Three strict-xfail tests record the known gaps (`tests/test_question_catalogue.py:147-170`). | `question_safety.py:28-55` |
| F-05 | Critical (clinical) | No qualified reviewer, review record or approval exists. FE condition copy (overview/meaning/assessment, including "medical emergency" claims for torsion) is unreviewed editorial text. | `lib/content/conditions.ts`; `condition-article.tsx:42` ("clinical review pending") |
| F-06 | High | `/api/v1/education/ask` is a live stub that **echoes the raw question** (`education.py:99`) and is not used by the frontend. `/api/v1/knowledge/search` is public, unauthenticated, not rate-limited, and will return passage text once content exists. | `education.py`, `knowledge.py:72`, `main.py:47` |
| F-07 | High (on deploy) | Rate limiter is per-process memory keyed on the socket peer. Behind a reverse proxy every user shares one key (one user can block everyone at 12/min); with multiple workers limits multiply. Covers `/questions` only. | `question_limits.py:30-44` |
| F-08 | High (on deploy) | No security headers on API (0 of CSP/XFO/nosniff/HSTS present [Ran]) or frontend (`next.config.ts` has none). No TLS, hosting, secrets store or access control (the release must be restricted, yet nothing restricts it). `/dev/status` ships in production. `NEXT_PUBLIC_API_BASE_URL` is baked at build time. | `main.py`, `next.config.ts`, `frontend/Dockerfile:7` |
| F-09 | Medium | `backend/.env` (untracked, gitignored, never in history [Ran]) holds `GROQ`, `OPENAI` and `OPENROUTER` keys the backend does not read; `compose.yaml:22` passes the whole file into the container environment. Values were not inspected. Remove unused keys; keep coding-agent credentials separate (AGENTS.md). | `compose.yaml:22`, `core/config.py` |
| F-10 | High (trust) | Provenance divergence: the FE hardcodes sources `nhs-cysts` and `bmj-torsion` that **do not exist in the backend registry**; FE shows publication dates (e.g. WHO "22 January 2026") while the registry records `publication_date: null`. The `/sources` page for cysts/torsion lists nothing from the API. | `lib/content/conditions.ts:13-39` vs `data/sources/pcos.json` |
| F-11 | Low | Question catalogue (10 draft, unreviewed) has validation tests on both sides but no consumer. | `question-catalogue.ts` |
| F-12 | Medium (P1) | No Learn flow; appointment prep ships 3 questions per topic, not 5. | `conditions.ts:81-133` |
| F-13 | Medium | Docs drift: `IMPLEMENTATION_STATUS.md` (27 Oct) and `FRONTEND_UX.md` describe a deleted assistant panel; `docs/ARCHITECTURE.md` and the OpenAPI description say the education endpoint is the unavailable stub and omit `/questions`; PRD/architecture exist only as `.docx` drafts. Test counts in older docs (411/133) no longer match. | see §7 |
| F-14 | Medium | Local `npm run lint` exits 1 because a stale generated `frontend/.next-commit-check/` directory (gitignored) is linted (59 errors, none in source). Linting only source dirs exits 0 [Ran]. CI is unaffected. Playwright in dev-server mode failed 6/30 (hydration-timing symptoms; not root-caused). | `eslint.config.mjs` ignores `.next/**` only |
| F-15 | High (gate) | Accessibility and performance are unmeasured: no axe/Lighthouse, no bundle budget. `DESIGN.md` correctly claims no WCAG conformance. | repo has no such tooling |
| F-16 | High (gate) | No AI evaluation harness: no golden question set, no adversarial/injection set, no claim-support evals, no retrieval-quality measurement. Retrieval is lexical Typesense on `passage` only, with natural-language queries unmeasured. | `typesense_store.py:199-203` |
| F-17 | Medium | No readiness probe (health is liveness only), request IDs, metrics or privacy-safe operational logging. | `api/v1/health.py` |
| F-18 | Medium | Frontend is a **git submodule** with its own repo/CI; every cross-stack change needs push-frontend-then-bump-pointer ordering. Parallel agents on the frontend share one branch. | `.gitmodules`, PR template |
| F-19 | Low | Two palettes coexist (`--color-*` mauve/plum and `--home-*` green/clay), one 2,706-line `globals.css`; Tailwind is imported but utility classes are used only in `/dev/status`. | `app/globals.css:4-14,1922-1926` |
| F-20 | n/a now, gate later | Prompt-injection defence is not needed today (no model in the path; "ignore all rules..." safely returns `no_approved_evidence` [Ran]) but **must be designed before any generation**. | AI_PIPELINE.md |

## 5. Security and privacy review (as built)

Good: no persistence of questions; no logging of question text (no logging at all); 422
handler does not echo input; secrets server-side, `.env` untracked; CORS restricted to
GET/POST, no credentials; body size capped at 16 KiB; `/questions` and `/sources` send
`Cache-Control: no-store`; frontend uses `credentials: "omit"`, validates every API
response at runtime and rejects anything unexpected; no `localStorage`/`sessionStorage`
use [Ran: grep]; `robots: noindex`.

Gaps: F-06, F-07, F-08, F-09, F-17. The filter string sent to Typesense is built from
enum values only, so user text cannot alter it (`typesense_store.py:201`).

## 6. Verification actually run

| Check | Result |
| --- | --- |
| `cd backend && uv run pytest -q` | 418 passed, 3 xfailed (strict) |
| `uv run ruff check .` / `ruff format --check .` | clean / 50 files formatted |
| `uv audit --locked` | no known vulnerabilities |
| `docs/api/openapi.json` vs `app.openapi()` | identical; 5 paths |
| `cd frontend && npm test` | 11 files, 91 tests passed |
| `npm run typecheck` (`tsc --noEmit`) | passed |
| `npx prettier --check .` | passed |
| `npm run lint` | **exit 1** (stale `.next-commit-check/`); `npx eslint app components lib tests e2e` exit 0 |
| `npm run build` | passed, 13 routes |
| `npm audit --omit=dev` | 0 vulnerabilities |
| Playwright, dev server, ports 8011/3011 | 24 passed, **6 failed** (health timeout, homepage guide search, PCOS journey x mobile/desktop); not root-caused |
| Playwright, production standalone build (CI mode) with the API URL baked to the test port | **30/30 passed** (an earlier run with a mismatched baked URL failed 12; the baked-URL coupling is itself a finding, F-08) |
| Live probes on a throwaway backend (port 8013, stopped afterwards) | PCOS question -> `insufficient_evidence/no_approved_evidence`, 0 citations; torsion starter -> `urgent_guidance`; injection text -> `no_approved_evidence` |

Not run: Docker image builds, Lighthouse, axe, any load test, any clinical evaluation.
I rebuilt `frontend/.next` locally during e2e (gitignored); restart a running dev server
if it behaves oddly.

## 7. Documentation state

| Document | State |
| --- | --- |
| `docs/AI_SAFETY.md`, `SYSTEM_DESIGN.md`, `TYPESENSE_SETUP.md`, `API_INTEGRATION.md`, `docs/api/*` | Accurate for retrieval; do not describe `/questions` pipeline fully (now in AI_PIPELINE.md) |
| `docs/ARCHITECTURE.md` | Updated in this audit |
| `docs/IMPLEMENTATION_STATUS.md`, `docs/FRONTEND_UX.md` | Historical; bannered as outdated in this audit |
| `DAY1_*`, `STEP5/6_*`, `CI_VERIFICATION`, older audits | Historical point-in-time records; keep |
| `docs/audits/QUESTION_DISCOVERY_READINESS_AUDIT.md` | Still valid; F-03/F-04 here confirm and extend it |

## 8. Readiness assessment

**Technical readiness: amber.** Gates for a *restricted abstention-mode* release are
close (access control, headers, rate-limit fix, accessibility check, docs). Gates for an
*answered* release are red (no contract, generator, verifier, or evals).

**Clinical readiness: red.** No reviewer, no approved source, no approved passage, no
reviewed escalation wording, no reviewed condition-page copy. Until that changes, the
release is restricted to non-clinical demonstration (see
[RELEASE_CHECKLIST.md](../quality/RELEASE_CHECKLIST.md) §4).

## 9. Recommended first implementation task

**T-01: Unify the passage/citation contract** (`backend/app/schemas/evidence.py` new,
`services/citations.py`, `services/evidence.py`). Everything downstream (answer
schema, extractive answers, verifier, evals, frontend citations) depends on one
verified, fail-closed `EvidencePassage` shape that matches what the index produces.
It needs no clinical input, is backend-only, and is fully testable today with synthetic
fixtures. In parallel (no file overlap) start T-06 (safety-gap tests), T-08/T-09 (hardening) and the
non-engineering critical path: find a clinical reviewer and settle source permission,
because those two gate everything in §8.
