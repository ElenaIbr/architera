"""Data models for modernization roadmap phases."""

from pydantic import BaseModel, Field

from architera.models.roadmap.initiative import ModernizationInitiative


class RoadmapPhase(BaseModel):
    """Represents a logical phase of repository modernization."""

    id: str = Field(description="Unique phase identifier, e.g. PHASE-001.")

    title: str = Field(description="Short title of the modernization phase.")

    description: str = Field(description="Scope and purpose of the phase.")

    objective: str = Field(description="Technical objective of the phase.")

    completion_criteria: list[str] = Field(
        description="Verifiable conditions for completing the phase."
    )

    initiatives: list[ModernizationInitiative] = Field(
        description="Modernization initiatives belonging to this phase."
    )
