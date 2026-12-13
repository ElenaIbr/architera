"""Data model for a consolidated repository snapshot."""

from datetime import datetime

from pydantic import BaseModel, Field

from architera.models.android.snapshot import AndroidSnapshot
from architera.models.file import FileInventoryEntry
from architera.models.git import GitMetadata
from architera.models.language import LanguageStatistics
from architera.models.technology import DetectedTechnology


class RepositorySnapshot(BaseModel):
    """Represents the technical state of a scanned repository."""

    schema_version: str = "1.0"

    repository_name: str
    scanned_at: datetime

    git: GitMetadata | None = None

    files: list[FileInventoryEntry] = Field(default_factory=list)
    languages: list[LanguageStatistics] = Field(default_factory=list)
    technologies: list[DetectedTechnology] = Field(default_factory=list)

    android: AndroidSnapshot | None = None

    warnings: list[str] = Field(default_factory=list)
