# AfyaHer documentation index

Start here. This index separates the documents that describe the project **today**
from historical records. When documents conflict, the canonical document wins; among
plans, the architecture reassessment of 16 Dec 2026 (recorded in
[ARCHITECTURE.md](ARCHITECTURE.md#architecture-v2-proposed-16-dec-2026) and
[DECISION_LOG.md](delivery/DECISION_LOG.md)) takes precedence, subject to the owner's
approval of its proposed decisions.

## Canonical (keep current)

| Concern | Document |
| --- | --- |
| Engineering rules for agents | [`CLAUDE.md`](../CLAUDE.md), [`AGENTS.md`](../AGENTS.md) |
| Product scope and acceptance | [PRD.md](PRD.md), [product/USER_FLOWS.md](product/USER_FLOWS.md) |
| Architecture (current and proposed v2) | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Decisions (accepted, proposed, open) | [delivery/DECISION_LOG.md](delivery/DECISION_LOG.md) |
| Backlog (T-xx tasks) | [delivery/SPRINT_BACKLOG.md](delivery/SPRINT_BACKLOG.md) |
| Progress log (resume here) | [delivery/PROGRESS.md](delivery/PROGRESS.md) |
| Engineering learning notes | [learning/ENGINEERING_NOTES.md](learning/ENGINEERING_NOTES.md) |
| API contracts | [engineering/API_CONTRACTS.md](engineering/API_CONTRACTS.md), [api/openapi.json](api/openapi.json) |
| Question pipeline | [engineering/AI_PIPELINE.md](engineering/AI_PIPELINE.md) |
| Evidence contract | [engineering/EVIDENCE_CONTRACT.md](engineering/EVIDENCE_CONTRACT.md) |
| Evaluation | [quality/AI_EVALUATIONS.md](quality/AI_EVALUATIONS.md), [`backend/evals/`](../backend/evals/README.md) |
| Clinical safety and source approval | [clinical/CLINICAL_SAFETY.md](clinical/CLINICAL_SAFETY.md), [clinical/SOURCE_APPROVAL.md](clinical/SOURCE_APPROVAL.md) |
| Release gates | [quality/RELEASE_CHECKLIST.md](quality/RELEASE_CHECKLIST.md) |
| Local setup | [`README.md`](../README.md), [TYPESENSE_SETUP.md](TYPESENSE_SETUP.md), [CI.md](CI.md) |

## Reference (accurate for their area, not updated every milestone)

[SYSTEM_DESIGN.md](SYSTEM_DESIGN.md), [AI_SAFETY.md](AI_SAFETY.md),
[API_INTEGRATION.md](API_INTEGRATION.md), [knowledge-base/](knowledge-base/README.md),
[audits/RELEASE_AUDIT_V0_1.md](audits/RELEASE_AUDIT_V0_1.md) (2 Dec 2026 baseline),
[audits/QUESTION_DISCOVERY_READINESS_AUDIT.md](audits/QUESTION_DISCOVERY_READINESS_AUDIT.md).

## Historical (point-in-time records; do not implement from them)

`DAY1_*`, `STEP5_*`, `STEP6_*`, `CI_VERIFICATION.md`, `API_VALIDATION_VERIFICATION.md`,
`IMPLEMENTATION_STATUS.md`, `FRONTEND_UX.md`, `plans/`, and the 4 Nov 2026 audits
`audits/AFYAHER_{CURRENT_STATE_AUDIT,GAP_ANALYSIS,IMPLEMENTATION_ROADMAP,NEXT_MILESTONE}.md`.
The root `AfyaHer_PRD.docx` and `AfyaHer_Architecture.docx` are v0.1 drafts superseded by
the Markdown documents above.
