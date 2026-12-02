# Question discovery implementation plan

Status: **Phases 0, 1, 2 and 9 implemented (28 Nov 2026). Phase 3 (`/discover` UI) is blocked on the design reference. Phases 4-8 and 10-14 not started.**
Date: 28 November 2026. Baseline commits: main repo `e8959c1`, frontend submodule
`1753996`. Inputs: [readiness audit](../audits/QUESTION_DISCOVERY_READINESS_AUDIT.md),
`AGENTS.md`, `CLAUDE.md`, `PRODUCT.md`, `DESIGN.md`.

This plan describes intended work. Nothing below is implemented yet. Engineering
completion is not clinical, security, accessibility or regulatory approval.

## 1. Verified baseline (28 Nov 2026)

| Check | Result |
| --- | --- |
| Changes since audited commits | None. Working tree was clean at both commits; the audit remains accurate |
| Backend `ruff check`, `ruff format --check` | Pass |
| Backend `pytest -q` | 411 passed |
| Backend `uv audit --locked` | **Before:** 1 advisory (`opentelemetry-api` 1.45.1). **After lock bump to 1.45.2:** no known vulnerabilities |
| Frontend `typecheck`, `lint`, `format:check` | Pass |
| Frontend `npm test` | 133 passed (11 files) |
| Frontend `npm audit --omit=dev` | **Before:** 7 moderate `next` advisories on 16.4.2. **After `next` and `eslint-config-next` 16.4.6:** 0 vulnerabilities |
| Frontend `next build` | Pass (first run once halted on a Next.js security advisory notice; passes on 16.4.6) |
| Playwright, isolated (ports 8765/3765, `.next-e2e`) | 27 of 28 passed in the full run; the one failure (`learning.spec.ts:19`, mobile) **passed when re-run alone**. Treated as **intermittent, cause not established** |
| Client JS baseline (gzip, all chunks) | ~321 KB across 28 files; shared root main files ~130 KB. Per-route and mobile render timings **not yet measured** |

Security patches were applied as patch-level bumps and re-verified with the full
suites above. They are intentionally separate from feature work: `package.json`,
`package-lock.json` (frontend) and `backend/uv.lock`.

Playwright port conflict: `playwright.config.ts` now reads `E2E_API_PORT`,
`E2E_WEB_PORT` (defaults 8000/3000) and `next.config.ts` reads `NEXT_DIST_DIR`
(default `.next`), so tests can run beside your servers. No existing process was
stopped. The e2e backend gets a matching `CORS_ORIGINS`. Installed the matching
Playwright Chromium build (1248) because the cached build did not match 1.64.1.

Command:

    E2E_API_PORT=8765 E2E_WEB_PORT=3765 NEXT_DIST_DIR=.next-e2e npx playwright test

Side effect to note: Next rewrites `tsconfig.json` when `NEXT_DIST_DIR` differs.
Revert it after an isolated run (`git checkout tsconfig.json`), or fix permanently
in a later task.

## 2. Blockers

1. **Design reference not accessible.** The Claude artifact requires sign-in (private).
   The brief says not to invent the design. **Phase 3 (the `/discover` UI) cannot
   start** until an export, screenshots or source is provided. Phases 1, 2, 4
   (logic only), 9 and 11 do not depend on it.
2. **Clinical decisions needed** before any catalogue can be `published`:
   no qualified reviewer is identified; no review has occurred.
3. **Pending product decisions** (section 4).

## 3. Phases, dependencies and acceptance criteria

| Phase | Scope | Depends on | Acceptance criteria |
| --- | --- | --- | --- |
| 0 | Baseline, patches, isolated e2e, this plan | none | Section 1 recorded; suites green |
| 1 | `/questions` canonical; retire or redirect `/ask`; keep deep links | Decision D3 | Every `/ask?topic=` link redirects with topic kept; no second submit implementation; backend contract unchanged; tests updated |
| 2 | Shared question catalogue (single JSON source) + validators in TS and Python | D1, D2 | Both test suites validate the same file; unique IDs, valid topics/categories/locales, no dangling refs, no duplicate normalised text, valid status transitions; default `draft` + `not_clinically_reviewed`; no invented approval metadata |
| 3 | `/discover` UI | **Design access**, 1, 2 | Matches inspected design; server-rendered shell; small client islands; reuses `TopicPicker`, `Notice`, `PrivacyNote`, `PageHeading`, `ConditionCard` |
| 4 | Local deterministic search (pure functions) | 2 | Normalisation + ranking order per brief; stable tiebreak; no network call on keystroke; no result is a safety signal; no-results state offers clear/browse/formulate/appointment |
| 5 | Guided formulation (local state/reducer) | 2, 3 | Template picker only; no inference, risk, or advice; hand-off into canonical editor |
| 6 | Hand-off to canonical editor | 1, 2 | Only curated IDs in URL; custom text via in-memory state; defined refresh/back behaviour; no storage/cookies; existing outcomes rendered honestly |
| 7 | Related questions | 2 | Curated relations only; deduplicated; published/approved only; no diagnostic implication |
| 8 | Appointment preparation integration | 2, existing editor | Add/remove/edit/dedupe/copy; independent of answer API; memory only |
| 9 | Safety contract tests and regression tests | 2 | Every published starter has ID, review status, topic, educational intent; passes screen or is a marked urgent-by-design path; known gaps recorded as tests; **no screening rules changed without clinician-reviewed requirements** |
| 10 | Frontend standards, performance, accessibility | 3-8 | Bundle and mobile render measured before/after; WCAG 2.2 AA target checks documented; low-bandwidth and constrained viewport tested |
| 11 | Backend, in scope only | 2, 9 | Parity tests only; tech debt documented, not refactored |
| 12 | Tests (unit/integration/e2e) | all | Per brief; includes proof that discovery typing sends no request and URLs/storage hold no user text |
| 13 | Definition of done | all | Per brief; engineering done is separated from clinical/public readiness |
| 14 | Docs and report | all | Files listed in the brief created/updated, including before/after screenshots |

Work proceeds in vertical slices, each with tests. Suggested order:
**1, then 2 and 9 together, then 4, then 8, then (after design access) 3, 5, 6, 7, then 10-14.**

## 4. Decisions required

| ID | Decision | Recommendation |
| --- | --- | --- |
| D1 | Where does the catalogue live | One JSON file in the repo root `data/` (or `docs`-adjacent), read by frontend build and backend tests; not duplicated |
| D2 | Torsion starter "Who should assess suspected torsion?" | Treat as clinician decision. Until then keep it out of the *published* set; the screen routes it to urgent guidance |
| D3 | `/ask` fate | Redirect to `/questions?topic=` and retire the demo chat; confirm the fixed-example demo is not wanted elsewhere |
| D4 | Palette scope for `/discover` | Needs the design; `DESIGN.md` scopes clarity tokens to the homepage only |
| D5 | Guided-formulation templates | Authored by the team as `draft`; wording needs clinical review before publication |
| D6 | Catalogue seeding | Migrate the 9 existing starters as `draft`/`not_clinically_reviewed`; none published publicly |

## 5. Constraints carried from the brief

No LLM, no Typesense for discovery, no partial-search transmission, no persistence of
questions, no fake answers/citations/streaming, no new dependencies without need, no
loosening of the response schema or the safety screen.

## 6. Technical debt to document, not fix here

Unified passage/citation contracts; hash-based citation IDs; manifest caching; shared
Typesense client lifecycle; proxy-aware rate limiting; knowledge endpoint timeouts;
source registry consolidation; content-free observability; Typesense readiness checks.

## 7. Clinical and release blockers (unchanged)

No qualified reviewer, no approved passages, no reviewed urgent-care wording, and no
privacy/security/regulatory gates passed. Public launch is not authorised.

## 8. Progress log

### Phase 1: canonical `/questions` (done)

- `/ask` now redirects to `/questions`, forwarding only a recognised topic slug;
  unknown, repeated or script-like values fall back to `/questions` and are never echoed.
- Removed the fixed-example demo (`assistant-panel`, `lib/services/assistant.ts`),
  the unused `/education/ask` frontend client and the demo chat state in
  `PrototypeProvider`. Appointment drafts are unchanged.
- Repointed links in the source page, condition article, home page and topic picker.
- Backend `/api/v1/questions` and `/api/v1/education/ask` contracts are unchanged
  (the stub stays documented in OpenAPI; the frontend no longer calls it).
- Deep links: `/ask?topic=<slug>` redirect verified by unit and e2e tests.
- Docs updated: `README.md`, `docs/FRONTEND_UX.md`, `docs/API_INTEGRATION.md`.
  Older verification and status documents were left as historical records.
- Behaviour change to note: question text is no longer kept across navigation
  (the old demo kept it in memory per topic). The brief requires no persistence.

### Phase 2: catalogue (done)

- Single source: `frontend/lib/content/question-catalogue.json` (it lives in the
  frontend submodule because the frontend Docker build cannot read files outside it).
- TypeScript loader/validator: `frontend/lib/content/question-catalogue.ts`.
- Backend validator: `backend/tests/test_question_catalogue.py`.
- 10 records migrated: the 9 existing starters plus the torsion "why surgery" prompt
  already used on `/questions`. **All are `draft` and `not_clinically_reviewed`;
  none is published.** No approval metadata was invented.
- Validated: unique IDs, topics, categories, intents, locale, related IDs, resource
  references, duplicate normalised text, personal framing, review/publication rules.
- Status rules: `approved` requires a review record; `published` requires `approved`
  and no safety-screen trigger.
- Backend CI now checks out submodules so the shared file is always validated.
  **This needs the frontend commit to be pushed first** or CI will fail.

### Phase 9: safety contract (done for tests; no rule changes)

- Every record's recorded `expected_screen_reason` must equal the backend screen's
  actual result. `torsion-who-assesses` is flagged `urgent_notice` and cannot be published.
- A release gate asserts no question is approved or published until real review evidence exists.
- Three audit gaps are strict `xfail` tests documenting the safe behaviour we want
  (heavy bleeding with fainting, "how do I know if I have pcos", Swahili urgent wording).
  They run without changing any screening rule. If one starts passing, the run fails
  so the change is reviewed.
- Gap not covered by a test: arbitrary other languages beyond the one Swahili sample.

### Verification after these phases

| Check | Result |
| --- | --- |
| Backend `ruff check` / `ruff format --check` | Pass |
| Backend `pytest` | 418 passed, 3 xfailed (expected) |
| Frontend typecheck, lint, format | Pass |
| Frontend `npm test` | 91 passed (11 files). Count is lower than the 133 baseline because 67 demo/education-client tests were removed with the code they covered, and 25 new tests were added |
| Frontend `next build` | Pass |
| Playwright isolated, full run | 28 passed, 2 failed: `health.spec.ts:47` (stalled request) on both projects. It **passes when run alone** (two runs). Earlier full runs showed different failures that also passed alone. Treated as **flaky, cause not established**; likely dev-server timing |

### Open items

- Phase 3 needs the design export. The Claude artboard is private.
- Decision D2 (torsion starter) needs a clinician.
- The flaky health e2e test should be investigated separately.
- Nothing has been committed or pushed.
