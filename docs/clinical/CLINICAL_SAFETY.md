# Clinical safety

Status: engineering hazard analysis, **not clinically reviewed**. No qualified clinician
has approved any content, rule or wording in this repository. Nothing here is a
clinical, regulatory or security approval. Rules in `AGENTS.md` / `CLAUDE.md` remain
authoritative.

## Principles

Education only: no diagnosis, symptom assessment, treatment, dosing, fertility
prediction or emergency triage. A non-match of any safety rule is **not** evidence of
safety. Unknown or ineligible evidence means abstain.

## Hazard register

| ID | Hazard | Current control | Residual risk | Needed |
| --- | --- | --- | --- | --- |
| H-1 | Possible torsion/ruptured cyst described but not interrupted | Regex (`question_safety.py`) + static urgent banner on Ask and torsion page | **High**: verified miss on "ovary is twisting... feel faint"; "bleeding heavily and fainting" now caught by a **provisional, unreviewed** bleeding + blood-loss-sign rule (16 Dec 2026) | Clinician-defined red-flag list; negation/hypothetical handling; tests from it (T-06) |
| H-2 | Educational question wrongly forced to urgent (alarm fatigue) | none | Medium: "What causes severe pelvic pain in PCOS?" and starter "Who should assess suspected torsion?" trigger urgent | Same list defines both directions; catalogue-vs-screen test exists (`test_question_catalogue.py`) |
| H-3 | Personal medical question answered as education | Regex for "should I / do I have / my symptoms" | Medium: "how do I know if I have PCOS" passes | T-06 |
| H-4 | Non-English urgent text unscreened (Swahili) | none (P2 scope) | Medium for a Kenya release | Decide D-07: block unscreened non-English text with a "English only" notice |
| H-5 | Fabricated or wrong citation | T-01 canonical hash-ID resolver checks current registry/approval records, exact text, source versions and whole-batch duplicates; frontend still rejects any citation today | Low now (no displayed citations), **High once answers exist**; provenance is not claim support | T-04, T-05 and clinical review; [T-01 contract](../engineering/EVIDENCE_CONTRACT.md) |
| H-6 | Valid citation, unsupported claim | none (no answers) | n/a now | Extractive answers + span check; eval set (T-04, T-07) |
| H-7 | Unreviewed copy shown as authoritative | Pages say "clinical review pending" in static text | Medium: copy includes emergency claims, hardcoded | Review state from data; reviewer sign-off (T-14); torsion page first |
| H-8 | Reassurance from silence ("nothing urgent flagged") | UI says non-match does not establish safety | Low | Keep copy; include in eval |
| H-9 | Outdated or over-claimed source metadata | Registry records null dates | Medium: frontend shows dates the registry does not hold (F-10) | Single source of truth (T-14) |
| H-10 | Sensitive health text leaks via logs/analytics | No logging at all; no analytics | Low now, **Medium once logging added** | Privacy-safe log schema (T-09) |
| H-11 | Real patients reach an unreviewed AI | Private prototype; `noindex` | **High if hosted openly** | Access gate (T-11); release mode A/B rules |

## Emergency and escalation wording

`URGENT_GUIDANCE` (`question_safety.py:14`) and the frontend `urgentMessage`
(`lib/content/conditions.ts:155`) are two copies of near-identical text (the frontend
adds "If torsion is suspected"). They have not been clinically reviewed, contain no
Kenya-specific action (e.g. emergency number, nearest facility guidance), and must be
reviewed together. Local-context content is an open decision (D-06); do not invent
numbers or facilities.

## Clinical review process (Proposed)

1. Appoint a qualified reviewer (role and qualification recorded; unresolved: **who**).
2. Reviewer approves in order: (a) red-flag list and escalation wording, (b) three
   condition pages, (c) each passage (writes `approved_at` and
   `reviewer_qualification` in `passages.json`), (d) evaluation expectations.
3. Re-review cadence: set by reviewer; record the date on each source.
4. Automation must never set `approved` on any source, passage or page.

## Release restriction

If (1) is unresolved by Friday 4 Dec, release Mode A only
([RELEASE_CHECKLIST.md](../quality/RELEASE_CHECKLIST.md) §4).
