"""Architecture assessment catalog loading and validation."""

from functools import lru_cache
from importlib.resources import files

import yaml
from pydantic import BaseModel, Field, model_validator


class ArchitectureAreaDefinition(BaseModel):
    """Definition of a required architecture assessment area."""

    id: str = Field(
        min_length=1,
        description="Stable architecture area identifier.",
    )

    name: str = Field(
        min_length=1,
        description="Human-readable architecture area name.",
    )


class ArchitectureAssessmentCatalog(BaseModel):
    """Catalog of required architecture assessment areas."""

    version: str = Field(
        min_length=1,
        description="Architecture assessment catalog version.",
    )

    areas: list[ArchitectureAreaDefinition] = Field(
        min_length=1,
        description="Required architecture assessment areas.",
    )

    @model_validator(mode="after")
    def validate_areas(self) -> "ArchitectureAssessmentCatalog":
        """Validate architecture area identifiers and names."""

        area_ids = [area.id for area in self.areas]

        if any(not area_id.strip() for area_id in area_ids):
            raise ValueError("Architecture area identifiers must not be empty.")

        if len(area_ids) != len(set(area_ids)):
            raise ValueError("Architecture area identifiers must be unique.")

        if any(not area.name.strip() for area in self.areas):
            raise ValueError("Architecture area names must not be empty.")

        return self

    @property
    def required_area_ids(self) -> set[str]:
        """Return the identifiers of all required assessment areas."""

        return {area.id for area in self.areas}


@lru_cache(maxsize=1)
def load_architecture_catalog() -> ArchitectureAssessmentCatalog:
    """Load and validate the packaged architecture assessment catalog."""

    resource = files("architera").joinpath(
        "rules",
        "architecture_areas.yaml",
    )

    raw_data = yaml.safe_load(resource.read_text(encoding="utf-8"))

    return ArchitectureAssessmentCatalog.model_validate(raw_data)
