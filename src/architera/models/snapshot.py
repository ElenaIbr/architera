"""Data models for repository scanning snapshots."""

from datetime import datetime

from pydantic import BaseModel, Field

from architera.models.file import FileInventoryEntry
from architera.models.git import GitMetadata
from architera.models.language import LanguageStatistics
from architera.models.technology import DetectedTechnology


class RepositorySnapshot(BaseModel):
    """Represents the state of a repository at scanning time.

    Combines repository metadata, file inventory, language statistics,
    and detected technologies for further analysis and comparison.
    """

    schema_version: str = "1.0"
    repository_name: str
    scanned_at: datetime
    git: GitMetadata | None = None
    files: list[FileInventoryEntry] = Field(default_factory=list)
    languages: list[LanguageStatistics] = Field(default_factory=list)
    technologies: list[DetectedTechnology] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
