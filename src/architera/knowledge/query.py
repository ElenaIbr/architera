"""Build deterministic semantic search queries for engineering knowledge."""

import re
from importlib.resources import files

import yaml
from pydantic import BaseModel, Field, model_validator


class KnowledgeQuery(BaseModel):
    """Technical search profile for knowledge retrieval."""

    id: str = Field(min_length=1)

    keywords: list[str] = Field(min_length=1)

    query: str = Field(min_length=1)

    path_patterns: list[str] = Field(min_length=1)


class KnowledgeQueryCatalog(BaseModel):
    """Collection of supported technical retrieval profiles."""

    default_topic: str

    topics: list[KnowledgeQuery] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_topics(self) -> "KnowledgeQueryCatalog":
        """Validate topic identifiers and default topic configuration."""

        topic_ids = [topic.id for topic in self.topics]

        if len(topic_ids) != len(set(topic_ids)):
            raise ValueError("Knowledge query topic identifiers must be unique.")

        if self.default_topic not in topic_ids:
            raise ValueError("Default knowledge topic must exist in the catalog.")

        return self


def load_knowledge_queries() -> KnowledgeQueryCatalog:
    """Load and validate bundled knowledge retrieval profiles."""

    resource = files("architera").joinpath(
        "rules",
        "knowledge_queries.yaml",
    )

    data = yaml.safe_load(resource.read_text(encoding="utf-8"))

    return KnowledgeQueryCatalog.model_validate(data)


class KnowledgeQueryBuilder:
    """Select technical retrieval profiles from modernization goals.

    Uses deterministic keyword matching instead of additional
    language model calls.
    """

    def __init__(
        self,
        catalog: KnowledgeQueryCatalog | None = None,
        max_queries: int = 2,
    ) -> None:
        if max_queries < 1:
            raise ValueError("Maximum knowledge queries must be positive.")

        self.catalog = catalog if catalog is not None else load_knowledge_queries()

        self.max_queries = max_queries

    def build(
        self,
        goal: str | None = None,
        focus: str | None = None,
    ) -> list[KnowledgeQuery]:
        """Determine relevant technical topics for knowledge retrieval."""

        text = self._normalize(" ".join(value for value in (goal, focus) if value))

        ranked_topics: list[tuple[int, KnowledgeQuery]] = []

        for topic in self.catalog.topics:
            # Count matching technical keywords.
            # These scores identify search topics, not repository facts.
            score = sum(self._matches_keyword(text, keyword) for keyword in topic.keywords)

            if score:
                ranked_topics.append((score, topic))

        # Prefer topics with stronger matches.
        # Python's stable sorting preserves catalog order for ties.
        ranked_topics.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        if ranked_topics:
            return [topic for _, topic in ranked_topics[: self.max_queries]]

        # When no technical topic is detected, use general
        # architectural guidance rather than unrelated knowledge.
        return [topic for topic in self.catalog.topics if topic.id == self.catalog.default_topic]

    @staticmethod
    def _normalize(text: str) -> str:
        """Normalize text for case-insensitive keyword matching."""

        return " ".join(
            re.findall(
                r"\w+",
                text.casefold(),
            )
        )

    @classmethod
    def _matches_keyword(
        cls,
        text: str,
        keyword: str,
    ) -> bool:
        """Match complete words or phrases instead of substrings."""

        normalized_keyword = cls._normalize(keyword)

        if not normalized_keyword:
            return False

        return f" {normalized_keyword} " in f" {text} "
