"""Configuration models for testing detection rules."""

import re

from pydantic import BaseModel, Field, field_validator


class TestingFrameworkRule(BaseModel):
    """Defines detection patterns for a testing framework."""

    name: str = Field(min_length=1)
    category: str | None = None
    patterns: list[str] = Field(min_length=1)

    @field_validator("patterns")
    @classmethod
    def validate_patterns(cls, patterns: list[str]) -> list[str]:
        """Validate regular expressions before scanning."""
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"Invalid regex pattern: {pattern}") from error

        return patterns


class TestingRules(BaseModel):
    """Contains framework and source set detection rules."""

    frameworks: list[TestingFrameworkRule]
    source_sets: dict[str, list[str]]

    @field_validator("source_sets")
    @classmethod
    def validate_source_sets(
        cls,
        source_sets: dict[str, list[str]],
    ) -> dict[str, list[str]]:
        """Validate source set classification patterns."""
        for patterns in source_sets.values():
            for pattern in patterns:
                try:
                    re.compile(pattern)
                except re.error as error:
                    raise ValueError(f"Invalid source set pattern: {pattern}") from error

        return source_sets
