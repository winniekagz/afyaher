"""Check the local AI setup and say what to do next. Changes nothing.

    cd backend && uv run python -m scripts.check_local_ai

Checks Ollama (loopback only), the embedding and rewrite models, one timed
rewrite of a fixed synthetic question, Typesense, the private library and the
development search collection. Never prints keys or source text.
"""

import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from app.core.config import Settings
from app.schemas.educational import Topic
from app.services.query_rewriter import LOOPBACK_HOSTS, OllamaRewriter

OK, NO = "OK  ", "TODO"


def _get(url: str, headers: dict[str, str] | None = None, timeout: float = 3.0):
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def _installed(names: set[str], model: str) -> bool:
    return (model if ":" in model else model + ":latest") in names


def main() -> int:
    settings = Settings()
    problems = 0

    def report(good: bool, message: str, fix: str = "") -> None:
        nonlocal problems
        problems += not good
        print(
            f"[{OK if good else NO}] {message}"
            + ("" if good else f"\n         -> {fix}")
        )

    base = settings.ollama_base_url.rstrip("/")
    loopback = urlparse(base).hostname in LOOPBACK_HOSTS
    report(
        loopback,
        f"Ollama address is on this machine ({base})",
        "Set OLLAMA_BASE_URL=http://127.0.0.1:11434 in backend/.env",
    )
    names: set[str] = set()
    try:
        tags = _get(base + "/api/tags")
        names = {
            m.get("name", "") for m in tags.get("models", []) if isinstance(m, dict)
        }
        report(True, f"Ollama is running ({len(names)} models installed)")
    except (urllib.error.URLError, OSError, ValueError):
        report(
            False,
            "Ollama is not reachable",
            "Start it: systemctl start ollama (or: ollama serve). Not installed? "
            "See docs/engineering/LOCAL_AI_SETUP.md",
        )
    if names:
        for role, model in (
            ("embedding", settings.embedding_model),
            ("rewrite", settings.rewrite_model),
        ):
            report(
                _installed(names, model),
                f"{role} model '{model}' installed",
                f"ollama pull {model}",
            )
        if _installed(names, settings.rewrite_model) and loopback:
            rewriter = OllamaRewriter(base, settings.rewrite_model, timeout=60)
            started = time.perf_counter()
            result = rewriter.rewrite("What is PCOS?", Topic.PCOS)
            seconds = time.perf_counter() - started
            report(
                result is not None,
                f"rewrite model answers in the expected format ({seconds:.1f}s, "
                "first call includes loading)",
                "Try a larger instruct model, e.g. ollama pull qwen2.5:7b-instruct, "
                "and set REWRITE_MODEL",
            )
    report(
        settings.query_rewriter == "ollama",
        f"QUERY_REWRITER={settings.query_rewriter}",
        "Leave off until evals.run_lay_questions --rewriter ollama shows a gain; "
        "then set QUERY_REWRITER=ollama in backend/.env",
    )

    report(
        settings.dev_passages_path.exists(),
        "private development library built",
        "uv run --frozen python -m scripts.build_dev_passages",
    )
    key = settings.typesense_api_key.strip()
    ts = f"{settings.typesense_protocol}://{settings.typesense_host}:{settings.typesense_port}"
    report(
        bool(key),
        "TYPESENSE_API_KEY is set (value not shown)",
        "See docs/TYPESENSE_SETUP.md",
    )
    try:
        healthy = _get(ts + "/health").get("ok") is True
        report(
            healthy,
            f"Typesense is running ({ts})",
            "docker compose --env-file backend/.env up -d typesense",
        )
    except (urllib.error.URLError, OSError, ValueError):
        healthy = False
        report(
            False,
            f"Typesense is not reachable ({ts})",
            "docker compose --env-file backend/.env up -d typesense",
        )
    if healthy and key:
        try:
            collection = _get(
                f"{ts}/collections/{settings.dev_typesense_collection}",
                {"X-TYPESENSE-API-KEY": key},
            )
            has_vectors = any(
                f.get("type") == "float[]" for f in collection.get("fields", [])
            )
            report(
                True,
                f"development collection '{settings.dev_typesense_collection}' "
                f"has {collection.get('num_documents', 0)} passages",
            )
            report(
                has_vectors,
                "development collection has embeddings (meaning search)",
                "uv run --frozen python -m scripts.index_dev_passages",
            )
        except (urllib.error.URLError, OSError, ValueError):
            report(
                False,
                "development search collection is missing",
                "uv run --frozen python -m scripts.index_dev_passages",
            )

    print()
    print(
        "All set." if not problems else f"{problems} step(s) to do, in the order shown."
    )
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
