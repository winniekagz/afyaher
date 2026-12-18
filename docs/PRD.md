# AfyaHer product requirements (v0.1 research release)

Status: **draft working specification**, created 2 December 2026 from the root
`AfyaHer_PRD.docx` (v0.1, 4 Nov 2026), the repository audit
([RELEASE_AUDIT_V0_1.md](audits/RELEASE_AUDIT_V0_1.md)) and the release brief. It has **not**
been reviewed by a clinician or the product owner. Legend: **[Implemented]** verified
in code, **[Proposed]** intended but not built, **[Assumption]** unvalidated,
**[Decision needed]** see [DECISION_LOG.md](delivery/DECISION_LOG.md).

## 1. Product

AfyaHer is a Kenya-first (long-term Africa-wide) reproductive-health **education**
product for adults 18+. It helps people understand a condition, find trustworthy
sources, recognise when professional care is needed and prepare questions for a
clinician. It is **not** a diagnostic, symptom-checking, triage, prescribing or
treatment service. Initial scope: PCOS, ovarian cysts, ovarian torsion; uterine fibroids added
16 Dec 2026 (decision A-20). English only.

Design inspirations (guidance only, not requirements): Perplexity (evidence-backed
discovery), Duolingo (guided learning), Visible Body (anatomy), Ada (structured
interaction), Flo (accessible tone).

**Problem hypotheses [Assumption, no user research done]:** information is fragmented
or alarmist; people cannot tell credible from non-credible sources; access barriers
make clinician time scarce, so preparing questions has value.

## 2. Four core flows

| Flow | Purpose | Status |
| --- | --- | --- |
| **Explore** | Browse three condition pages, inspect sources | UI [Implemented]; copy unreviewed |
| **Ask** | Evidence-backed educational Q&A with citations | Abstention/urgent outcomes [Implemented]; answers [Proposed], blocked by evidence |
| **Learn** | Guided, structured learning modules | [Proposed] (P1); nothing exists |
| **Prepare** | Build a list of questions for a clinician | 3 editable starters/topic [Implemented]; 5 questions [Proposed] |

Diagrams: [USER_FLOWS.md](product/USER_FLOWS.md).

## 3. Release scope (v0.1, Sunday 6 Dec 2026)

| Priority | Item | Current state |
| --- | --- | --- |
| **P0** | Evidence-backed educational Q&A | **Not built** (extractive design proposed, T-01..T-05) |
| P0 | Approved citations | Blocked: 0 approved passages |
| P0 | Safety escalation and fallback handling | Partial; known false negatives (F-04) |
| P0 | Three condition pages | Built; clinician review missing |
| P0 | Mobile-responsive web app | Built; a11y/perf unmeasured |
| P1 | Five-question appointment preparation | 3 questions today |
| P1 | Reusable learning-module renderer | Missing |
| P1 | One reviewed learning journey | Missing; needs reviewed content |
| P1 | Research feedback collection | Missing; needs privacy decision D-05 |
| P2 | Expo preview, offline, personalisation, 3D anatomy, local languages | **Do not start** until P0 gates pass |

Hard rule: P2 work is not allowed before the P0 release gates in
[RELEASE_CHECKLIST.md](quality/RELEASE_CHECKLIST.md) are satisfied.

### Release modes

The release mode is chosen by the clinical-readiness gate, not by engineering progress:

- **Mode A: non-clinical demonstration.** No clinical claim is presented as reviewed.
  Ask runs in abstention/urgent mode only. Allowed with no clinician.
- **Mode B: reviewed educational content.** Condition pages and a small passage set
  are signed off by a qualified clinician; extractive answers enabled with citations.
- **Never in v0.1:** unrestricted public access to AI-generated clinical text.

## 4. Requirements

IDs are stable; "Acceptance" is measurable. Existing PRD docx IDs (US-01..06) are kept.

| ID | Requirement | Acceptance | Status |
| --- | --- | --- | --- |
| R-01 (US-01) | Visitor can choose Explore, Ask or Prepare from the home page | Reachable by keyboard on a 320 px viewport; e2e covers it | Implemented |
| R-02 (US-02) | Browse the 3 condition pages with source links and honest review state | Pages render; each states clinical-review status from data, not literal text | Partial (status text hardcoded) |
| R-03 (US-03) | Ask a topic-specific question | Validated 3-2000 chars; returns one of 5 statuses; no echo of input; no persistence | Implemented (non-answer only) |
| R-04 (US-04) | Inspect where a statement came from | Every displayed citation maps to a retrieved, eligible, approved passage; unknown IDs fail closed | Not built (F-03) |
| R-05 (US-05) | Prepare for an appointment | 5 general prompts per topic, editable, copyable, no personal data stored | 3 prompts today |
| R-06 (US-06) | Possible-emergency wording interrupts normal answering | 100% of the clinician-approved red-flag set interrupts; no reassurance text | Partial (F-04) |
| R-07 | Insufficient evidence yields an explicit limitation | Golden set: 100% of unanswerable questions abstain | Implemented for empty corpus |
| R-08 | No unreviewed clinical text is shown as reviewed | UI badge derives from review record; build fails on `approved` without a record | Proposed (T-14) |
| R-09 | Restricted access during research release | Only invited testers can reach the app | Proposed (T-11, D-03) |
| R-10 | Research feedback | Structured, non-identifying, no question text | Proposed (D-05) |
| R-11 | Learn: one reviewed journey via a reusable renderer | Renders from validated JSON; every step cites an approved source | Proposed (P1) |

## 5. Non-goals and exclusions

Diagnosis, symptom assessment, personalised treatment, medication dosing, fertility
prediction, emergency triage, medical-record upload, chat history, accounts, payments,
clinician dashboards, native apps, Kiswahili/other languages (P2).
WhatsApp is in scope as a conversational channel (decision A-25, 17 Dec 2026);
it never shows clinically unreviewed medical answers.

## 6. Non-functional requirements (targets are proposals, set after baselines)

Accessibility: WCAG 2.2 AA review of core flows (no conformance claimed). Performance:
mobile low-bandwidth friendly. Privacy: no raw health question persisted or logged.
Reliability: timeouts, typed failures, fail-closed. Security: validation, CORS, rate
limits, secrets server-side. Measured gates: [RELEASE_CHECKLIST.md](quality/RELEASE_CHECKLIST.md).

## 7. Open product questions

See [DECISION_LOG.md](delivery/DECISION_LOG.md): D-01 answer style, D-02 release mode,
D-03 hosting/access, D-04 cysts/torsion sources, D-05 feedback storage, D-06 Kenya
context (clinics, emergency numbers) without unsupported local claims.
