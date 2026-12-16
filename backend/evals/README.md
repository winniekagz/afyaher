# AfyaHer evaluations

Offline measurement of AfyaHer components. Not part of the API and not copied into
the backend image (the Dockerfile copies `app/` and approved data only).

## Retrieval (M1)

Run from `backend/`:

```bash
uv run python -m evals.run_retrieval --retriever keyword     # deterministic, no services
uv run python -m evals.run_retrieval --retriever typesense   # needs local Typesense (Compose)
```

Each run prints a metrics table and writes a JSON report to `evals/baselines/`
(or `--output`). Reports hold passage IDs and ranks only, never question text.

| Metric | Meaning |
| --- | --- |
| `recall@k` | Share of a question's relevant passages found in the first k results |
| `mrr` | Mean of 1/rank of the first relevant result (0 if none) |
| `answerable_empty_rate` | Answerable questions for which nothing came back |
| `no_answer_accuracy` | Unanswerable questions for which nothing came back (the safe result) |

### Dataset `synthetic_v1`

Fictional and non-medical (an invented island). 40 passages in four sources,
32 questions:

- `keyword`: the question reuses the passage's words.
- `near_duplicate`: the right passage must be picked from several similar ones
  (opening hours of four places).
- `paraphrase`: different wording ("boat" for "ferry").
- `no_answer`: nothing in the corpus answers the question.

Every source must be a `development_only` synthetic fixture; the loader refuses
anything else, so evaluation data can never satisfy the production evidence policy.
The `pcos` topic label is a routing label only.

### Baselines and CI

- `baselines/retrieval_keyword_synthetic_v1.json` is compared exactly in
  `tests/test_eval_retrieval.py`. If you change retrieval or the dataset on purpose,
  regenerate it with the keyword command above and commit the new report with an
  explanation.
- `baselines/retrieval_typesense_synthetic_v1.json` needs a running server, so CI
  does not check it. The runner rebuilds only a collection named
  `afyaher_eval_<name>` and refuses the configured production collection. The
  evaluation collection has no approval fields.

## Query and setting comparison (T-23a)

```bash
uv run python -m evals.compare_queries   # needs local Typesense
```

Compares raw questions with cleaned search text and three Typesense
token-dropping modes; writes `results/query_grid_synthetic_v1.json`.

## Adding a dataset

Copy the layout of `datasets/synthetic_v1/` (`registry.json`, `passages/*.json`,
`queries.json`). Keep it synthetic until a clinician-reviewed medical set exists;
a medical golden set needs clinical sign-off before its results are quoted.

## Answer quality (development answers, ADR-01)

```bash
uv run python -m evals.run_answers      # writes baselines/answers_synthetic_v1.json
```

Runs screen → understand → search → compose exactly as the API does, on
`datasets/answers_synthetic_v1/` (an invented harbour of lanterns; topic names are
routing labels only). The loader refuses any source that is not `synthetic-*`,
on a `.invalid` URL and licensed `Synthetic fixture`, so real or development
sources cannot enter it. Reports contain the selected sentences, which are
fictional.

Cases cover definition, causes, management overview, comparison, multiple
passages, irrelevant secondary facts, alarming-but-conditional statements,
missing antecedents and insufficient evidence.

| Metric (automatic) | Meaning |
| --- | --- |
| `retrieval_recall@5` | Relevant passages (source + section) in the first 5 results |
| `sentence_precision` | Selected sentences matching a `supports` phrase / selected |
| `coverage` | `required` phrases found in the answer / required |
| `lead_accuracy` | First key point contains the case's `lead` phrase |
| `citation_integrity` | Key points that are verbatim spans of their cited passage |
| `forbidden_hits` | `forbidden` phrases that appeared (irrelevant or unsafe) |
| `unresolved_antecedents` | Key points whose first sentence leans on missing context |
| `false_abstentions` / `abstention_accuracy` | Answerable cases refused / unanswerable cases refused |

**Human editorial assessment (not automatic):** tone and alarm level for a lay
reader, readability, whether qualifications and risks are kept in context, and
completeness. Record these by reading the `points` in the report; do not infer
them from the numbers.

`tests/test_eval_answers.py` compares the report exactly with the baseline and
asserts the safety invariants (citation integrity 1.0, no forbidden phrases, no
unresolved antecedents, every unanswerable case refused, risk kept but not
leading). `results/answers_synthetic_v1_before_m2.json` is the report from the
builder before the answer-quality changes.
