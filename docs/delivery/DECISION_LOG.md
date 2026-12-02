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

## Open

| ID | Question |
| --- | --- |
| O-01 | Who is the qualified clinical reviewer, and what evidence of qualification will be recorded? |
| O-02 | Are WHO, FDA and Monash terms compatible with storing and displaying their text? Who verifies? |
| O-03 | Does a Kenyan data-protection obligation apply to the research tester process (consent, retention)? Needs legal input. |
| O-04 | Who are the testers and how are they invited and consented? |
| O-05 | Should the frontend submodule be merged into this repository to simplify parallel agent work after the release? |
