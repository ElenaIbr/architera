"""Data models for repository file inventory."""

from pydantic import BaseModel, Field


class FileInventoryEntry(BaseModel):
    """Represents a single file discovered during repository scanning.

    Stores file metadata used for language detection, code metrics,
    and tracking changes between repository snapshots.
    """

    path: str
    extension: str
    size_bytes: int = Field(ge=0)
    language: str | None = None
    line_count: int | None = Field(default=None, ge=0)
    content_hash: str | None = None
