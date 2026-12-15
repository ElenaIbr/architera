"""Tests for scoped modernization planning models."""

import pytest
from pydantic import ValidationError

from architera.models.planning.plan import (
    PlannedChange,
    ScopedModernizationPlan,
)
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope, ScopeComponent

# Test helpers


def make_component(
    path: str = "feature/patientcases/PatientCasesViewModel.kt",
) -> ScopeComponent:
    return ScopeComponent(
        path=path,
        component_type="file",
        description="Patient Cases presentation state.",
        rationale="Directly related to the modernization scope.",
        evidence=["Component identified in the repository."],
    )


def make_scope(**overrides) -> ResolvedScope:
    data = {
        "name": "Patient Cases",
        "summary": "Modernization of Patient Cases functionality.",
        "status": "resolved",
        "primary_scope": [make_component()],
        "supporting_scope": [make_component("core/navigation/ChatNavigator.kt")],
        "out_of_scope": ["Authentication"],
        "constraints": ["Preserve existing behavior."],
        "limitations": [],
    }

    data.update(overrides)

    return ResolvedScope(**data)


def make_change(
    change_id: str = "CHG-001",
    dependencies: list[str] | None = None,
    **overrides,
) -> PlannedChange:
    data = {
        "id": change_id,
        "initiative_ids": ["INIT-001"],
        "title": "Improve Patient Cases architecture",
        "description": "Extract presentation state.",
        "rationale": "Improve separation of concerns.",
        "expected_outcome": "Independent presentation state.",
        "target_components": ["feature/patientcases/PatientCasesViewModel.kt"],
        "dependencies": dependencies or [],
        "evidence": ["Presentation responsibilities are coupled."],
    }

    data.update(overrides)

    return PlannedChange(**data)


def make_plan(**overrides) -> ScopedModernizationPlan:
    data = {
        "title": "Patient Cases modernization",
        "summary": "Focused modernization iteration.",
        "objective": "Improve maintainability and testability.",
        "changes": [make_change()],
        "deferred_changes": [],
        "out_of_scope": ["Authentication modernization"],
        "success_criteria": ["Presentation state is independently testable."],
        "assumptions": [],
        "risks": [],
    }

    data.update(overrides)

    return ScopedModernizationPlan(**data)


# ModernizationRequest


class TestModernizationRequest:
    def test_default_request(self):
        request = ModernizationRequest()

        assert request.focus is None
        assert request.goal is None
        assert request.max_tickets == 5
        assert request.allow_supporting_changes is True

    def test_focused_request(self):
        request = ModernizationRequest(
            focus="Patient Cases",
            goal="Migrate to Compose",
            max_tickets=3,
            allow_supporting_changes=False,
        )

        assert request.focus == "Patient Cases"
        assert request.goal == "Migrate to Compose"
        assert request.max_tickets == 3
        assert request.allow_supporting_changes is False

    def test_normalizes_optional_text(self):
        request = ModernizationRequest(
            focus="  Patient Cases  ",
            goal="  Improve testability  ",
        )

        assert request.focus == "Patient Cases"
        assert request.goal == "Improve testability"

    def test_blank_text_becomes_none(self):
        request = ModernizationRequest(
            focus="   ",
            goal="",
        )

        assert request.focus is None
        assert request.goal is None

    @pytest.mark.parametrize("max_tickets", [0, -1, -10])
    def test_rejects_invalid_ticket_limit(self, max_tickets):
        with pytest.raises(ValidationError):
            ModernizationRequest(max_tickets=max_tickets)

    def test_accepts_single_ticket_limit(self):
        request = ModernizationRequest(max_tickets=1)

        assert request.max_tickets == 1


# ScopeComponent


class TestScopeComponent:
    def test_valid_component(self):
        component = make_component()

        assert component.component_type == "file"
        assert component.path.endswith("PatientCasesViewModel.kt")
        assert component.evidence

    @pytest.mark.parametrize(
        "component_type",
        ["file", "directory", "module"],
    )
    def test_supported_component_types(self, component_type):
        data = make_component().model_dump()
        data["component_type"] = component_type

        component = ScopeComponent(**data)

        assert component.component_type == component_type

    def test_rejects_invalid_component_type(self):
        data = make_component().model_dump()
        data["component_type"] = "unknown"

        with pytest.raises(ValidationError):
            ScopeComponent(**data)

    def test_rejects_empty_path(self):
        with pytest.raises(ValidationError):
            make_component(path="")

    def test_requires_evidence(self):
        data = make_component().model_dump()
        data["evidence"] = []

        with pytest.raises(ValidationError):
            ScopeComponent(**data)


# ResolvedScope


class TestResolvedScope:
    def test_valid_resolved_scope(self):
        scope = make_scope()

        assert scope.status == "resolved"
        assert len(scope.primary_scope) == 1
        assert len(scope.supporting_scope) == 1

    def test_scope_without_supporting_components(self):
        scope = make_scope(supporting_scope=[])

        assert scope.supporting_scope == []

    def test_partially_resolved_scope(self):
        scope = make_scope(
            status="partially_resolved",
            limitations=["Some dependencies remain unknown."],
        )

        assert scope.status == "partially_resolved"
        assert scope.limitations

    def test_unresolved_scope_can_have_no_components(self):
        scope = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient repository evidence."],
        )

        assert scope.status == "unresolved"
        assert scope.primary_scope == []
        assert scope.supporting_scope == []

    def test_resolved_scope_requires_primary_components(self):
        with pytest.raises(
            ValidationError,
            match="A resolved scope must contain primary components",
        ):
            make_scope(primary_scope=[])

    def test_rejects_duplicate_primary_components(self):
        component = make_component()

        with pytest.raises(
            ValidationError,
            match="Duplicate primary scope components",
        ):
            make_scope(primary_scope=[component, component])

    def test_rejects_duplicate_supporting_components(self):
        component = make_component("core/navigation/ChatNavigator.kt")

        with pytest.raises(
            ValidationError,
            match="Duplicate supporting scope components",
        ):
            make_scope(supporting_scope=[component, component])

    def test_rejects_overlapping_scope_components(self):
        component = make_component()

        with pytest.raises(
            ValidationError,
            match="Components cannot belong to both",
        ):
            make_scope(
                primary_scope=[component],
                supporting_scope=[component],
            )

    def test_rejects_invalid_scope_status(self):
        with pytest.raises(ValidationError):
            make_scope(status="unknown")

    def test_scope_serialization_round_trip(self):
        scope = make_scope()

        restored = ResolvedScope.model_validate_json(scope.model_dump_json())

        assert restored == scope


# PlannedChange


class TestPlannedChange:
    def test_valid_change(self):
        change = make_change()

        assert change.id == "CHG-001"
        assert change.initiative_ids == ["INIT-001"]
        assert change.dependencies == []

    def test_change_can_reference_multiple_initiatives(self):
        change = make_change(initiative_ids=["INIT-001", "INIT-002", "INIT-003"])

        assert len(change.initiative_ids) == 3

    @pytest.mark.parametrize(
        "field",
        [
            "target_components",
            "evidence",
        ],
    )
    def test_requires_non_empty_collections(self, field):
        with pytest.raises(ValidationError):
            make_change(**{field: []})

    def test_rejects_empty_change_identifier(self):
        with pytest.raises(ValidationError):
            make_change(change_id="")


# ScopedModernizationPlan


class TestScopedModernizationPlan:
    def test_valid_plan(self):
        plan = make_plan()

        assert len(plan.changes) == 1
        assert plan.success_criteria

    def test_plan_supports_multiple_initiatives(self):
        plan = make_plan(
            changes=[
                make_change(
                    "CHG-001",
                    initiative_ids=["INIT-001"],
                ),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002", "INIT-003"],
                    dependencies=["CHG-001"],
                ),
            ]
        )

        assert len(plan.changes) == 2

        assert plan.changes[1].initiative_ids == [
            "INIT-002",
            "INIT-003",
        ]

    def test_valid_dependency_chain(self):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
                make_change(
                    "CHG-003",
                    dependencies=["CHG-002"],
                ),
            ]
        )

        assert len(plan.changes) == 3

    def test_valid_parallel_changes(self):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
                make_change(
                    "CHG-003",
                    dependencies=["CHG-001"],
                ),
                make_change(
                    "CHG-004",
                    dependencies=["CHG-002", "CHG-003"],
                ),
            ]
        )

        assert len(plan.changes) == 4

    def test_accepts_empty_plan(self):
        plan = make_plan(
            changes=[],
            success_criteria=[],
            deferred_changes=["No actionable modernization changes identified."],
        )
        assert plan.changes == []
        assert plan.success_criteria == []

    def test_rejects_missing_success_criteria(self):
        with pytest.raises(ValidationError):
            make_plan(success_criteria=[])

    def test_rejects_duplicate_change_identifiers(self):
        with pytest.raises(
            ValidationError,
            match="Duplicate planned change identifiers",
        ):
            make_plan(
                changes=[
                    make_change("CHG-001"),
                    make_change("CHG-001"),
                ]
            )

    def test_rejects_unknown_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="unknown dependencies",
        ):
            make_plan(
                changes=[
                    make_change(
                        "CHG-001",
                        dependencies=["CHG-999"],
                    )
                ]
            )

    def test_rejects_self_dependency(self):
        with pytest.raises(
            ValidationError,
            match="depends on itself",
        ):
            make_plan(
                changes=[
                    make_change(
                        "CHG-001",
                        dependencies=["CHG-001"],
                    )
                ]
            )

    def test_rejects_circular_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="Circular planned change dependencies",
        ):
            make_plan(
                changes=[
                    make_change(
                        "CHG-001",
                        dependencies=["CHG-002"],
                    ),
                    make_change(
                        "CHG-002",
                        dependencies=["CHG-001"],
                    ),
                ]
            )

    def test_rejects_indirect_circular_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="Circular planned change dependencies",
        ):
            make_plan(
                changes=[
                    make_change(
                        "CHG-001",
                        dependencies=["CHG-003"],
                    ),
                    make_change(
                        "CHG-002",
                        dependencies=["CHG-001"],
                    ),
                    make_change(
                        "CHG-003",
                        dependencies=["CHG-002"],
                    ),
                ]
            )

    def test_plan_serialization_round_trip(self):
        plan = make_plan()

        restored = ScopedModernizationPlan.model_validate_json(plan.model_dump_json())

        assert restored == plan


def test_scope_without_global_link():
    assert make_change(initiative_ids=[]).initiative_ids == []
