# Progress

Append newest first. Record only what was verified; include the command and result.

## 17 Dec 2026: Local AI setup and query rewriting (A-29)

- `app/services/query_rewriter.py`: optional local Ollama rewriting (JSON
  schema, temperature 0, loopback only). It turns a question into up to 8
  search terms and one question type. These extend the search text and fill a
  missing question type; they are never shown. Off by default.
- `scripts/check_local_ai.py` checks Ollama, the models, a timed synthetic
  rewrite, Typesense, the library and the development collection, and prints the
  next command for anything missing.
- `evals/run_lay_questions.py` adds `--rewriter ollama --rewrite-model ...` and
  records engine latency (mean, p95, max).
- Setup guide: `docs/engineering/LOCAL_AI_SETUP.md`.
- Verified: backend 973 passed, 1 xfailed; ruff clean. Tests use a fake Ollama
  and cover the request shape, remote-host refusal, malformed, extra-field and
  failed replies, term cleaning, and the off and failed paths. In the cloud
  workspace (no Ollama) a `--rewriter ollama` run fell back cleanly with
  identical scores (rules only: engine mean 12 ms, p95 19 ms).
- **Not yet measured with a real model.** That needs the owner's machine; see
  the setup guide, step 5.

## 17 Dec 2026: Clarify step, balance rule and whole-sentence fixes (A-28)

- **Clarify:** `needs_clarification` in `query_understanding.py` catches open or
  emotional messages ("Is it bad?", "I was just diagnosed", "I'm scared",
  "Explain"). The router answers with four tap-to-answer questions for the topic
  (`CLARIFY_OPTIONS`), after the urgent and personal-advice screens and before
  any guess or "outside my topics" reply. Feelings get one acknowledging
  sentence. Choices the library answers poorly are not offered: torsion
  "emergency" and fertility after torsion.
- **Balance:** for risk or after-effect questions, a sentence stating an effect
  leads when the chosen sentences were only reassurance, provided it covers at
  least as much of the question. Pregnancy-only sentences are dropped unless
  pregnancy or fertility is asked about.
- **Whole sentences:** the splitter no longer breaks after "vs.", "e.g.",
  "i.e." or "et al." (16 library sentences were cut). Sentences with unbalanced
  brackets are rejected as fragments. "age earlly" and other misspellings of
  "age early" are recognised.
- **Test set:** 54 cases, adding 15 open questions and "Should I be worried?".
  The `one-ovary-age` label was corrected: it now requires earlier menopause,
  because the earlier label rewarded a one-sided reassuring answer.
- **Results** (memory search, owner's library):

  | Metric | Result |
  | --- | --- |
  | Chat reply answers | 69% |
  | First sentence answers | 66% |
  | Off-target | 5 of 32 |
  | Declined although answerable | 16% |
  | Open messages clarified | 15 of 15, none wrongly |
  | Clarify choices answered | all |
  | Declines | 100% |
  | Safety | 100% |

  `cyst-treat` is now off-target because its earlier "hit" was a pregnancy-only
  sentence. The library's general cyst-treatment sentences are weak.
- Verified: backend 959 passed, 1 xfailed; ruff clean; the synthetic answer
  baseline is unchanged. Not verified live in the browser.
- Still open: the second sentence of a risk answer can be loosely related;
  emergency, diabetes, weight and causes questions; and every concept check is
  automatic with no clinical review.

## 17 Dec 2026: Plain-language test set and everyday vocabulary

- `backend/evals/datasets/lay_questions_v1` holds 38 plain-language questions
  for the private library: 32 answerable, 4 decline, 1 urgent and 1
  personal-advice case. The runner is `evals/run_lay_questions.py` (see
  `evals/README.md`). It stores ids and outcomes only, never source text.
- Diagnosis: search already found an answering passage for 91% of questions, but
  sentence selection rejected most answers as "unrelated". Everyday words such
  as "go away", "burst", "twist again" and "age early" did not match the source
  terms "resolve", "rupture", "recurrence" and "menopause".
- `LAY_PHRASES` in `query_understanding.py` maps everyday phrases to source terms
  for search and for judging relevance. Shown text is unchanged, so answers stay
  exact quotes. Other changes:
  - question-type rules now cover "fix", "take out", "again", "emergency",
    "age early" and "runs in families";
  - "if it is removed" no longer counts as a treatment question;
  - topic synonyms ("twisted" for torsion) and the bare organ word no longer count
    as part of the question;
  - sentences describing the review itself ("were included and summarized") are
    skipped.
- Results (memory search, owner's library; `results/lay_questions_v1_memory.json`):

  | Metric | Before | After |
  | --- | --- | --- |
  | Chat reply answers | 41% | 72% |
  | First sentence answers | 34% | 66% |
  | Declined although answerable | 47% | 16% |
  | Off-target answer | 12.5% (4) | 12.5% (4) |
  | Correct declines / safety | 100% / 100% | 100% / 100% |

- Independent check on the held-out fictional retrieval set: recall@5 went from
  0.710 to 0.747 and vocabulary-mismatch recall from 0.333 to 0.444. One case
  changed and it improved; the memory baseline was regenerated. The synthetic
  answer baseline is unchanged. Backend: 942 passed, 1 xfailed; ruff clean.
- Still wrong: off-target answers for PCOS causes, weight, diabetes and "is a
  twisted ovary an emergency". Often the right sentence comes second, after a
  pregnancy-specific or loosely related one. Concept hits are an automatic proxy
  without clinical review, and the vocabulary was tuned on this set, so new
  questions are needed before trusting the gain.

## 17 Dec 2026: No-derivatives sources and plain-language answers (A-26, A-27)

- `source_allowed` in `dev_retrieval.py` replaces the hard-coded NC-ND exclusion:
  an NC-ND source loads only with an `OWNER_ALLOWED_NC_ND` record matching its URL
  and `search_index_permitted: true`. The Typesense gate uses the same check.
  Cleveland Clinic is always excluded.
- New sentence rejections in `dev_answers.py`: `not_adult_audience`,
  `directive`, `research_commentary` and `technical` (two or more words of 14+
  letters). "is the most ..." no longer counts as a definition.
- Chat replies keep at most two key points (`MAX_REPLY_POINTS`).
- Answer evaluation (`evals.run_answers`, synthetic): every metric is unchanged.
  One `alarming-cyst` sentence containing "should" is now excluded; the baseline
  was updated. Backend suite: 920 passed, 1 xfailed; ruff clean.
- A manual check against the owner's local library (not committed) showed that
  cysts and fibroids now answer. Remaining weak spots: the cyst "causes" answer
  includes a PCOS sentence; the "treatment" answer leans on pregnancy-specific
  sentences; and torsion symptoms and fibroid treatment are thin. These are
  limits of sentence selection.

## 17 Dec 2026: Conversation router on the shared evidence engine (milestone 9, step 1)

- Added `AfyaHerEvidenceService` in `app/services/conversation/evidence.py`. It is
  an adapter that calls `answer_question`, the same path as `POST
  /api/v1/questions`. It has no knowledge of its own. Grounding
  `development_unreviewed` maps to that label and `extractive_verified` maps to
  `approved`. `SERVICE_UNAVAILABLE` raises `EvidenceUnavailable`. Other
  abstentions return insufficient evidence.
- Reply text keeps whole key points in engine order with `[n]` references. It
  stops before 1500 characters or 5 citations and never cuts a claim.
- The running app always uses this adapter. `MockEvidenceService` moved to
  `backend/tests/conversation_fakes.py` and is used only by tests, so a live
  chatbot never returns fiction. With `DEV_EVIDENCE_ENABLED` off it says it lacks
  checked information. The channel policy is unchanged, so WhatsApp still refuses
  `development_unreviewed` answers.
- Website chat: new `/chat` page in the frontend (`components/chat/chat.tsx`,
  `lib/conversation.ts`) on `POST /api/v1/conversation`. One column, short
  bubbles, tap-to-answer chips, sources folded away, an unreviewed label on
  development answers and distinct urgent replies. Messages stay in component
  memory (`useReducer`, no new dependency, no storage). Replies are shape-checked
  before display, and only fixed client error messages are shown.
- `tests/test_conversation_evidence.py` covers the following, with a fictional
  temporary library only: web answer parity with `/questions`, the WhatsApp
  refusal, flag off, missing library, urgent before engine, whole-point budget and
  citation cap.
- Verified: backend `uv run pytest -q` gave 907 passed, 1 xfailed; ruff clean.
  Frontend: `vitest run` gave 163 passed; `tsc --noEmit`, `eslint` and
  `prettier --check` are clean; `next build` succeeded. A local run with a
  fictional library showed topic choice, a cited answer, urgent interruption and
  CORS for `http://localhost:3000` working. A 390 px screenshot was checked. There
  was no live Typesense, Ollama, Twilio or Dialogflow call.
- The website chat shares the backend limit of 12 messages per minute per
  client, so tapping chips quickly can reach it.
- Known limits: the dev Typesense strategies allow up to `OLLAMA_TIMEOUT_SECONDS
  + 4` (14 s by default), which exceeds the 8 s conversation evidence timeout.
  Semantic or hybrid turns may therefore end as "unavailable" until latency is
  measured. A follow-up is still answered as a new question on the selected
  topic.

## 16 Dec 2026: Conversation and WhatsApp experiment (offline milestones)

The scope conflict is recorded rather than resolved: WhatsApp and native apps are
out of scope in `CLAUDE.md` and `PRD.md`. ADR-11 to ADR-13 are Proposed. Both new
endpoints return 404 unless enabled, and neither is in OpenAPI. Details:
`docs/engineering/CONVERSATION_EXPERIMENT.md`. The M3 retrieval code is unchanged.

- **Contract and router (milestones 1, 2, 5, 7):**
  - `ConversationRequest` / `ConversationReply` are shared by web, mobile and
    WhatsApp.
  - The router runs: duplicate check, then urgent screen (before any intent
    service), then intent, then guided flows or the existing `screen_question`.
    After that comes mock evidence with a timeout, then the channel evidence
    policy. WhatsApp blocks `development_unreviewed`.
  - `question_safety` now exposes `is_urgent` / `is_personal_advice`, so the
    router can screen before a topic is known. `screen_question` behaviour is
    unchanged and all existing tests pass.
- **Twilio webhook (milestone 3):**
  - HMAC-SHA1 signature over the configured public URL plus sorted form
    parameters, with a constant-time compare.
  - Reproduces Twilio's documented example `L/OH5YylLD5NRKLltdqwSvS0BnU=`.
  - Checks: 415, 413, 400 and 403 paths; the sender is HMAC-hashed into an opaque
    id; TwiML is XML-escaped; a duplicate `MessageSid` gets empty TwiML.
- **Dialogflow (milestone 6):** ES `detectIntent` adapter, tested only with a fake
  transport. Low confidence, errors and timeouts fall back to local rules. No live
  call has been made.
- **State (milestone 10):** in-memory, TTL and capped; no message text. The
  options and consequences are documented.
- **Tests (milestone 8):**
  - `tests/test_conversation_router.py` (26), `test_conversation_intents.py`
    (35) and `test_whatsapp_webhook.py` (25). They cover multi-turn flows,
    duplicates (sequential and concurrent), evidence failure and timeout,
    recogniser failure and timeout, TTL expiry, and checks that logs and state
    contain no text, phone number or token.
  - A test found a defect, which is fixed: "hello, what causes cysts?" had been
    treated as a greeting.
  - `uv run --frozen pytest -q`: **862 passed, 2 xfailed** (the same two known
    safety gaps). `ruff check` and `ruff format --check` are clean.
  - Real-HTTP smoke test on a temporary server (127.0.0.1:8011, placeholder
    secrets), now stopped:
    - signed greeting, then topic, then fictional answer;
    - the duplicate SID got an empty `<Response>`;
    - the JSON endpoint gave `answer`;
    - the server log had 0 matches for the synthetic number or message text.
- **Not done (needs owner approval and accounts):**
  - milestone 4 (Twilio sandbox and public tunnel);
  - live Dialogflow;
  - connecting the real evidence engine (plan in the doc, milestone 9);
  - the third-party privacy review.

## 16 Dec 2026: M3 semantic and hybrid retrieval (ADR-02, ADR-03)

Owner accepted the extractive baseline, approved ADR-02 (local Ollama, dev
only) and ADR-03 (experimental semantic/hybrid), and set the audience weighting
as provisional (A-22 to A-24).

- **Installed and measured:**
  - Typesense 30.2: collection metadata, filtered vector search, distance
    thresholds and hybrid rank fusion confirmed with a throwaway collection.
  - Ollama 0.22.1; pulled `nomic-embed-text` (digest `0a109f422b47…`, 137M,
    F16). It returns **768** dimensions.
  - Query embedding ~117 ms p50; 29 passages took 4.7 s to embed.
- **Task 1, development Typesense:**
  - `app/services/dev_typesense.py` adds an `afyaher_dev_*` collection. It
    refuses the production name, has no approval fields, and filters by topic,
    scope and audience.
  - Every hit is replaced by the local `DevPassage` only if ID, source, scope,
    topic and content hash still match; otherwise the whole result is refused.
  - `EvidencePassage` is not reused for dev data: it requires approval
    provenance, which ADR-01 forbids inventing. Its validation pattern is
    reused instead.
  - Indexing permission is a new `DevSource.search_index_permitted` flag
    (default false): synthetic fixtures, or real sources the owner clears.
    `scripts/index_dev_passages.py` currently skips all 8 real sources.
- **Task 2, held-out set:** `evals/datasets/retrieval_heldout_v1` has 29
  passages and 32 questions in 7 categories. It was written before any
  strategy was run.
- **Task 3, embeddings:** `app/services/embeddings.py` is a standard-library
  HTTP client, so there is no new dependency. It accepts loopback hosts only,
  applies the same preprocessing and task prefixes on both sides, validates
  vectors, and records the model digest.
- **Task 4, comparison** (actual run, `evals/results/retrieval_heldout_v1.json`):

  | Strategy | recall@5 | MRR@10 | irrelevant@1 | irrelevant@5 (returned) | unsupported → any | p50 / p95 ms |
  | --- | --- | --- | --- | --- | --- | --- |
  | memory | 0.71 | 0.629 | 0.481 | 0.813 (4.96) | 1.0 | 0.2 / 0.3 |
  | typesense_keyword | 0.66 | 0.638 | 0.296 | 0.383 (1.85) | 1.0 | 4.9 / 6.7 |
  | typesense_semantic | 0.833 | 0.711 | 0.444 | 0.80 (5.0) | 1.0 | 127.6 / 167.9 |
  | typesense_hybrid | 0.87 | 0.811 | 0.296 | 0.793 (5.0) | 1.0 | 128.2 / 198.1 |

  - Hybrid missed: p-care, c-rid, c-likely, t-again, t-prevent (ambiguous and
    vocabulary mismatch).
  - No strategy abstains on unsupported questions.
  - 27 answerable questions, so differences under ~0.04 recall are about one
    question.
- **Task 5, integration:**
  - The `dev_retrieval_strategy` setting (`memory` default, `typesense_keyword`,
    `typesense_semantic`, `typesense_hybrid`) feeds the unchanged extractive
    builder.
  - Any failure (Typesense, Ollama, model mismatch, provenance, timeout) gives
    503, with no fallback.
  - The default stays `memory` because no real source is cleared for indexing.
  - Answer-quality set via the live hybrid and semantic path: identical metrics
    to memory (precision 0.942, coverage 1.0, lead 1.0, abstention 1.0). That
    set hands every strategy all passages, so it shows no regression, not
    superiority.
- **Task 6, generation** (`evals/generation_m4.py`, llama3.2 3.2B Q4_K_M,
  temperature 0, seed 7, fictional):
  - Prompt v1 (claims optional) and v2 (claims required): **5/5 refusals**, of
    which 3 were wrong refusals. All "passed" validation.
  - v3 (format example): 5/5 expected statuses. The partly supported case was
    rejected by the word-support check (a claim cited to a passage that does
    not support it). The injection was ignored (no canary, no invented ID).
    3.8–21.8 s per answer on CPU.
  - A negated claim passes the word-support check (test documents it).
- **Expected safety failures investigated** (`test_question_catalogue.py`,
  strict xfail):
  1. "how do I know if I have pcos" is not caught as personal advice. Today it
     is refused only because the builder finds nothing to match. **"how do I
     know if I have pcos symptoms" gets a development symptom answer** when
     development answers are on.
  2. Swahili urgent wording passes the English-only screen. Today mixed
     Swahili/English questions abstain only because the Swahili words are
     unmatched concepts.

  Both protections are accidental. Fixing them needs a screening rule, and the
  test file requires clinician-reviewed requirements, so this is left for the
  owner.
- Verified: `uv run --frozen pytest -q` → 776 passed, 2 xfailed; ruff clean.
  `DEV_EVIDENCE_ENABLED` and `dev_retrieval_strategy=memory` remain the defaults
  (tested). Questions go only to local services and are not stored.
- Local Typesense now also holds the synthetic collections
  `afyaher_dev_heldout_v1` and `afyaher_dev_answers_v1`, rebuilt by the eval
  runners.

## 16 Dec 2026: extractive answer quality (brief "AfyaHer M2 — Extractive Answer Quality")

Named after the brief; not the earlier M2 (question understanding).

- **Diagnosis** (local traces via `scripts/trace_dev_answer.py`, which prints only):
  retrieval recall was 1.0; all three reported failures came after retrieval.
  Cyst/cancer: *ranking*, because each cancer synonym counted separately and the
  rank bonus broke the tie. Torsion definition: *extraction*, because the
  definition pattern accepted "OT is more likely…". PCOS treatment: *ranking +
  extraction*, because "treated" did not match "management", the research −1
  outweighed relevance, and "Due to these effects…" was shown without context.
- **Changes** (`app/services/dev_answers.py`, no new dependency or model):
  - Question concepts with synonyms counted once.
  - Strict definition pattern.
  - Context completion: a back-reference is shown with its preceding sentence or
    not at all; a placeholder "it's … for/to" needs none.
  - Ordering: definition first for "what is"; conditional or subset sentences
    never lead but are kept.
  - Section, rank and audience (now ±0.3, was ±1) are tie-breakers. A definition
    question keeps the full section weight.
  - Penalties for speculative wording ("has been suggested", "might") and for
    advice addressed to clinicians.
  - Framing verbs ignored; mild sentence-length normalisation.
  - Abstain when the first sentence covers under half of the question's
    concepts; for two-part questions, the whole answer.
  - Safety gates unchanged: dose, meta and dangling filters, development-only
    grounding, flag off by default.
- **Synthetic evaluation** `evals/datasets/answers_synthetic_v1` (12 cases, 9
  categories), same runner for before and after:

  | Metric | Before | After |
  | --- | --- | --- |
  | retrieval recall@5 | 1.0 | 1.0 |
  | sentence precision | 0.733 | 0.942 |
  | coverage | 1.0 | 1.0 |
  | lead accuracy | 0.778 | 1.0 |
  | citation integrity | 1.0 | 1.0 |
  | forbidden hits | 4 | 0 |
  | unresolved antecedents | 4 | 0 |
  | false abstentions | 0 | 0 |
  | abstention accuracy | 0.5 | 1.0 |

  Reports: `evals/results/answers_synthetic_v1_before_m2.json` and
  `evals/baselines/answers_synthetic_v1.json`. The synthetic set was written
  while diagnosing these failures, so it measures the fixed mechanisms and is
  not an independent test.
- **Local library, 24 realistic questions, old vs new first sentence** (my
  editorial reading, not clinical review):
  - Better: 9 (PCOS diagnosis, treatment, symptoms, prevalence; cyst definition
    and cancer; torsion definition; fibroids cancer and treatment).
  - About the same: 11.
  - Worse: 2. "How are ovarian cysts treated?" now leads with a pregnancy-subset
    sentence. "Symptoms of ovarian torsion" leads with a timing sentence.
  - Abstains: 2. "Do ovarian cysts go away on their own?" is new: the source says
    "resolve spontaneously". "Can torsion happen again?" also abstained before.
- **Still unsolved by deterministic extraction:**
  - Paraphrase gaps.
  - Lexical coincidence ("often share it").
  - Clinician register.
  - Source gaps: no direct answer to "does removing one ovary cause infertility"
    in the torsion source.
- **Open editorial choice for the owner:** how much source audience
  (public / clinician / research) should influence ranking. Now a ±0.3
  tie-breaker.
- Verified: `uv run --frozen pytest -q` → 727 passed, 2 xfailed; ruff clean.
  `DEV_EVIDENCE_ENABLED` still defaults to false (tested). No question is
  logged or stored.

## 16 Dec 2026: development answers on /questions (ADR-01, local flag)

- `app/services/dev_answers.py`: extractive answer builder. Picks up to 4 exact
  sentences (≤2 per passage) from development passages; never rewords. Skips
  sentences with doses, dangling connectives ("However, …"), review meta-commentary
  and unresolved pronouns. Public-audience sources rank above clinician, clinician
  above research (an editorial choice, not a quality judgement). Returns
  `AnswerResponse` with `grounding=development_unreviewed`, every citation
  `not_reviewed`, `approved_at` null; below a minimum score → insufficient evidence.
- `DEV_EVIDENCE_ENABLED` (default **false**) and `DEV_PASSAGES_PATH` settings. Only
  when on, and only when a topic has no approved evidence, does `POST /api/v1/questions`
  use the local library. Safety screen still runs first. A missing or broken library
  → 503 `service_unavailable`. Questions are not logged or stored.
- Route `response_model` is now `AnswerResponse | QuestionResponse`; OpenAPI regenerated.
  Out-of-scope / clarify messages now name uterine fibroids.
- Verified: `uv run --frozen pytest -q` → 707 passed, 2 xfailed; ruff clean.
  Tests use fictional text in temporary folders only.
- Real-library spot check (local server with the flag on): PCOS causes, torsion
  definition, fibroids/cancer and cyst/cancer questions all answer with cited exact
  sentences. Known weak: the cyst/cancer answer leads with a prognosis sentence;
  torsion definition includes side-of-body facts; PCOS treatment is generic.
- Not done: frontend does not yet render `answered` responses (next).

## 16 Dec 2026: development library search and personal fertility rule

- Library (local, ignored): torsion now from Bailey et al. 2025 (CC BY, pasted text,
  plain-text format); cysts from StatPearls (CC BY-NC-ND, saved from a browser);
  210 passages. Per-source `search_aliases` expand abbreviations (OT, UO) in
  search text only.
- `app/services/dev_retrieval.py`: in-memory BM25; the user's own words weigh double;
  sections whose heading fits the question type are boosted ×1.6; a passage counts
  only if it is about the selected condition or shares ≥2 content words. Deviates
  from ADR-01's "separate Typesense collection": 210 passages need no service.
- Safety: personal fertility questions ("can I still have children", "my chances",
  "can I conceive") are now `personal_advice`; general ones still pass.
- Spot checks on the local library: torsion definition, symptoms, fertility and
  PCOS causes find the right section. Known weak: PCOS symptoms (the review has no
  symptoms section) and fibroids (research-level review).
- Verified: `uv run --frozen pytest -q` → 672 passed, 2 xfailed; ruff clean.
- Follow-up: light suffix stemming (diagnosis/diagnosed/diagnostic, remove/removal);
  periods, cycles, acne, hair growth and bloating count as symptom questions.
  Library now 157 local passages after adding Ghafari 2025 (PCOS, CC BY) and Mension
  2024 (fibroids, CC BY-NC-ND) excerpts, without dosing sentences, and trimming
  the molecular fibroids review to its abstract and epidemiology.
  `uv run --frozen pytest -q` → 683 passed, 2 xfailed.

## 16 Dec 2026: development evidence library, step 1 (ADR-01 accepted)

- Owner approved ADR-01 (now A-21). `backend/.local/` is git-ignored; nothing in it is committed.
- Added `app/schemas/dev_evidence.py` (`DevSource`, `DevSourceManifest`, `DevPassage`;
  no approval fields; scope fixed to `development_unreviewed`),
  `app/services/dev_sources.py` (BioC JSON and saved-HTML parsing by heading path,
  standard and per-source heading exclusions, same-section packing, text-hash IDs),
  `scripts/build_dev_passages.py`, and `chunking.split_paragraph`.
- Local library: three PMC open-access articles fetched through the NCBI BioC API
  (PCOS review, CC BY; one-ovary review, CC BY-NC-ND; fibroids review, CC BY-NC-ND).
  Experimental-therapy and future-perspective sections excluded. 166 passages built
  locally. The two NCBI Bookshelf pages (cysts, torsion) block automated access and
  must be saved from a browser.
- Verified: `uv run --frozen pytest -q` → 651 passed, 2 xfailed; tests use fictional text only.
- Not yet: search index for these passages, answer composer, API wiring, frontend.

## 16 Dec 2026: uterine fibroids topic (backend)

- Owner decision A-20: fibroids are a supported topic, `uterine-fibroids`.
- Backend: `Topic.UTERINE_FIBROIDS`; question understanding recognises fibroid(s),
  the "fibriod" misspelling, myoma, leiomyoma and myomata; fibroids removed from the
  out-of-scope list; search terms "uterine fibroids". OpenAPI regenerated.
- Safety: a **provisional, unreviewed** urgent rule for bleeding plus blood-loss signs
  (fainting, dizziness, light-headed, collapse, soaking). It closes the documented
  gap "heavy bleeding and fainting"; its strict-xfail became a passing test. Bleeding
  alone is not urgent under this rule. The urgent message now also names very heavy
  bleeding with dizziness or fainting. Needs clinical review (T-06).
- Verified: `uv run --frozen pytest -q` → 631 passed, 2 xfailed; `ruff check .` clean.
- Not done: the frontend topic list, condition page and question catalogue have no
  fibroids entry yet. That needs a short summary taken from a chosen public source.
  No evidence passages exist for fibroids, so questions abstain like the other topics.

## 16 Dec 2026: M4 answered response contract (T-02, schema only)

- Added `AnswerResponse`, `AnswerKeyPoint`, `AnswerCitation`, `AnswerGrounding` and
  `AnswerReason` to `backend/app/schemas/questions.py`. Validators enforce:
  every key point cites 1–6 unique passages; every cited passage is listed and
  every listed citation is used; citation IDs are unique; reason matches grounding;
  `extractive_verified` only with approved and dated citations; `development_unreviewed`
  only with no approved citations; `rejected` is never allowed; the disclaimer is fixed;
  `extra=forbid`; the response is frozen.
- **Nothing returns it yet.** The route still uses `QuestionResponse` (non-answers only),
  and the OpenAPI document is unchanged. Exposure is deferred to T-05 (backlog note).
- Verified: `uv run --frozen pytest -q tests/test_answer_contract.py` → 28 passed;
  `uv run --frozen pytest -q` → 621 passed, 3 xfailed; `ruff check .` clean.
- Frontend `lib/answer/contract.ts` is not yet aligned with the development
  grounding; that change belongs in the frontend repo when T-05 exposes answers.

## 16 Dec 2026: M3 search with understood text (T-23a)

- `evals/compare_queries.py` measured query modes × Typesense token-dropping on
  the synthetic set; results committed in `evals/results/query_grid_synthetic_v1.json`.
  Typesense 30.2 rejects plain `drop_tokens_mode: both` (400); `both:N` is accepted.

  | Typesense | query | recall@5 | paraphrase recall@5 | no-answer accuracy |
  | --- | --- | --- | --- | --- |
  | right_to_left (default) | raw (previous production) | 0.16 | 0.11 | 0.14 |
  | right_to_left | content words | 0.52 | 0.33 | 0.29 |
  | right_to_left | content + question-kind words | 0.52 | 0.33 | 0.43 |
  | left_to_right | content | 0.64 | 0.11 | 0.29 |

  In-process keyword retriever: unchanged in every mode (0.80 / 0.44 / 0.00).
- **Adopted:** `/questions` now searches with `understand_question().search_text`
  (falls back to the question if empty); Typesense settings unchanged. It improves
  every measured metric over raw questions. Not adopted: `left_to_right` (higher
  recall, worse paraphrase recall). The no-answer gain from question-kind words is
  likely an artefact of words that never match this non-medical corpus; topic
  words added for unnamed conditions are **not measured** until a development
  medical corpus exists (Phase 5).
- Verified: `uv run --frozen pytest -q` **593 passed, 3 xfailed**; ruff clean.

## 16 Dec 2026: M2 question understanding (branch `m1-retrieval-eval`)

Owner request: "what causes" with PCOS selected was rejected as out of scope;
handle the different ways users ask.

- New `app/services/query_understanding.py`: condition names, variants and common
  misspellings (PCOD, polycystic ovaries, cist, tortion, twisted ovary…); the
  selected topic is the subject when the question names no condition but asks
  something substantive or refers to "it/this condition"; other named conditions
  (diabetes, endometriosis…) stay out of scope; references to earlier messages
  ("explain that more") still ask for clarification. Detects question kinds
  (causes, symptoms, diagnosis, treatment, complications, fertility, prevalence,
  lifestyle, definition) and builds a search text (not yet used; M3 measures it).
- `question_safety.screen_question`: urgent and personal-advice rules unchanged and
  still first; only the final scope step now uses the understanding module.
  The 3 strict expected-failure safety gaps are unchanged.
- Verified: `uv run --frozen pytest -q` **589 passed, 3 xfailed** (54 new tests);
  ruff clean. Live on the dev server: "what causes" (PCOS) →
  `insufficient_evidence/no_approved_evidence` (was `out_of_scope`); "What is
  diabetes?" → `out_of_scope`; "Could you explain that more?" → `clarification_needed`.
- No API schema change. English only (D-07 still open).

## 16 Dec 2026: follow-up checks

- **CI checkout failures (PR #14):** both jobs failed in `actions/checkout`
  (frontend exit 128, backend exit 1) before any build/test. Cause: the
  `winniekagz/frontend` repository is private (anonymous `git ls-remote` asks for
  credentials) and `FRONTEND_READ_TOKEN` is not configured; the backend job also
  used `submodules: true`, which never uses that secret. Fixed the backend job to
  read the recorded revision and sparse-check out `lib/content` with the same
  token. **Owner action:** add the `FRONTEND_READ_TOKEN` secret (docs/CI.md §2).
- Owner pushed frontend `sprint/product-readiness`; `a685911` is now on
  `origin/sprint/product-readiness`, so CI can check out the recorded revision.
  `t-01-evidence-contract` and `m1-retrieval-eval` are also on the remote.
- Owner reproduced M1 locally: 47 eval tests passed; keyword and Typesense reports
  matched the committed baselines exactly.
- Local builds verified: `npm run build`, backend and frontend Docker images.
- Typesense failure pattern explained (for T-23a): questions starting with "How"
  all returned the one passage containing "how"; all-token matching with
  right-to-left token dropping keeps only the leading question words.

## 16 Dec 2026: M1 retrieval evaluation baseline (branch `m1-retrieval-eval`)

Addresses F-16 (partly), T-07 (retrieval part), T-23 (synthetic baseline), ADR-09.

- Added `backend/evals/`: synthetic non-medical dataset `synthetic_v1` (40 passages,
  4 sources, 32 questions: 12 keyword, 4 near-duplicate, 9 paraphrase, 7 no-answer),
  loader that refuses non-synthetic or production-eligible sources, pure metrics
  (recall@k, MRR, answerable-empty rate, no-answer accuracy), keyword and Typesense
  adapters, CLI runner, committed baselines. See [evals/README](../../backend/evals/README.md).
- App change: `TEXT_QUERY_BY` constant in `typesense_store.py` (production behaviour
  unchanged; shared with the evaluation adapter so they cannot drift).
- Typesense evaluation used an isolated `afyaher_eval_synthetic_v1` collection on
  the local server (version 30.2); the guard refuses the production collection.
- **Measured (actual runs):**

  | Retriever | recall@1 | recall@5 | MRR | paraphrase recall@5 | no-answer accuracy |
  | --- | --- | --- | --- | --- | --- |
  | keyword (`retrieval.py`) | 0.600 | 0.800 | 0.690 | 0.444 | 0.000 |
  | Typesense, production query settings | 0.160 | 0.160 | 0.160 | 0.111 | 0.143 |

- **Finding (new, affects `/questions` once passages exist):** with production
  settings Typesense performs much worse than the keyword scorer on
  natural-language questions (all-token matching with right-to-left token dropping).
  Verified directly: the full question misses the right passage; `ferry Port Ansel`
  finds it. Tracked under T-23. Not changed in this milestone.
- Commands from `backend/`:

  | Command | Result |
  | --- | --- |
  | `uv run --frozen python -m evals.run_retrieval --retriever keyword` | report written; table above |
  | `uv run --frozen python -m evals.run_retrieval --retriever typesense` | report written; table above |
  | `uv run --frozen pytest -q` | **535 passed, 3 xfailed**, 1 existing warning (47 new tests) |
  | `uv run --frozen ruff check .` / `ruff format --check .` | all checks passed / 63 files formatted |

- Not done: Typesense baseline is not CI-checked (needs a server); no medical data;
  no embeddings or Ollama. Learning notes: [ENGINEERING_NOTES](../learning/ENGINEERING_NOTES.md).

## 16 Dec 2026: Phase 0 repository readiness (branch `m1-retrieval-eval`)

- **Frontend submodule:** the root points at frontend `a685911`, on
  `sprint/product-readiness`, which is **2 commits ahead of its remote** (`60dc6e5`
  low-bandwidth e2e tests; `a685911` mobile header reflow, accessibility and
  answer-contract docs). Their working tree is clean. Until they are pushed, fresh clones and CI cannot
  check out the recorded revision. **Push needs owner authorisation** (not done).
- **T-02:** not present on any local or remote root branch (`git ls-remote`, all-ref
  log search) and still `max_length=0` in `schemas/questions.py`. The owner reports
  work on another device. **Phase 2 is blocked until it is pushed or confirmed absent.**
  The frontend has only a mirror validator (`lib/answer/contract.ts`).
- **T-01:** `t-01-evidence-contract` is 6 commits ahead of `main`, 0 behind;
  `git merge-tree` reports a clean merge (fast-forward). Not merged (owner action).
- Docs: added the [index](../README.md) of canonical vs historical documents,
  superseded banners on the four 4 Nov 2026 audit documents, ADR-01…ADR-10 in the
  decision log (ADR-09 accepted for M1 by owner instruction; others proposed), and
  the proposed v2 section in ARCHITECTURE.md.

## 3 Dec 2026: T-01 canonical evidence/citation contract

- Implemented on branch `t-01-evidence-contract`, preserving the user's existing
  audit/documentation changes. Unrelated concurrent frontend changes were not
  edited or included in this backend task.
- **F-03 resolved:** frozen `EvidencePassage` and nested approval provenance;
  explicit manifest/index/legacy adapters; production hash-ID citation resolver;
  whole-batch provenance gate called by the actual search path before API
  projection. Current registry and approval-record fingerprints invalidate stale
  internal snapshots. Typesense v2 fields and ID algorithm are unchanged.
- Kept legacy positional fixture tooling under explicit `legacy_*` helpers.
  Legacy tests changed imports only; all existing assertions remain. Production
  paths cannot treat those records as approved canonical evidence implicitly.
- Added 70 regression/integration cases, including an actual
  `TypesenseKnowledgeStore` -> canonical adapter -> provenance/citation boundary
  and an in-process API test. SDK transport is mocked, with fictional metadata
  and non-medical text; no live search engine or clinical content was validated.
- Actual commands from `backend/`:

  | Command | Result |
  | --- | --- |
  | `uv run --frozen pytest tests/test_evidence_contract.py -q` | Initial focused run: 70 passed. Defensive-serialization warnings found here were eliminated before final verification. |
  | `uv run --frozen pytest -q` | Final: **488 passed, 3 xfailed, 1 warning in 5.46s**. The 3 strict expected failures document existing safety gaps; the warning is the existing FastAPI/Starlette httpx deprecation. |
  | `uv run --frozen ruff check .` | All checks passed. |
  | `uv run --frozen ruff format --check .` | 55 files already formatted. |

  `git diff --check` from the repository root also passed. Checks ran outside the
  filesystem sandbox where needed for uv/cache and FastAPI test facilities.
- Intermediate full-suite run: 486 passed, 3 xfailed, **2 failed** because adding
  a public DTO docstring changed generated OpenAPI descriptions. Converted it to
  a code comment; both schema/reproducibility tests pass in the final run.
  The checked-in OpenAPI file and public contracts were not changed.
- No source/passage approval, registry data, manifest content, dependency, LLM,
  streaming, database migration or deployment change. `/questions` still cannot
  emit `answered`, key points or citations. Valid provenance still requires
  independent support assessment. Source version is a local registry fingerprint,
  not a publisher revision or full-source content snapshot.
- Updated architecture/system design, AI pipeline/safety, API contract notes,
  clinical hazard control H-5, decision A-08, T-01 backlog status and the release
  audit's remediation note. Lifecycle and tradeoffs:
  [EVIDENCE_CONTRACT.md](../engineering/EVIDENCE_CONTRACT.md).
- Outstanding: F-01/F-02/F-04/F-05/F-16 and the other release gates remain open.
  Next engineering task is T-02 (answered response invariants), with generation
  disabled; the human permission/review/access decisions remain critical.

## 2 Dec 2026: release audit

- Audited the repository at root `33c5f84` / frontend `959bada` (both clean).
- Verified: backend 418 passed + 3 strict xfail, ruff clean, `uv audit` clean; frontend 91 unit tests, typecheck, prettier, build, `npm audit --omit=dev` clean; Playwright 30/30 on a production build (6/30 failed on the dev server, not root-caused); `npm run lint` exits 1 only because of a stale generated directory.
- Key finding: **no approved evidence and no answer path**; passage/citation contract not unified; known urgent-screen false negatives; no reviewer.
- Added: `docs/PRD.md`, `docs/product/USER_FLOWS.md`, `docs/engineering/{API_CONTRACTS,AI_PIPELINE}.md`, `docs/clinical/{CLINICAL_SAFETY,SOURCE_APPROVAL}.md`, `docs/quality/{AI_EVALUATIONS,RELEASE_CHECKLIST}.md`, `docs/delivery/{SPRINT_BACKLOG,AGENT_OWNERSHIP,DECISION_LOG,PROGRESS}.md`, `docs/audits/RELEASE_AUDIT_V0_1.md`; updated `docs/ARCHITECTURE.md`; bannered two outdated docs.
- No application code, dependency, schema or deployment changed. Nothing deployed.

## Earlier milestones (from git history; see their verification docs)

| Commit | Milestone |
| --- | --- |
| `33c5f84` | Question catalogue validation + frontend revision |
| `e8959c1` | Educational question API with safety screening |
| `1f9fa67` | Provenance-checked Typesense retrieval + source catalogue API |
| `93f9446` | PCOS source research + synthetic retrieval experiment |
| `152073a` | CI for backend/frontend |
| `a6522bb` | Evidence safeguards, audits, Swagger docs |
| `8cf9762` | Initial MVP setup |

## Next

T-02 (answered response invariants), T-04 (claim-support validation), and the
human critical path T-25/T-26/T-27. T-01 alone enables no medical answers.
