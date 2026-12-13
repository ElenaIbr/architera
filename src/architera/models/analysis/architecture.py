"""Data models for repository architecture analysis."""

from pydantic import BaseModel, Field

from architera.models.analysis.area import ArchitectureAreaAssessment
from architera.models.analysis.finding import ArchitecturalFinding


class ArchitectureAnalysis(BaseModel):
    """Represents a comprehensive architectural analysis of a repository."""

    summary: str = Field(description="High-level summary of the repository architecture.")

    area_assessments: list[ArchitectureAreaAssessment] = Field(
        description=(
            "Comprehensive assessments of all relevant architectural "
            "and technical areas, including healthy areas and areas "
            "requiring further investigation."
        )
    )

    strengths: list[str] = Field(description="Existing architectural and technical strengths.")

    findings: list[ArchitecturalFinding] = Field(
        description="Identified architectural findings supported by evidence."
    )

    risks: list[str] = Field(description="Identified architectural and technical risks.")

    modernization_areas: list[str] = Field(
        description="Potential areas for incremental modernization."
    )

    limitations: list[str] = Field(
        description="Limitations of the analysis and available evidence."
    )
