# Local AI setup (Ollama)

Private development only. Ollama runs on your own machine, so question text never
leaves it; the backend refuses any non-loopback Ollama address (ADR-02).

AfyaHer uses two local models:

| Role | Setting | Default | Used for |
| --- | --- | --- | --- |
| Embeddings | `EMBEDDING_MODEL` | `nomic-embed-text` | meaning-based (semantic/hybrid) search in the development Typesense collection |
| Query rewriting | `REWRITE_MODEL` | `llama3.2` | turning everyday questions into search terms (A-29) |

No model writes text that users see. Answers remain exact, cited source quotes.

## 1. Install and start Ollama (Linux)

Check the current instructions at <https://ollama.com/download>. On Linux the
documented installer is:

```bash
curl -fsSL https://ollama.com/install.sh | sh
systemctl status ollama          # the installer runs it as a service
ollama --version
```

## 2. Download the models

```bash
ollama pull nomic-embed-text     # ~270 MB
ollama pull llama3.2             # 3B, ~2 GB; fits most laptops
# Optional, stronger rewriting if you have 16 GB RAM or more:
ollama pull qwen2.5:7b-instruct  # ~4.7 GB
ollama list
```

## 3. Check everything in one command

```bash
cd backend
uv run python -m scripts.check_local_ai
```

It reports Ollama, both models, one timed rewrite of a synthetic question,
Typesense, the private library and the development collection, and prints the
command for anything missing. It changes nothing.

## 4. Build meaning-based search (optional, needs Typesense)

```bash
docker compose --env-file backend/.env up -d typesense
cd backend
uv run --frozen python -m scripts.build_dev_passages
uv run --frozen python -m scripts.index_dev_passages      # keyword + embeddings
```

## 5. Measure before switching anything on

```bash
uv run python -m evals.run_lay_questions                                # rules only
uv run python -m evals.run_lay_questions --rewriter ollama              # + llama3.2
uv run python -m evals.run_lay_questions --rewriter ollama --rewrite-model qwen2.5:7b-instruct
uv run python -m evals.run_lay_questions --strategy typesense_hybrid    # meaning search
uv run python -m evals.run_lay_questions --strategy typesense_hybrid --rewriter ollama
```

Switch a setting on in `backend/.env` only if the run improves `chat_answer_rate`
without raising `off_target_rate`, and if `latency_ms.p95` fits the channel:
WhatsApp needs the whole reply within about 15 seconds.

```bash
QUERY_REWRITER=ollama
REWRITE_MODEL=llama3.2
DEV_RETRIEVAL_STRATEGY=typesense_hybrid
```

## Notes

- The first call after starting Ollama loads the model and is slow. Later calls
  are faster.
- If Ollama is down or slow, the rewriter times out (`REWRITE_TIMEOUT_SECONDS`,
  default 6) and the rule-based path answers as before.
- Semantic and hybrid search fail closed: if Ollama is down, the answer is
  "unavailable", never a weaker fallback (A-03).
