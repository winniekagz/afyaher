from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    cors_origins: list[str] = [
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:3001",
        "http://localhost:3001",
    ]
    typesense_host: str = "localhost"
    typesense_port: int = 8108
    typesense_protocol: str = "http"
    typesense_api_key: str = ""
    typesense_collection: str = "afyaher_knowledge_v2"
    typesense_timeout_seconds: int = 3
    # ADR-01: private local development only. Answers built from unreviewed
    # sources in backend/.local/ are labelled development_unreviewed.
    dev_evidence_enabled: bool = False
    dev_passages_path: Path = (
        Path(__file__).resolve().parents[2] / ".local" / "dev_passages.json"
    )
    # ADR-03 experimental retrieval for development answers. "memory" is the
    # deterministic baseline; the others need the isolated development Typesense
    # collection and, for semantic/hybrid, a local Ollama embedding model.
    dev_retrieval_strategy: Literal[
        "memory", "typesense_keyword", "typesense_semantic", "typesense_hybrid"
    ] = "memory"
    dev_typesense_collection: str = "afyaher_dev_passages_v1"
    # ADR-02: local Ollama only (the client refuses non-loopback hosts).
    ollama_base_url: str = "http://127.0.0.1:11434"
    embedding_model: str = "nomic-embed-text"
    ollama_timeout_seconds: float = 10.0
