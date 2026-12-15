"""Load and validate the architecture assessment catalog.

The catalog defines which architecture areas must be evaluated
during repository analysis.

Architecture areas are stored in a packaged YAML file, allowing
assessment requirements to be maintained independently of the
LLM-based analysis logic.
"""

from functools import lru_cache
from importlib.resources import files

import yaml
from pydantic import BaseModel, Field, model_validator


class ArchitectureAreaDefinition(BaseModel):
    """Describe a single architecture area that must be assessed.

    Each area has a stable identifier used for validation
    and a human-readable name used in prompts and reports.
    """

    id: str = Field(
        min_length=1,
        description="Stable architecture area identifier.",
    )

    name: str = Field(
        min_length=1,
        description="Human-readable architecture area name.",
    )


class ArchitectureAssessmentCatalog(BaseModel):
    """Define the complete set of required architecture assessment areas.

    The catalog is used by ArchitectureAnalyzer to:
        - Tell the LLM which architecture areas to assess.
        - Validate that the generated analysis covers all required areas.
        - Ensure consistent architecture area identifiers and names.
    """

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
        """Validate catalog consistency after Pydantic field validation.

        Ensure that:
            - Area identifiers are not blank.
            - Area identifiers are unique.
            - Area names are not blank.

        Raises:
            ValueError: If any catalog validation rule is violated.

        Returns:
            The validated catalog instance.
        """

        # Extract identifiers from all architecture area definitions.
        area_ids = [area.id for area in self.areas]

        # Field min_length does not reject whitespace-only strings,
        # so an additional validation check is required.
        if any(not area_id.strip() for area_id in area_ids):
            raise ValueError("Architecture area identifiers must not be empty.")

        # A set removes duplicates. Different collection sizes
        # indicate that some identifiers are repeated.
        if len(area_ids) != len(set(area_ids)):
            raise ValueError("Architecture area identifiers must be unique.")

        # Reject architecture area names containing only whitespace.
        if any(not area.name.strip() for area in self.areas):
            raise ValueError("Architecture area names must not be empty.")

        # Pydantic after-validation methods must return
        # the validated model instance.
        return self

    @property
    def required_area_ids(self) -> set[str]:
        """Return the unique identifiers of all required assessment areas.

        ArchitectureAnalyzer uses this property to detect missing
        architecture areas in the LLM-generated analysis.

        The identifiers are derived from the catalog rather than
        stored separately, avoiding duplicated state.
        """

        return {area.id for area in self.areas}


@lru_cache(maxsize=1)
def load_architecture_catalog() -> ArchitectureAssessmentCatalog:
    """Load, parse, validate and cache the architecture assessment catalog.

    Execution steps:
        1. Locate the YAML resource inside the ArchItera package.
        2. Read and parse the YAML into Python data structures.
        3. Validate the data using the Pydantic catalog model.
        4. Cache and return the validated catalog.

    Subsequent calls reuse the cached catalog instance instead of
    reading and validating the YAML file again.

    Returns:
        A validated catalog containing the required architecture areas.
    """

    # Resolve the resource relative to the installed Python package,
    # rather than relying on the current working directory.
    # This supports loading resources from an installed distribution.
    resource = files("architera").joinpath(
        "rules",
        "architecture_areas.yaml",
    )

    # Read the YAML file and convert it into Python data structures.
    # safe_load avoids constructing arbitrary Python objects from YAML.
    raw_data = yaml.safe_load(resource.read_text(encoding="utf-8"))

    # Convert the parsed data into a typed Pydantic model.
    # This also runs field validation and validate_areas().
    return ArchitectureAssessmentCatalog.model_validate(raw_data)
