"""Data models for technology detection and detection rules."""

from pydantic import BaseModel, Field


class TechnologyRule(BaseModel):
    """Defines the file conventions used to detect a technology."""

    name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    filenames: list[str] = Field(default_factory=list)
    path_patterns: list[str] = Field(default_factory=list)


class TechnologyRules(BaseModel):
    """Represents the technology detection rules configuration."""

    technologies: list[TechnologyRule]


class DetectedTechnology(BaseModel):
    """Represents a detected technology and supporting evidence."""

    name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)
