"""Data models for external engineering knowledge sources."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class KnowledgeSource(BaseModel):
    """Configuration of an external engineering knowledge source."""

    id: str = Field(
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
        description="Unique and stable knowledge source identifier.",
    )

    name: str = Field(
        min_length=1,
        description="Human-readable knowledge source name.",
    )

    repository: str = Field(
        pattern=r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git$",
        description="HTTPS GitHub repository containing external knowledge.",
    )

    revision: str = Field(
        default="HEAD",
        min_length=1,
        description="Git revision to load from the knowledge source.",
    )

    license: str = Field(
        min_length=1,
        description="Expected source license identifier.",
    )

    platform: str = Field(
        min_length=1,
        description="Software platform addressed by the knowledge source.",
    )

    trust_level: Literal["official", "community"] = Field(
        description="Declared authority level of the knowledge source.",
    )

    enabled: bool = Field(
        default=True,
        description="Whether the knowledge source is enabled.",
    )

    include: list[str] = Field(
        min_length=1,
        description="Glob patterns identifying allowed Markdown documents.",
    )

    topics: list[str] = Field(
        default_factory=list,
        description="Engineering topics covered by the knowledge source.",
    )


class KnowledgeSources(BaseModel):
    """Catalog of configured external knowledge sources."""

    schema_version: Literal[1] = Field(
        description="Supported knowledge source configuration version.",
    )

    sources: list[KnowledgeSource] = Field(
        min_length=1,
        description="Configured external engineering knowledge sources.",
    )

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        """Ensure knowledge source identifiers are unique."""

        source_ids = [source.id for source in self.sources]

        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Knowledge source identifiers must be unique.")

        return self

    @property
    def enabled_sources(self) -> list[KnowledgeSource]:
        """Return knowledge sources enabled for ingestion."""

        return [source for source in self.sources if source.enabled]


class KnowledgeDocument(BaseModel):
    """Represents an external engineering knowledge document.

    Preserves the original content and source metadata
    for retrieval and source attribution.
    """

    id: str = Field(
        min_length=1,
        description="Deterministic document identifier.",
    )

    source_id: str = Field(
        min_length=1,
        description="Identifier of the configured knowledge source.",
    )

    repository: str = Field(
        min_length=1,
        description="Original source repository URL.",
    )

    revision: str = Field(
        pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$",
        description="Resolved Git commit identifier.",
    )

    path: str = Field(
        min_length=1,
        description="Repository-relative document path.",
    )

    license: str = Field(
        min_length=1,
        description="Declared source license.",
    )

    trust_level: Literal["official", "community"]

    content: str = Field(
        min_length=1,
        description="Original Markdown document content.",
    )


class KnowledgeChunk(BaseModel):
    """Represents a retrievable fragment of a knowledge document."""

    id: str = Field(
        min_length=1,
        description="Deterministic chunk identifier.",
    )

    document_id: str = Field(
        min_length=1,
        description="Identifier of the original knowledge document.",
    )

    source_id: str
    repository: str
    revision: str
    path: str
    license: str

    trust_level: Literal["official", "community"]

    section: str = Field(
        description="Markdown section associated with the chunk.",
    )

    chunk_index: int = Field(
        ge=0,
        description="Position of the chunk within the original document.",
    )

    content: str = Field(
        min_length=1,
        description="Text content of the retrievable fragment.",
    )
