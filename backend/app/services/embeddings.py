"""Local Ollama embedding client (ADR-02, development only). No LangChain.

An embedding model maps text to a fixed-length vector of floats so that texts
with similar meaning get vectors pointing in similar directions. Documents and
queries must be embedded by the SAME model, with the SAME preprocessing, or
their vectors are not comparable. ``EmbeddingInfo`` records which model (and
which exact build, by digest) produced an index so a mismatch can be refused.

Some models are trained with task prefixes. nomic-embed-text expects
"search_document: " before indexed text and "search_query: " before queries;
leaving them out measurably changes results, so they are applied here, in one
place, for both sides.

Only loopback hosts are accepted: question text never leaves the machine.
"""

import json
import math
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

# (document prefix, query prefix) per model family.
TASK_PREFIXES = {"nomic-embed-text": ("search_document: ", "search_query: ")}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_BATCH = 64


class EmbeddingUnavailable(RuntimeError):
    """Ollama is unreachable, misconfigured, or returned an unusable response."""


@dataclass(frozen=True)
class EmbeddingInfo:
    model: str
    digest: str
    dimensions: int


def preprocess(text: str) -> str:
    """The same normalisation for documents and queries: collapse whitespace."""
    return " ".join(text.split())


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout: float = 10.0) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in (
            LOOPBACK_HOSTS
        ):
            raise EmbeddingUnavailable("Ollama must run on this machine (loopback)")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        family = model.split(":", 1)[0]
        self.document_prefix, self.query_prefix = TASK_PREFIXES.get(family, ("", ""))

    def _request(self, path: str, payload: dict | None = None) -> dict:
        request = urllib.request.Request(
            self.base_url + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="GET" if payload is None else "POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            # The message never includes the submitted text.
            raise EmbeddingUnavailable("Ollama request failed") from error
        if not isinstance(data, dict):
            raise EmbeddingUnavailable("Malformed Ollama response")
        return data

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), MAX_BATCH):
            batch = texts[start : start + MAX_BATCH]
            data = self._request("/api/embed", {"model": self.model, "input": batch})
            got = data.get("embeddings")
            if not isinstance(got, list) or len(got) != len(batch):
                raise EmbeddingUnavailable("Malformed Ollama embeddings")
            vectors.extend(got)
        if not vectors:
            return []
        dimensions = len(vectors[0])
        for vector in vectors:
            if (
                not isinstance(vector, list)
                or len(vector) != dimensions
                or dimensions == 0
                or not all(
                    isinstance(v, int | float) and math.isfinite(v) for v in vector
                )
            ):
                raise EmbeddingUnavailable("Malformed Ollama embeddings")
        return [[float(v) for v in vector] for vector in vectors]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([self.document_prefix + preprocess(t) for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self.query_prefix + preprocess(text)])[0]

    def info(self) -> EmbeddingInfo:
        """Which exact model build this client uses, and its vector size."""
        tags = self._request("/api/tags").get("models")
        wanted = self.model if ":" in self.model else self.model + ":latest"
        digest = next(
            (
                m.get("digest")
                for m in tags or []
                if isinstance(m, dict) and m.get("name") == wanted
            ),
            None,
        )
        if not isinstance(digest, str):
            raise EmbeddingUnavailable("Embedding model is not installed")
        dimensions = len(self.embed_query("dimension probe"))
        return EmbeddingInfo(self.model, digest, dimensions)


def timed_query_embedding(
    embedder: OllamaEmbedder, text: str
) -> tuple[list[float], float]:
    """Embed a query and return (vector, milliseconds)."""
    start = time.perf_counter()
    vector = embedder.embed_query(text)
    return vector, (time.perf_counter() - start) * 1000
