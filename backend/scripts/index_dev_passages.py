"""Build the isolated development Typesense collection from the local library.

ADR-01/ADR-03, local development only. Indexes only sources whose local manifest
entry sets ``"search_index_permitted": true`` (an owner licensing decision);
every other source is skipped and counted. Prints counts, never source text.

    uv run --frozen python -m scripts.build_dev_passages     # first, as before
    uv run --frozen python -m scripts.index_dev_passages     # keyword + embeddings
    uv run --frozen python -m scripts.index_dev_passages --no-embeddings
"""

import argparse
import asyncio
import time

from app.core.config import Settings
from app.services.dev_retrieval import DevIndex
from app.services.dev_typesense import (
    dev_documents,
    embedding_text,
    index_permitted,
    rebuild_dev_collection,
)
from app.services.embeddings import OllamaEmbedder
from app.services.typesense_store import create_typesense_client


async def main(embeddings: bool) -> None:
    settings = Settings()
    index = DevIndex.load(settings.dev_passages_path)
    permitted = {s.id for s in index.sources.values() if index_permitted(s)}
    passages = [d.passage for d in index.docs if d.passage.source_id in permitted]
    skipped = sorted(set(index.sources) - permitted)
    print(f"sources cleared: {len(permitted)}; skipped (not cleared): {len(skipped)}")
    for source_id in skipped:
        print(f"  skipped {source_id}")
    if not passages:
        print("Nothing to index. Set search_index_permitted in the local manifest.")
        return
    info = vectors = None
    if embeddings:
        embedder = OllamaEmbedder(
            settings.ollama_base_url,
            settings.embedding_model,
            settings.ollama_timeout_seconds * 30,
        )
        info = embedder.info()
        start = time.perf_counter()
        vectors = embedder.embed_documents([embedding_text(p) for p in passages])
        print(
            f"embedded {len(passages)} passages with {info.model} "
            f"({info.digest[:12]}, {info.dimensions} dims) in "
            f"{time.perf_counter() - start:.1f}s"
        )
    client = create_typesense_client(settings)
    try:
        await rebuild_dev_collection(
            client,
            settings.dev_typesense_collection,
            settings.typesense_collection,
            dev_documents(passages, index.sources, vectors),
            info,
        )
    finally:
        await client.api_call.aclose()
    print(f"indexed {len(passages)} passages into {settings.dev_typesense_collection}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-embeddings", action="store_true")
    asyncio.run(main(not parser.parse_args().no_embeddings))
