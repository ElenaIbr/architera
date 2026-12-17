"""Configuration for external knowledge retrieval."""

from importlib.resources import files
from pathlib import Path

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from architera.knowledge.models import KnowledgeSources


class KnowledgeSettings(BaseSettings):
    """Runtime configuration for the knowledge retrieval pipeline."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local knowledge storage.

    knowledge_cache_dir: Path = Path.home() / ".cache" / "architera" / "knowledge"

    # Retrieval configuration.

    knowledge_top_k: int = Field(default=4, ge=1)

    knowledge_max_context_bytes: int = Field(default=12000, ge=1)

    # Document chunking configuration.

    knowledge_chunk_size: int = Field(
        default=1000,
        ge=200,
        le=10000,
    )

    knowledge_chunk_overlap: int = Field(
        default=100,
        ge=0,
    )

    # Local embedding model configuration.

    knowledge_embedding_model: str = "sentence-transformers/multi-qa-MiniLM-L6-cos-v1"

    knowledge_embedding_batch_size: int = Field(
        default=32,
        ge=1,
        le=256,
    )


def load_knowledge_sources() -> KnowledgeSources:
    """Load and validate bundled external knowledge sources."""

    resource = files("architera").joinpath(
        "rules",
        "knowledge_sources.yaml",
    )

    data = yaml.safe_load(resource.read_text(encoding="utf-8"))

    return KnowledgeSources.model_validate(data)
