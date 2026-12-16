# User flows

Legend: solid = implemented and verified; the **Proposed** section is not built.
Diagrams use Mermaid (renders on GitHub and in VS Code).

## Implemented

### Explore

```mermaid
flowchart LR
  H["/ Home"] --> L["/conditions"]
  H -->|local title search, no API| G["Guide match"]
  L --> C["/conditions/[slug]"]
  C -->|View source details| S["/sources/[id]?topic="]
  C --> A["/questions?topic="]
  C --> P["/appointment?topic="]
  S -->|hardcoded source data| S
```

Note: `/sources/[id]` reads the frontend's hardcoded list, while `/sources` reads the
backend registry (finding F-10).

### Ask (today: abstention only)

```mermaid
flowchart TD
  Q["/questions: topic + question"] --> V{"Validate: 3-2000 chars, topic enum"}
  V -->|invalid| E422["422 generic message, no echo"]
  V --> U{"Screen: urgent / personal / topic"}
  U -->|urgent pattern| UG["urgent_guidance"]
  U -->|personal advice, unsupported, mismatch| OS["out_of_scope / clarification_needed"]
  U -->|ok| M{"Any approved passage for topic?"}
  M -->|none (today: always)| IE["insufficient_evidence / no_approved_evidence"]
  M -->|some| R["Typesense search (4 s timeout)"]
  R -->|error| SU["503 service_unavailable"]
  R -->|none| IE
  R -->|candidates| VU["insufficient_evidence / verification_unavailable"]
```

Every branch returns zero citations and `grounding: "not_established"`.

### Prepare

`/appointment?topic=` -> edit/add/remove (max 15) -> copy to clipboard. State lives in
React memory only; refresh clears it.

## Proposed (not built)

### Ask with answers (Mode B only)

```mermaid
flowchart TD
  Q["Question"] --> V["Validate"] --> U["Safety + scope screen"]
  U -->|stop| NA["Non-answer outcome"]
  U --> R["Retrieve approved passages"]
  R --> E{"Evidence sufficient?"}
  E -->|no| IE["insufficient_evidence"]
  E -->|yes| X["Compose extractive answer (verbatim sentences + passage IDs)"]
  X --> CV{"Citation + claim validation"}
  CV -->|any failure| IE
  CV -->|pass| OUT["answered: key points, citations, limitations, next steps"]
```

### Learn (P1)

Condition -> module list -> step (concept card -> check question -> source) ->
completion summary -> link to Prepare. Rendered from validated module JSON; each step
carries a source ID and review status. Nothing is shown as reviewed without a review
record.

### Prepare (P1 upgrade)

Same editor, five reviewed starter prompts per topic, optionally seeded from the Learn
journey the user just finished.

### Safety-escalation rules for every flow

1. A recognised possible-emergency pattern stops the flow before retrieval.
2. Static urgent guidance is always visible on Ask and torsion pages.
3. A non-match is never presented as reassurance.
4. Wording requires clinical review before real users see it.
