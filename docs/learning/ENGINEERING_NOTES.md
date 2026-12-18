# Engineering learning notes

One short entry per milestone: the problem, how the solution works, one trade-off,
how to run it yourself and one exercise. Newest first.

## M3: embeddings, semantic and hybrid retrieval (16 Dec 2026)

**Problem.** Keyword search finds "cutting away infected branches" only if the
question says "cut" or "branches". People ask "what do growers chop off?".

**Embeddings.** An embedding model turns a text into a list of numbers, a
*vector*, so that texts with similar meaning point in similar directions.
`nomic-embed-text` (137M parameters, digest `0a109f422b47…`) always returns
**768** numbers: that is its *dimension*, fixed by the model, not by the text.
A one-word query and a 300-word passage both become 768 numbers.

**Cosine similarity.** It compares the *direction* of two vectors:
cos = (a·b) / (|a|·|b|), from −1 to 1. Measured here: "Cutting away infected
branches removes spores" vs "Pruning diseased limbs stops the blight" = **0.74**
with no shared words; vs "The mill grinds flour" = **0.53**. Note the unrelated
pair is not near 0. Scores are only meaningful *relative to each other*, so
there is no universal "relevant" threshold. Typesense reports *cosine distance*
= 1 − similarity (smaller is closer).

**Document indexing vs query embedding.** Documents are embedded once, at
indexing time (`scripts/index_dev_passages.py`): 29 passages took 4.7 s on this
CPU. Each question is embedded at search time: ~117 ms here, which is almost
all of semantic search latency. Both sides must use the *same model build* and
the *same preprocessing*. nomic also expects task prefixes ("search_document: "
/ "search_query: "). `embeddings.py` applies them in one place, and the index
stores model, digest and dimensions in Typesense collection metadata.
`check_embedding` refuses a query vector from any other build. Vectors from
different models are not comparable: it would be like comparing GPS
coordinates with postcodes.

**Three ways to search the same collection.**
- *keyword*: Typesense text match. Precise, fast (~5 ms), but by default it
  wants every query word, so it returned only 1.9 results on average and
  missed paraphrases.
- *semantic*: nearest neighbours of the query vector. Finds paraphrases, but
  always returns k results, however unrelated.
- *hybrid*: Typesense runs both and merges the two rankings by *rank fusion*.
  `alpha` weights the vector side; we fixed 0.5 in advance and did not tune it
  on the test set.

**Results on the held-out set** (27 answerable + 5 unsupported fictional
questions, written before any strategy was run):

| | recall@5 | MRR | top-1 wrong | p50 latency |
|---|---|---|---|---|
| in-memory BM25 (baseline) | 0.71 | 0.63 | 0.48 | 0.2 ms |
| Typesense keyword | 0.66 | 0.64 | 0.30 | 5 ms |
| Typesense semantic | 0.83 | 0.71 | 0.44 | 128 ms |
| Typesense hybrid | 0.87 | 0.81 | 0.30 | 128 ms |

Hybrid was best here, not by assumption. With 27 questions, one question moves
recall by about 0.04, so small gaps are not meaningful. **No strategy refused an
unsupported question**: retrieval always returns something, so "there is no
answer" must be decided *after* retrieval (the answer builder's coverage
check), never by the search engine.

**Ranking vs reranking, again.** Hybrid is still first-stage retrieval: two
cheap scorers merged. A reranker would read question and passage together; we
have none.

**Generation (M4 preparation).** `evals/generation_m4.py` asks `llama3.2` for
JSON constrained by a schema, then checks it in layers: schema → known citation
IDs → word support → injection canary. Lessons from the actual runs:
- With the first two prompts the model refused **every** question, including
  one the evidence answered plainly. Refusing is "safe", so the validators
  passed it. Always compare against the *expected* outcome, not just "passed
  checks".
- With a format example it answered correctly, refused correctly, ignored an
  injected instruction, and once cited a passage for a claim it did not
  support. The word-support check caught that one.
- A *negated* claim ("lanterns do **not** flicker when salt builds up") passes
  the word-support check (see `tests/test_generation_m4.py`). Citation-ID
  validity and word overlap prove traceability, not truth. An LLM judge would
  share the same blind spots.

**Run it.**
```bash
cd backend
uv run --frozen python -m evals.run_retrieval_heldout          # needs Typesense + Ollama
uv run --frozen python -m evals.run_retrieval_heldout --strategies memory
uv run --frozen python -m evals.generation_m4                  # needs Ollama + llama3.2
```

**Exercise.** In `evals/results/retrieval_heldout_v1.json`, find `c-rid`
("How do you get rid of an ovarian cyst that stays?"), which every strategy
misses. Read the passage it should find. Which words would an embedding need to
connect, and why might "warm knife" and "lifted out" be far from "get rid of"?

## Answer quality: from "finds the right passage" to "says the right thing" (16 Dec 2026)

**Problem.** Development answers were accurate quotes but poor answers: "Can an
ovarian cyst be cancer?" opened with "the prognosis is usually poor"; "What is
ovarian torsion?" included "OT is more likely to occur on the right."

**Passage retrieval vs answer extraction.** Retrieval (`dev_retrieval.py`) picks
*passages*: chunks of a few paragraphs, ranked by BM25 word overlap. Extraction
(`dev_answers.py`) picks *sentences* inside those passages and orders them. The
traces showed retrieval recall of 1.0 on every case: the right passages were
always there. Every failure was in extraction, ranking or ordering. A relevant
passage can still yield a poor answer because it contains many sentences, and
the one that shares the most words with the question is often not the one that
answers it.

**Ranking vs reranking.** *Ranking* here is a hand-written score: one number per
sentence from visible parts (question concepts matched, answer shape, section,
audience...). *Reranking* usually means a second, learned model (a cross-encoder)
that reads question and sentence together and re-scores the top candidates. It
understands meaning, not just shared words. We did not add one: it is a new
dependency and model, which this milestone excluded.

**How it works now.** `trace_sentences` scores every sentence and records why;
`_select` picks and orders. The fixes, each aimed at a traced mechanism:
- *Concepts, not words*: "cancer" and its synonyms (benign, malignant) count once,
  so "malignant ... cancer" no longer beats "most cysts are benign".
- *Strict definition pattern*: "X is defined as / is a / are growths", but not
  "X is more likely / is unknown / is suspected".
- *Context completion*: a sentence that leans on the previous one ("..., this is
  considered an emergency") is shown together with it, or not at all.
- *Ordering*: a definition leads a "what is" answer; a conditional or subset
  sentence ("If a cyst is suspected to be malignant...") is kept but never first.
- *Passage signals as tie-breakers*: section, rank and audience (±0.3) no longer
  outweigh what the sentence itself says.
- *Abstain on partial matches*: the first sentence must cover at least half of
  the question's concepts (the whole answer, for two-part questions).

**How coverage is measured.** Each synthetic case lists `required` phrases (facts
that must appear) and `supports` phrases (sentences that count as answering).
Coverage = required found / required. Sentence precision = selected sentences that
match a `supports` phrase / selected. Citation integrity = each key point is a
verbatim span of the passage it cites. These are automatic. Whether an answer is
calm, readable, complete for a lay reader or appropriately alarming are
*editorial* judgements, recorded by a person, not computed.

**What deterministic extraction cannot solve.**
- *Meaning vs words*: "Lanterns ... often share it" matches "how common" through
  the word "often" but is about causes.
- *Paraphrase*: "Do cysts go away on their own?" abstains because the source says
  "resolve spontaneously".
- *Register*: it can only quote, so clinician-level wording stays clinician-level.
- *Source gaps*: "Does removing one ovary cause infertility?" has no sentence that
  answers it directly in the torsion source; no ranking can fix that.
- *Tuning drift*: every weight is a judgement fitted to a small sample; a change
  that helps one question can hurt another (see the 24-question comparison in
  PROGRESS).

**Trade-off.** Hand-written rules are transparent and testable: every decision
can be traced and every rule has a test. But they generalise only as far as the
patterns they encode.

**Run it.**
```bash
cd backend
uv run --frozen python -m evals.run_answers --output /tmp/answers.json   # synthetic metrics
uv run --frozen python -m scripts.trace_dev_answer pcos "How is PCOS treated?"  # local library, prints only
```

**Exercise.** In `trace_dev_answer` output for "What are the symptoms of ovarian
torsion?", find why the lead sentence is about timing rather than symptoms. Which
score part would you change, and which synthetic case would you add first to show
the change helps?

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
