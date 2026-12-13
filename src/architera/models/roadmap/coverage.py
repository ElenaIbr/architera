"""Data models for modernization roadmap coverage."""

from typing import Literal

from pydantic import BaseModel, Field


class RoadmapCoverage(BaseModel):
    """Describes how an assessed architecture area is addressed."""

    area_id: str = Field(description="Identifier of the corresponding architecture area.")

    decision: Literal[
        "included",
        "deferred",
        "not_recommended",
        "requires_investigation",
    ] = Field(description="Decision on how to address the architecture area.")

    rationale: str = Field(description="Explanation and justification of the decision.")

    initiative_ids: list[str] = Field(description="Identifiers of related roadmap initiatives.")

    prerequisites: list[str] = Field(description="Conditions required before addressing this area.")
