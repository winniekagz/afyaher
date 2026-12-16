# Source approval

How a source becomes citable. Matches the code in `backend/app/services/knowledge.py`
and `schemas/knowledge.py`. **Today nothing is approved.**

## Three independent gates

| Gate | Field(s) | Who decides |
| --- | --- | --- |
| Legal permission to process the text | `ingestion_permission=permitted` + `license`, `authorization_reference`, `authorization_date` | Content owner / legal |
| Source clinical review | `clinical_review_status=approved` | Qualified clinician |
| Passage review | `CuratedPassage.review_status=approved` + `approved_at` + `reviewer_qualification` | Qualified clinician |

A source is production-eligible only if all hold: not synthetic, `content_scope=production`,
permission granted, clinical status approved, and `ingestion_status=ingested`
(`is_eligible_for_production_retrieval`). A passage is indexable only if its source is
eligible and the passage itself is approved. Re-indexing deletes stale or tampered
records.

## Current registry (`backend/data/sources/pcos.json`)

| Source | Publisher | Scope | Review | Permission | State |
| --- | --- | --- | --- | --- | --- |
| `who-pcos` | WHO | production | not_reviewed | not_verified | metadata only |
| `fda-pcos` | US FDA | development_only | not_reviewed | not_verified | metadata only |
| `monash-pcos-guideline` | Monash University | production | not_reviewed | not_verified | metadata only |

Cysts and torsion have **no registry**. The frontend hardcodes `nhs-cysts` and
`bmj-torsion` (F-10); neither exists in the backend, and no permission to reuse NHS or
BMJ text has been established. WHO/FDA/Monash text reuse terms must be read and recorded
by a person; they are unverified here. Do not assume a public web page is reusable.

## Approval procedure (Proposed)

1. Curator adds the source metadata (registry JSON) with exact URL, publisher, dates.
2. Human verifies and records licence/permission and its evidence URL or document.
3. Curator drafts passages by hand (or from the permitted text) into `passages.json` with
   `review_status: pending_review`.
4. Clinician reviews source then each passage; sets `approved`, timestamp, qualification.
5. Run `uv run python -m scripts.index_approved_passages`; check report and the
   `/knowledge/search` provenance validation.
6. Record the decision in [DECISION_LOG.md](../delivery/DECISION_LOG.md) and
   [PROGRESS.md](../delivery/PROGRESS.md).

## Minimum corpus for a Mode B release (proposal, needs clinician agreement)

For each of PCOS, cysts, torsion: 5-10 short passages covering definition, how
clinicians assess it, and when care is urgent. That is the smallest set that lets the
three condition pages and the starter questions be answered extractively. Decision D-04
covers acquiring cysts/torsion sources.
