# Decision log

Format: ID, status, decision, rationale. **Accepted** means made and recorded in
repository history or instructions. **Proposed** is an engineering recommendation that
needs the product owner. **Open** has no recommendation yet. Do not treat Proposed as
approved.

## Accepted (already in force)

| ID | Decision | Source |
| --- | --- | --- |
| A-01 | Modular monolith: Next.js presentation, FastAPI owns domain logic; no microservices, queues, LangChain/LangGraph | `AGENTS.md`, `CLAUDE.md` |
| A-02 | Education only; no diagnosis, triage, dosing or fertility prediction | `AGENTS.md` |
| A-03 | Typesense for text retrieval of approved passages; no embeddings; no fallback to a weaker retriever on failure | `docs/ARCHITECTURE.md`, `AI_SAFETY.md` |
| A-04 | Passage-level approval is separate from source-level permission and review | `docs/SYSTEM_DESIGN.md` |
| A-05 | `POST /api/v1/questions` is abstention-only until claim-level verification exists | `schemas/questions.py` |
| A-06 | No persistence or logging of health questions; anonymous use | `AGENTS.md` |
| A-07 | Frontend lives in a separate repo as a submodule | `.gitmodules` |
| A-08 | T-01 (3 Dec 2026): use frozen internal `EvidencePassage` for production retrieval, provenance and citation resolution; retain manifest/API DTOs as boundary formats and preserve Typesense v2 IDs | Explicit user T-01 request; [contract and tradeoffs](../engineering/EVIDENCE_CONTRACT.md) |

A-08 details: approval provenance comes from current manifest records, never an
index flag. Revalidate every retrieved candidate against current source/approval
records; reject duplicates and mismatches in full. `source_version` is a local
registry fingerprint, not a publisher revision. Legacy positional fixture
helpers are explicitly named and excluded from production retrieval. No API or
collection migration, new dependency, answer generation or clinical approval is
part of this decision. Source versioning beyond recorded metadata remains a
future content-governance decision; upstream changes cannot be inferred.
| A-20 | Uterine fibroids added as a fourth topic (`uterine-fibroids`), alongside PCOS, ovarian cysts and ovarian torsion | Owner decision, 16 Dec 2026 |
| A-21 (ADR-01) | Development evidence scope: real but clinically unreviewed sources are saved only in git-ignored `backend/.local/`, split into `DevPassage`s with no approval fields, kept in a separate search collection, and answered only with grounding `development_unreviewed`; never production-eligible. Licence recorded per source as the page states it; no-derivatives sources are quoted exactly, never reworded | Owner approval, 16 Dec 2026 |
| A-22 (ADR-02) | Local inference: Ollama over plain HTTP from the standard library, loopback hosts only, development only; no SDK or LangChain. Embedding model `nomic-embed-text`; generation experiments with fictional evidence only. Generated medical answers stay disabled | Owner approval, 16 Dec 2026 (M3 brief) |
| A-23 (ADR-03) | Experimental semantic and hybrid retrieval for development evidence in an isolated `afyaher_dev_*` Typesense collection. Production retrieval stays A-03 (approved passages, text search, no embeddings); adoption there is conditional on evaluation. Real sources enter the development index only when the owner sets `search_index_permitted` per source | Owner approval, 16 Dec 2026 (M3 brief) |
| A-24 | Source-audience weighting (public +0.3, clinician 0, research −0.3) in the development answer builder is a provisional, experimental ranking parameter, not a clinical authority score | Owner, provisional, 16 Dec 2026 |
| A-25 | WhatsApp is in scope as a conversational channel, for a simple chatbot experience for people seeking information or newly diagnosed. Resolves the ADR-11 scope conflict. Channel policy unchanged: no unreviewed medical answers on WhatsApp; no real users until clinical, privacy and security gates clear | Owner decision, 17 Dec 2026 |
| A-26 | Four CC BY-NC-ND articles (cysts, fibroids) allowed for private development search as exact, credited quotes, never reworded (no LLM rewriting). Cleveland Clinic stays excluded. Not legally assessed | Owner decision, 17 Dec 2026; [DEV_INDEX](../knowledge-base/DEV_INDEX.md) |
| A-27 | Plain-language sentence selection for development answers: drop sentences about fetuses or children, directives (should/must), research commentary and dense jargon; chat replies show the two best sentences. Selection only, no rewording | Owner request ("sanitised responses"), 17 Dec 2026 |
| A-28 | Retrieval workflow for real-world questions. The router asks one tap-to-answer question for open or emotional messages, after the urgent and personal-advice screens. For risk questions, sentence selection leads with a stated effect over pure reassurance, but never with a sentence that answers less of the question. Pregnancy-only sentences are dropped unless pregnancy is asked about. Lesson: exact, cited quotes can still mislead by omission (one-ovary review: the summary reassured while the body reported earlier menopause), so risk answers need balance checks and clinical review | Owner request, 17 Dec 2026; `evals/run_lay_questions.py` |
| A-29 | First model step: a local Ollama chat model may rewrite a question into search terms and a question type. Its output is used for search and sentence selection only; it is never shown and never becomes answer text. Loopback only; any failure or timeout leaves the rule-based path unchanged. Off by default (`QUERY_REWRITER=off`) until `evals.run_lay_questions --rewriter ollama` shows more answers without more off-target replies and with acceptable latency. Generated answer text stays disabled (A-22) | Owner request, 17 Dec 2026; [LOCAL_AI_SETUP](../engineering/LOCAL_AI_SETUP.md) |

## Proposed (need an owner decision)

| ID | Decision | Recommendation | Why | Needed by |
| --- | --- | --- | --- | --- |
| D-01 | Answer style for v0.1 | **Extractive**: show verbatim approved sentences with citations; no LLM in the answer path | Removes hallucination and prompt-injection risk, makes claim validation a substring check, achievable in the window. LLM paraphrase deferred. | Thu 3 Dec |
| D-02 | Release mode | **Mode A (non-clinical demo) by default; switch to Mode B only if a clinician approves red-flag wording, condition pages and passages by Fri 4 Dec** | Clinical readiness is red; engineering cannot substitute for review | Fri 4 Dec |
| D-03 | Hosting and access control | A single small VM or container host behind TLS reverse proxy with invite-only auth; no public indexing | "Restricted release" currently has no mechanism (F-08). Choice of provider/region is a privacy decision (health-adjacent text, Kenyan users) | Fri 4 Dec |
| D-04 | Sources for cysts and torsion | Prefer guidelines or fact sheets whose licence clearly permits reuse; drop NHS/BMJ hardcoded entries unless permission is recorded | Nothing is permitted today (F-01, F-10) | Thu 3 Dec |
| D-05 | Where feedback is stored | Structured-only, no free text, store in a small append-only file/DB on the host, no question text | Avoids collecting health narratives; Postgres not otherwise needed | Fri 4 Dec |
| D-06 | Kenya-specific content (emergency numbers, facilities) | Exclude from v0.1 unless a reviewer supplies verified wording | Unsupported local claims are a stated PRD risk | Fri 4 Dec |
| D-07 | Non-English input | English-only; show a fixed "English only; if this is urgent seek care now" outcome instead of silently passing | Swahili red flag currently bypasses screening (H-4) | Thu 3 Dec |
| D-08 | Keep Typesense, defer Postgres/pgvector | Defer | No relational or vector need for a ~30-passage corpus; avoids migrations and extra ops | now |
| D-09 | Condition-page copy | Treat existing editorial text as **draft**; torsion page reviewed first | Contains emergency claims | Fri 4 Dec |
| D-10 | Deprecate rather than delete `/education/ask` | Deprecate (stop echoing input), remove after v0.1 | Avoids a breaking change without approval | Thu 3 Dec |

### Architecture v2 proposals (reassessment, 16 Dec 2026)

Decisions remain proposals except where acceptance is recorded below.
Context: [ARCHITECTURE.md](../ARCHITECTURE.md#architecture-v2-proposed-16-dec-2026).

| ID | Decision | Recommendation | Why | Blocks |
| --- | --- | --- | --- | --- |
| ADR-04 | Answer modes | Extractive default; LLM synthesis experimental, flagged, development scope only | Extends D-01 | Phase 9 |
| ADR-05 | Verification policy | Deterministic checks are the gate; an LLM judge is advisory only | A model cannot be its own verifier | Phase 9 |
| ADR-06 | Conversation context | Client-held, at most 4 turns, topic carried forward, safety screen on every turn, nothing stored | Chat follow-ups without chat-history storage | Phase 8 |
| ADR-07 | Streaming | SSE for progress and source events only; complete verified answer as one event; after T-05 | Never stream unverified medical text | Phase 8 |
| ADR-08 | Package layout | Move modules into workflow packages only when a task touches them | No big-bang refactor | — |
| ADR-09 | Evaluation harness | `backend/evals/` (not shipped); deterministic evaluations and baselines in CI; model experiments local only | Reproducible regression gates | **Accepted by owner instruction for M1, 16 Dec 2026** |
| ADR-10 | Retire legacy paths | Remove the OpenRouter research helper and `/education/ask` (with D-10) | Reduce attack surface and duplicate paths | T-08 |
| ADR-11 | Conversation channels (web, mobile, WhatsApp via Twilio) | Keep as a disabled-by-default experiment with fictional mock evidence; WhatsApp never shows `development_unreviewed` answers. Conflicts with WhatsApp and native apps being out of scope in `CLAUDE.md` and `PRD.md`: the owner must change scope before any non-test use | Owner request of 16 Dec 2026; see [CONVERSATION_EXPERIMENT.md](../engineering/CONVERSATION_EXPERIMENT.md) | Sandbox, real evidence |
| ADR-12 | Server-side conversation state for WhatsApp | In-memory, 30-minute TTL, capped; topic, step and message IDs only; no text, no phone numbers (HMAC id); single process | WhatsApp clients can't hold context (an exception to ADR-06); Redis is excluded and a database would be chat history | ADR-11 |
| ADR-13 | Dialogflow ES for intent recognition | Optional; local rules by default; urgent screen runs before it; fallback on any failure; uses approved google-auth ADC with manual development override, pending Google data-handling review for real use | It sends message text to Google | Live Dialogflow |

### Provisional local decisions, 17 December 2026

Owner approval covers one adult tester, their own phone and synthetic messages.
No change to public release scope or clinical review requirements.

- **ADR-11** — Use a dedicated loopback FastAPI entry point for the signed POST
  only. Restrict it to the tester via a locally entered sender HMAC. No public
  API, development answers, docs, search or model endpoints. Disable tunnel
  inspection and close the tunnel immediately after testing.
- **ADR-12** — Keep the existing bounded volatile store. Clear it for the sender
  if a signed opt-out reaches the app. Twilio controls Sandbox membership.
  Duplicate suppression expires and does not authenticate message freshness.
- **ADR-13** — Stage 1 forces local recognition. Stage 2 may reuse the owner's
  ES intents after setup, with automatic ADC refresh. Screen urgent wording
  first, then personal diagnostic requests before sending text to Google.
  No medical knowledge or answers in Dialogflow.

## Open

| ID | Question |
| --- | --- |
| O-01 | Who is the qualified clinical reviewer, and what evidence of qualification will be recorded? |
| O-02 | Are WHO, FDA and Monash terms compatible with storing and displaying their text? Who verifies? |
| O-03 | Does a Kenyan data-protection obligation apply to the research tester process (consent, retention)? Needs legal input. |
| O-04 | Who are the testers and how are they invited and consented? |
| O-05 | Should the frontend submodule be merged into this repository to simplify parallel agent work after the release? |
