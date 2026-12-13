"""Data models for AI-generated architectural findings."""

from pydantic import BaseModel, Field


class ArchitecturalFinding(BaseModel):
    """Represents an architectural observation supported by evidence."""

    title: str = Field(description="Short title describing the finding.")

    category: str = Field(description="Architectural or technical category.")

    description: str = Field(description="Explanation of the observed technical condition.")

    impact: str = Field(description="Potential impact on software quality or maintainability.")

    recommendation: str = Field(description="Recommended action or further investigation.")

    evidence: list[str] = Field(
        description="Source file paths or snapshot facts supporting the finding."
    )

    confidence: float = Field(ge=0.0, le=1.0, description="Estimated confidence in the finding.")
