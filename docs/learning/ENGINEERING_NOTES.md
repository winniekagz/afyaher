# Engineering learning notes

One short entry per milestone: the problem, how the solution works, one trade-off,
how to run it yourself and one exercise. Newest first.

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
