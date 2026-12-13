"""Data models for repository language statistics."""

from pydantic import BaseModel, Field


class LanguageStatistics(BaseModel):
    """Represents aggregated statistics for a detected language."""

    language: str
    file_count: int = Field(ge=0)
    line_count: int = Field(ge=0)
    size_bytes: int = Field(ge=0)
