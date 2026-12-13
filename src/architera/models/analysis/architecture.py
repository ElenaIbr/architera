"""Data models for AI-generated architecture analysis."""

from pydantic import BaseModel, Field

from architera.models.analysis.finding import ArchitecturalFinding


class ArchitectureAnalysis(BaseModel):
    """Represents an AI-generated assessment of repository architecture."""

    summary: str = Field(description="Overview of the current architectural state.")

    strengths: list[str] = Field(description="Observed architectural and technical strengths.")

    findings: list[ArchitecturalFinding] = Field(
        description="Architectural findings supported by repository evidence."
    )

    risks: list[str] = Field(description="Potential technical and architectural risks.")

    modernization_areas: list[str] = Field(
        description="Potential areas for incremental modernization."
    )

    limitations: list[str] = Field(
        description="Missing information and limitations of the analysis."
    )
