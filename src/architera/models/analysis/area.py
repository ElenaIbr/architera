"""Data models for architecture area assessment."""

from typing import Literal

from pydantic import BaseModel, Field


class ArchitectureAreaAssessment(BaseModel):
    """Represents an assessment of an architectural or technical area."""

    id: str = Field(description="Unique assessment area identifier.")

    name: str = Field(description="Name of the architectural or technical area.")

    current_state: str = Field(description="Observed current state of the area.")

    status: Literal[
        "healthy",
        "needs_improvement",
        "requires_investigation",
        "not_applicable",
    ] = Field(description="Assessment of the current technical condition.")

    desired_state: str = Field(description="Recommended target state for this area.")

    modernization_opportunities: list[str] = Field(
        description="Relevant opportunities for incremental modernization."
    )

    evidence: list[str] = Field(description="Repository facts supporting the assessment.")

    limitations: list[str] = Field(description="Missing information and assessment limitations.")
