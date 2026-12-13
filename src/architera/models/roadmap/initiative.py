"""Data models for modernization initiatives."""

from typing import Literal

from pydantic import BaseModel, Field


class ModernizationInitiative(BaseModel):
    """Represents an actionable direction of software modernization."""

    id: str = Field(description="Unique initiative identifier, e.g. INIT-001.")

    title: str = Field(description="Short title of the modernization initiative.")

    description: str = Field(description="Scope and purpose of the initiative.")

    rationale: str = Field(description="Reasons why this modernization is necessary.")

    expected_outcome: str = Field(description="Expected technical outcome after completion.")

    priority: Literal["critical", "high", "medium", "low"] = Field(
        description="Relative importance of the initiative."
    )

    estimated_effort: Literal["small", "medium", "large"] = Field(
        description="Approximate relative implementation complexity."
    )

    dependencies: list[str] = Field(description="Identifiers of prerequisite initiatives.")

    evidence: list[str] = Field(description="Repository facts supporting the initiative.")
