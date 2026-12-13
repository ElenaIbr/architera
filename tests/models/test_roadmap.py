"""Roadmap dependency and coverage invariants."""

import pytest
from pydantic import ValidationError

from architera.models.roadmap.roadmap import ModernizationRoadmap


def test_round_trip(roadmap):
    assert ModernizationRoadmap.model_validate_json(roadmap.model_dump_json()) == roadmap


@pytest.mark.parametrize(
    "defect",
    [
        "phase_id",
        "initiative_id",
        "unknown_dependency",
        "self_dependency",
        "cycle",
        "duplicate_coverage",
        "unknown_reference",
        "empty_included",
        "blank_rationale",
        "unreferenced_initiative",
    ],
)
def test_invalid_roadmap(roadmap, defect):
    data = roadmap.model_dump(mode="json")
    phases = data["phases"]
    first, second = phases[0]["initiatives"][:2]
    coverage = data["coverage"]
    if defect == "phase_id":
        phases[1]["id"] = phases[0]["id"]
    elif defect == "initiative_id":
        second["id"] = first["id"]
    elif defect == "unknown_dependency":
        first["dependencies"] = ["UNKNOWN"]
    elif defect == "self_dependency":
        first["dependencies"] = [first["id"]]
    elif defect == "cycle":
        first["dependencies"] = [second["id"]]
        second["dependencies"] = [first["id"]]
    elif defect == "duplicate_coverage":
        coverage.append(coverage[0].copy())
    elif defect == "unknown_reference":
        coverage[0]["initiative_ids"] = ["UNKNOWN"]
    elif defect == "empty_included":
        coverage[0]["initiative_ids"] = []
    elif defect == "blank_rationale":
        coverage[0]["rationale"] = " "
    else:
        for entry in coverage:
            if first["id"] in entry["initiative_ids"]:
                entry["initiative_ids"] = [second["id"]]
    with pytest.raises(ValidationError):
        ModernizationRoadmap.model_validate(data)
