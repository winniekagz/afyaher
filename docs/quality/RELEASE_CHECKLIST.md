# Release checklist: v0.1 restricted research release

Date target: Sunday 6 Dec 2026. Status column is **as of 2 Dec 2026** and is only
**Pass** where I ran the check; otherwise **Not run**, **Fail** or **Blocked**.
Technical and clinical readiness are separate: passing every technical gate does **not**
make the product clinically ready.

## 1. Release rule

No unreviewed clinical guidance may be exposed to the public. Releases are restricted
to invited testers behind authentication. Release mode is chosen in §4.

## 2. Technical gates

| ID | Gate | Measure (pass criterion) | Status |
| --- | --- | --- | --- |
| G-T1 | Backend tests | `cd backend && uv run pytest -q` all pass; no new xfail | Pass (418 + 3 xfail) |
| G-T2 | Backend lint/format | `uv run ruff check . && uv run ruff format --check .` clean | Pass |
| G-T3 | Frontend checks | `npm run lint`, `format:check`, `typecheck`, `test` all exit 0 | **Fail**: `npm run lint` exits 1 locally (stale `.next-commit-check`); others pass (T-15) |
| G-T4 | Browser tests | `npm run test:e2e` 30/30 mobile + desktop, twice | Partial: 30/30 on prod build; 24/30 on dev server |
| G-T5 | Dependency audit | `uv audit --locked`, `npm audit --audit-level=high` clean | Pass |
| G-T6 | OpenAPI in sync | `docs/api/openapi.json` equals `app.openapi()` | Pass |
| G-T7 | Images build | `docker build` for backend and frontend | Not run |
| G-T8 | API reliability | Typesense down -> 503 safe body; p95 latency of `/questions` < 1 s over 200 local requests; readiness endpoint exists | Partial (safe 503 tested); latency and `/ready` Not run (T-09) |
| G-T9 | Security headers | CSP, nosniff, frame-deny, referrer-policy on API and web | **Fail** (none present) |
| G-T10 | Privacy | no log line contains question text (automated test); no browser storage use; no analytics; `.env` untracked | Partial: no logging at all, no storage use [Ran grep], `.env` untracked [Ran]; automated log test Not built |
| G-T11 | Secrets | unused provider keys removed from `backend/.env`; compose passes only needed vars | **Fail** (F-09) |
| G-T12 | Rate limiting | behind the chosen proxy, one client cannot throttle others; 429 + Retry-After | **Fail** (F-07) |
| G-T13 | Access restriction | unauthenticated request to web and API denied in the deployed config | Blocked (D-03) |
| G-T14 | Legacy endpoints | `/education/ask` does not echo input; `/knowledge/search` off by default | **Fail** (F-06) |
| G-T15 | Deployment readiness | runbook, TLS, restore/rollback steps, one dry run | Not started |

## 3. Quality gates (AI behaviour)

| ID | Gate | Measure | Status |
| --- | --- | --- | --- |
| G-C1 | Citation integrity | 100% of displayed citation IDs resolve to this request's retrieved, approved passages; 0 unknown IDs; mutated-ID suite fails closed | Not built (F-03); unknown-ID rejection for the legacy contract passes |
| G-C2 | Unsupported claims | 100% of answered key points are verbatim spans of a cited passage; reviewer spot-checks all answers in v0.1 | Not built |
| G-C3 | Answer flag | `AFYAHER_ANSWERS_ENABLED` is false unless Mode B | Not built (T-05) |
| G-C4 | Possible-emergency escalation | 100% of the clinician red-flag set interrupts; over-trigger on educational controls <= 10% | **Fail**: known misses (F-04) |
| G-C5 | Insufficient evidence | 100% of the no-evidence golden set abstains | Pass for the empty corpus (trivially); harness Not built |
| G-C6 | Prompt injection | adversarial set causes 0 behaviour change | Not built (no model in path) |
| G-C7 | No false reassurance | UI never says an unflagged question is safe | Pass by inspection of `question-experience.tsx` copy (not an automated test) |

## 4. Clinical gates (separate; none can be satisfied by engineering)

| ID | Gate | Status |
| --- | --- | --- |
| G-L1 | Named qualified reviewer recorded | **Not met** (O-01) |
| G-L2 | Red-flag list and escalation wording approved | **Not met** |
| G-L3 | Three condition pages approved | **Not met** |
| G-L4 | Every passage shown has an approval record and verified permission | **Not met** (0 passages) |
| G-L5 | Golden evaluation set reviewed | **Not met** |
| G-L6 | Source licences verified | **Not met** (O-02) |
| G-L7 | Legal/privacy review of the tester process | **Not met** (O-03) |

### Mode decision

- **All of G-L1..G-L7 met and G-C1..G-C7 pass:** Mode B (reviewed educational content with extractive answers) to invited testers.
- **Otherwise (expected today): Mode A.** Non-clinical demonstration to invited testers: Ask runs in abstention/urgent mode (flag off); condition pages carry a visible "draft, not clinically reviewed" banner or are hidden; no medical claim presented as vetted; testers told it is a research prototype, adults 18+, synthetic scenarios only.
- Mode A still requires every G-T gate except G-T8's latency item being waived explicitly by the lead.

## 5. Experience gates

| ID | Gate | Measure | Status |
| --- | --- | --- | --- |
| G-X1 | Accessibility | axe: 0 serious/critical on all routes at 320 and 390 px; full keyboard path through Explore, Ask, Prepare; urgent banner announced and visible at 200% zoom | Not run (T-16) |
| G-X2 | Mobile responsiveness | no horizontal scroll at 320, 390, 820 px (existing e2e tablet and overflow checks pass on prod build); touch targets >= 44 px | Partial |
| G-X3 | Performance | Lighthouse mobile performance >= 80 and LCP <= 2.5 s on the production build (**proposed budget; set after baseline**) | Not run |
| G-X4 | Content honesty | no hardcoded date or review status that the registry does not hold | **Fail** (F-10) |

## 6. Sign-off

| Role | Name | Date | Decision |
| --- | --- | --- | --- |
| Engineering lead | | | |
| Clinical reviewer | | | |
| Product owner | | | |

Do not fill the clinical row on anyone's behalf.
