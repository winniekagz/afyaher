# Claude Code and Codex ownership plan

Goal: parallel work with **no two agents editing the same file**. Task detail:
[SPRINT_BACKLOG.md](SPRINT_BACKLOG.md).

## Rules

1. One task = one branch (`t-NN-short-name`) and one PR using `.github/pull_request_template.md`. Exact commands and results in the PR.
2. An agent edits only files in its task's **Files** list. New files are fine inside the task's directory.
3. **Shared, append-only files** (`backend/app/core/config.py`, `docs/api/openapi.json`): add lines only; the lead resolves trivial merge conflicts. Regenerate OpenAPI after rebasing, never hand-merge it.
4. **Frontend is a git submodule.** Agents work in `frontend/` on feature branches of `winniekagz/frontend`; the lead merges frontend PRs first, then bumps the pointer in one root commit. Two frontend branches may be open at once only if they touch disjoint files (see matrix).
5. Agents never set `approved`, never fabricate sources or review records, never add dependencies without the approval flag, and never touch `backend/.env`.
6. Each agent runs its lane's checks before opening a PR: backend `uv run pytest -q && uv run ruff check . && uv run ruff format --check .`; frontend `npm run lint && npm run format:check && npm run typecheck && npm test`.

## Lanes

| Lane | Agent | Tasks | Exclusive files |
| --- | --- | --- | --- |
| B1 evidence core | **CC** | T-01, T-02, T-03, T-04, T-05, T-24, T-23 | `schemas/evidence.py`, `schemas/questions.py`, `services/{citations,evidence,extractive,answer_validation,questions}.py`, `data/sources/*` |
| B2 safety + evals | **CX** | T-06, T-07 | `services/question_safety.py`, `backend/evals/**`, `tests/test_safety_screen.py` |
| B3 platform + API surface | **CX** | T-08, T-09, T-10, T-22 | `main.py`, `api/v1/{education,knowledge,health}.py`, `schemas/catalogue.py`, `core/question_limits.py`, `core/logging.py`, `compose.yaml` |
| D deploy | **CC** | T-11 | `deploy/**` |
| F1 Ask UI | **CC** | T-13, then T-18, T-19 | `lib/api.ts`, `components/questions/**`, `app/learn/**`, `components/learn/**`, `lib/learn/**` |
| F2 content + sources | **CX** | T-14, T-17 | `lib/content/conditions.ts`, `lib/sources.ts`, `app/sources/**`, `components/education/**`, `components/appointment/**`, `components/ui/primitives.tsx` |
| F3 frontend platform | **CX** | T-12, T-15, then T-16 | `next.config.ts`, `Dockerfile`, `eslint.config.mjs`, `playwright.config.ts`, `e2e/**`, `app/dev/**`, `globals.css` (T-16 only) |
| Feedback (P1) | **CX** | T-20 | `api/v1/feedback.py`, `schemas/feedback.py`, `app/feedback/**` |

Why this split: CC takes the evidence chain (strongest cross-file reasoning, longest
dependency chain) and the Ask/Learn UI that consumes it; CX takes the independent
hardening, safety-table, evaluation, and content-plumbing tasks that have clear,
mechanical acceptance criteria. Swap freely if one tool is unavailable, but keep each
lane with a single owner at a time.

## Safe parallel sets (verified disjoint)

| Wave | Day | Run in parallel | Notes |
| --- | --- | --- | --- |
| 1 | Thu 3 Dec | CC: T-01, T-24 · CX: T-06, T-08, T-09, T-15 | T-25/T-26/T-27 (HUMAN) start now |
| 2 | Fri 4 Dec | CC: T-02, T-11 · CX: T-07, T-10, T-12, T-14 | Release mode (D-02) decided by end of day |
| 3 | Sat 5 Dec | CC: T-03, T-04, T-13 · CX: T-17, T-22 · then T-16 | T-05 only if Mode B; T-18+ only if all P0 gates are green |
| 4 | Sun 6 Dec | Verification only | Run [RELEASE_CHECKLIST.md](../quality/RELEASE_CHECKLIST.md); no feature merges after Saturday 20:00 |

## Conflict matrix (the only overlaps and how they are handled)

| Overlap | Between | Resolution |
| --- | --- | --- |
| `frontend/lib/api.ts` | T-13 (CC) and T-14 (CX) | T-13 owns it; T-14 adds `lib/sources.ts` and imports from `api.ts` only after T-13 merges |
| `backend/app/core/config.py` | T-05, T-08, T-10 | append-only rule |
| `backend/app/main.py` | T-09 and T-20 | T-20 adds one router-include line after T-09 merges |
| `docs/api/openapi.json` | T-02, T-08, T-20 | regenerate after rebase |
| `frontend/lib/content/conditions.ts` | T-14, T-17 | T-17 starts after T-14 merges |
| `frontend/app/globals.css` | T-16 vs everyone | T-16 runs last and rebases |
| `.github/workflows/backend.yml` | T-07 | single owner |

## What agents must hand back

Per task: changed files, behaviour, exact commands run with real outcomes, new risks,
and the next smallest task, as `AGENTS.md` requires.
