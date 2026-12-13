"""Tests for the architecture assessment catalog."""

import pytest
from pydantic import ValidationError

from architera.analysis.catalog import (
    ArchitectureAreaDefinition,
    ArchitectureAssessmentCatalog,
    load_architecture_catalog,
)


def test_load_architecture_catalog() -> None:
    catalog = load_architecture_catalog()

    assert isinstance(catalog, ArchitectureAssessmentCatalog)
    assert catalog.version == "1.0"
    assert len(catalog.areas) == 20


def test_catalog_contains_all_required_areas() -> None:
    catalog = load_architecture_catalog()

    expected_area_ids = {
        "build_infrastructure",
        "programming_languages",
        "dependency_management",
        "architecture",
        "modularization",
        "dependency_injection",
        "ui_architecture",
        "navigation_state_management",
        "networking",
        "data_persistence",
        "concurrency",
        "error_handling",
        "testing",
        "security",
        "performance",
        "ci_cd",
        "code_quality",
        "observability",
        "documentation",
        "platform_compatibility",
    }

    assert catalog.required_area_ids == expected_area_ids


def test_catalog_area_identifiers_are_unique() -> None:
    catalog = load_architecture_catalog()

    area_ids = [area.id for area in catalog.areas]

    assert len(area_ids) == len(set(area_ids))


def test_catalog_area_names_are_not_empty() -> None:
    catalog = load_architecture_catalog()

    assert all(area.name.strip() for area in catalog.areas)


def test_catalog_loading_is_cached() -> None:
    first = load_architecture_catalog()
    second = load_architecture_catalog()

    assert first is second


def test_required_area_ids() -> None:
    catalog = ArchitectureAssessmentCatalog(
        version="1.0",
        areas=[
            ArchitectureAreaDefinition(
                id="architecture",
                name="Application Architecture",
            ),
            ArchitectureAreaDefinition(
                id="testing",
                name="Testing Strategy",
            ),
        ],
    )

    assert catalog.required_area_ids == {
        "architecture",
        "testing",
    }


def test_catalog_rejects_duplicate_area_ids() -> None:
    with pytest.raises(ValidationError):
        ArchitectureAssessmentCatalog(
            version="1.0",
            areas=[
                ArchitectureAreaDefinition(
                    id="architecture",
                    name="Application Architecture",
                ),
                ArchitectureAreaDefinition(
                    id="architecture",
                    name="Another Architecture Area",
                ),
            ],
        )


def test_catalog_rejects_empty_areas() -> None:
    with pytest.raises(ValidationError):
        ArchitectureAssessmentCatalog(
            version="1.0",
            areas=[],
        )


def test_catalog_rejects_empty_version() -> None:
    with pytest.raises(ValidationError):
        ArchitectureAssessmentCatalog(
            version="",
            areas=[
                ArchitectureAreaDefinition(
                    id="testing",
                    name="Testing Strategy",
                ),
            ],
        )


@pytest.mark.parametrize("area_id", ["", " ", "   "])
def test_catalog_rejects_blank_area_id(
    area_id: str,
) -> None:
    with pytest.raises(ValidationError):
        ArchitectureAssessmentCatalog(
            version="1.0",
            areas=[
                ArchitectureAreaDefinition(
                    id=area_id,
                    name="Application Architecture",
                ),
            ],
        )


@pytest.mark.parametrize("area_name", ["", " ", "   "])
def test_catalog_rejects_blank_area_name(
    area_name: str,
) -> None:
    with pytest.raises(ValidationError):
        ArchitectureAssessmentCatalog(
            version="1.0",
            areas=[
                ArchitectureAreaDefinition(
                    id="architecture",
                    name=area_name,
                ),
            ],
        )
