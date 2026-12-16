# Progress

Append newest first. Record only what was verified; include the command and result.

## 16 Dec 2026: Phase 0 repository readiness (branch `m1-retrieval-eval`)

- **Frontend submodule:** the root points at frontend `a685911`, on
  `sprint/product-readiness`, which is **2 commits ahead of its remote** (`60dc6e5`
  low-bandwidth e2e tests; `a685911` mobile header reflow, accessibility and
  answer-contract docs). Their working tree is clean. Until they are pushed, fresh clones and CI cannot
  check out the recorded revision. **Push needs owner authorisation** (not done).
- **T-02:** not present on any local or remote root branch (`git ls-remote`, all-ref
  log search) and still `max_length=0` in `schemas/questions.py`. The owner reports
  work on another device. **Phase 2 is blocked until it is pushed or confirmed absent.**
  The frontend has only a mirror validator (`lib/answer/contract.ts`).
- **T-01:** `t-01-evidence-contract` is 6 commits ahead of `main`, 0 behind;
  `git merge-tree` reports a clean merge (fast-forward). Not merged (owner action).
- Docs: added the [index](../README.md) of canonical vs historical documents,
  superseded banners on the four 4 Nov 2026 audit documents, ADR-01…ADR-10 in the
  decision log (ADR-09 accepted for M1 by owner instruction; others proposed), and
  the proposed v2 section in ARCHITECTURE.md.

## 3 Dec 2026: T-01 canonical evidence/citation contract

- Implemented on branch `t-01-evidence-contract`, preserving the user's existing
  audit/documentation changes. Unrelated concurrent frontend changes were not
  edited or included in this backend task.
- **F-03 resolved:** frozen `EvidencePassage` and nested approval provenance;
  explicit manifest/index/legacy adapters; production hash-ID citation resolver;
  whole-batch provenance gate called by the actual search path before API
  projection. Current registry and approval-record fingerprints invalidate stale
  internal snapshots. Typesense v2 fields and ID algorithm are unchanged.
- Kept legacy positional fixture tooling under explicit `legacy_*` helpers.
  Legacy tests changed imports only; all existing assertions remain. Production
  paths cannot treat those records as approved canonical evidence implicitly.
- Added 70 regression/integration cases, including an actual
  `TypesenseKnowledgeStore` -> canonical adapter -> provenance/citation boundary
  and an in-process API test. SDK transport is mocked, with fictional metadata
  and non-medical text; no live search engine or clinical content was validated.
- Actual commands from `backend/`:

  | Command | Result |
  | --- | --- |
  | `uv run --frozen pytest tests/test_evidence_contract.py -q` | Initial focused run: 70 passed. Defensive-serialization warnings found here were eliminated before final verification. |
  | `uv run --frozen pytest -q` | Final: **488 passed, 3 xfailed, 1 warning in 5.46s**. The 3 strict expected failures document existing safety gaps; the warning is the existing FastAPI/Starlette httpx deprecation. |
  | `uv run --frozen ruff check .` | All checks passed. |
  | `uv run --frozen ruff format --check .` | 55 files already formatted. |

  `git diff --check` from the repository root also passed. Checks ran outside the
  filesystem sandbox where needed for uv/cache and FastAPI test facilities.
- Intermediate full-suite run: 486 passed, 3 xfailed, **2 failed** because adding
  a public DTO docstring changed generated OpenAPI descriptions. Converted it to
  a code comment; both schema/reproducibility tests pass in the final run.
  The checked-in OpenAPI file and public contracts were not changed.
- No source/passage approval, registry data, manifest content, dependency, LLM,
  streaming, database migration or deployment change. `/questions` still cannot
  emit `answered`, key points or citations. Valid provenance still requires
  independent support assessment. Source version is a local registry fingerprint,
  not a publisher revision or full-source content snapshot.
- Updated architecture/system design, AI pipeline/safety, API contract notes,
  clinical hazard control H-5, decision A-08, T-01 backlog status and the release
  audit's remediation note. Lifecycle and tradeoffs:
  [EVIDENCE_CONTRACT.md](../engineering/EVIDENCE_CONTRACT.md).
- Outstanding: F-01/F-02/F-04/F-05/F-16 and the other release gates remain open.
  Next engineering task is T-02 (answered response invariants), with generation
  disabled; the human permission/review/access decisions remain critical.

## 2 Dec 2026: release audit

- Audited the repository at root `33c5f84` / frontend `959bada` (both clean).
- Verified: backend 418 passed + 3 strict xfail, ruff clean, `uv audit` clean; frontend 91 unit tests, typecheck, prettier, build, `npm audit --omit=dev` clean; Playwright 30/30 on a production build (6/30 failed on the dev server, not root-caused); `npm run lint` exits 1 only because of a stale generated directory.
- Key finding: **no approved evidence and no answer path**; passage/citation contract not unified; known urgent-screen false negatives; no reviewer.
- Added: `docs/PRD.md`, `docs/product/USER_FLOWS.md`, `docs/engineering/{API_CONTRACTS,AI_PIPELINE}.md`, `docs/clinical/{CLINICAL_SAFETY,SOURCE_APPROVAL}.md`, `docs/quality/{AI_EVALUATIONS,RELEASE_CHECKLIST}.md`, `docs/delivery/{SPRINT_BACKLOG,AGENT_OWNERSHIP,DECISION_LOG,PROGRESS}.md`, `docs/audits/RELEASE_AUDIT_V0_1.md`; updated `docs/ARCHITECTURE.md`; bannered two outdated docs.
- No application code, dependency, schema or deployment changed. Nothing deployed.

## Earlier milestones (from git history; see their verification docs)

| Commit | Milestone |
| --- | --- |
| `33c5f84` | Question catalogue validation + frontend revision |
| `e8959c1` | Educational question API with safety screening |
| `1f9fa67` | Provenance-checked Typesense retrieval + source catalogue API |
| `93f9446` | PCOS source research + synthetic retrieval experiment |
| `152073a` | CI for backend/frontend |
| `a6522bb` | Evidence safeguards, audits, Swagger docs |
| `8cf9762` | Initial MVP setup |

## Next

T-02 (answered response invariants), T-04 (claim-support validation), and the
human critical path T-25/T-26/T-27. T-01 alone enables no medical answers.
