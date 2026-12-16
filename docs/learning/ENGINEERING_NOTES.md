# Engineering learning notes

One short entry per milestone: the problem, how the solution works, one trade-off,
how to run it yourself and one exercise. Newest first.

## M4: the answered-response contract (16 Dec 2026)

**Problem.** The API could only say "no answer". An answer needs a shape that makes
uncited or wrongly labelled claims impossible to send, whatever produces it later.

**How it works.** `AnswerResponse` in `app/schemas/questions.py` is a Pydantic
model with a `model_validator` that cross-checks fields: key-point citation IDs ⊆
listed citations ⊆ used IDs, reason ↔ grounding, and review status ↔ grounding.
An invalid answer raises `ValidationError` and never reaches a user.

**Trade-off.** The schema checks *structure*, not truth: a key point can cite a
real passage that does not support it. Claim-to-evidence checking is T-04.

**Run it.** `cd backend && uv run --frozen pytest -q tests/test_answer_contract.py`

**Exercise.** Add a mutation to `MUTATIONS` that makes `short_answer` longer than
`MAX_ANSWER_CHARS` and confirm that it is rejected.

## M2–M3: understanding questions and searching with them (16 Dec 2026)

**Problem.** "what causes" with PCOS selected was rejected because the screen only
looked for a condition name in the text, and Typesense searched with the raw
question, keeping only "how"/"what" after dropping words.

**How it works.** `app/services/query_understanding.py` normalises the text, then:
(1) finds condition names, variants and misspellings; (2) if none, uses the
selected topic when the question asks something substantive or says "it/this
condition", keeps other conditions out of scope, and asks for clarification on
references to earlier messages; (3) detects question kinds; (4) builds a search
text from content words + condition words (if unnamed) + question-kind words.
Urgent and personal-advice rules still run first in `question_safety.py`.

**Measured.** Same Typesense settings, cleaned query: recall@5 0.16 → 0.52,
paraphrase 0.11 → 0.33, no-answer 0.14 → 0.43 (synthetic set).

**Trade-off.** Hand-written rules are transparent, fast and testable, but brittle:
every new phrasing ("what brings it on?") needs a rule. A model could generalise,
but it can also mis-route a question, so rules first and a model only later behind
the same tests (Phase 9).

**Run it yourself.** `uv run pytest tests/test_query_understanding.py -q`;
`uv run python -m evals.compare_queries` (Typesense running).

**Exercise.** Find a way of asking about causes that the rules miss (try "what
brings it on?"). Add it as a failing test first, then the smallest pattern change
that passes, and check no other test breaks.

## M1: retrieval evaluation baseline (16 Dec 2026)

**Problem.** "Is search good enough?" had no answer. Without a fixed question set
and metrics, every later change (embeddings, hybrid search, query rewriting, a
local model) would be judged by impression.

**How it works.**
1. `evals/datasets/synthetic_v1/` holds an invented corpus plus questions labelled
   with the passage IDs that answer them, or with none for unanswerable questions.
2. `evals/dataset.py` loads it with the same Pydantic models production uses and
   refuses any source that is not a development-only synthetic fixture.
3. `evals/retrievers.py` runs two retrievers: the in-process keyword retriever and
   real Typesense, using production's query field (`TEXT_QUERY_BY`) against an
   isolated `afyaher_eval_*` collection.
4. `evals/metrics.py` turns rankings into recall@k, MRR and no-answer accuracy.
5. The keyword report is committed and compared exactly in CI (a regression gate).

**What the numbers said (actual run, 16 Dec 2026).**

| Retriever | recall@5 (answerable) | MRR | paraphrase recall@5 | no-answer accuracy |
| --- | --- | --- | --- | --- |
| In-process keyword | 0.800 | 0.690 | 0.444 | 0.000 |
| Typesense (production query settings) | 0.160 | 0.160 | 0.111 | 0.143 |

- Keyword overlap works when the question reuses the passage's words and fails on
  paraphrases: this is the gap semantic search is meant to close (Phase 7).
- Neither retriever ever "abstains" reliably: retrieval returns something for most
  unanswerable questions. Abstention must therefore come from a sufficiency step
  (T-03), not from the search engine.
- Typesense matches every word of a question by default and, failing that, drops
  words from the **end**. In natural questions the important words are often at
  the end ("…for Port Ansel?"), so production settings perform worse than a
  50-line keyword scorer. Searching `ferry Port Ansel` finds the right passage.

**Trade-off.** Synthetic, non-medical data lets us measure now and share results
safely, but it does not predict medical retrieval quality: vocabulary, passage
length and question style differ. It is a regression and comparison harness, not
evidence that real retrieval is good.

**Run it yourself** (from `backend/`):

```bash
uv run python -m evals.run_retrieval --retriever keyword
uv run python -m evals.run_retrieval --retriever typesense --output /tmp/ts.json
uv run pytest tests/test_eval_metrics.py tests/test_eval_dataset.py tests/test_eval_retrieval.py -q
```

**Exercise.** In `evals/retrievers.py`, add `"drop_tokens_mode": "both"` (or try
`"left_to_right"`) to the Typesense search parameters, rerun the Typesense command
with `--output /tmp/ts2.json`, and compare it with the committed baseline. Which
query kinds improve, and does no-answer accuracy get worse? Explain why in two
sentences. (Do not commit the change; production settings change only with a
measured before/after.)
