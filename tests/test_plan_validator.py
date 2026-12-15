"""Tests for deterministic scoped modernization plan validation."""

from types import SimpleNamespace

import pytest

from architera.models.planning.plan import (
    PlannedChange,
    ScopedModernizationPlan,
)
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import (
    ResolvedScope,
    ScopeComponent,
)
from architera.planning.plan_validator import PlanValidator

PRIMARY_FILE = "feature/patientcases/PatientCasesScreen.kt"
SUPPORTING_FILE = "core/navigation/ChatNavigator.kt"


def make_component(path, component_type="file"):
    return ScopeComponent(
        path=path,
        component_type=component_type,
        description="Relevant repository component.",
        rationale="Required for focused modernization.",
        evidence=["Identified in repository metadata."],
    )


def make_scope(**overrides):
    data = {
        "name": "Patient Cases",
        "summary": "Patient Cases modernization scope.",
        "status": "resolved",
        "primary_scope": [make_component(PRIMARY_FILE)],
        "supporting_scope": [make_component(SUPPORTING_FILE)],
        "out_of_scope": ["Authentication"],
        "constraints": ["Preserve existing behavior."],
        "limitations": [],
    }

    data.update(overrides)

    return ResolvedScope(**data)


def make_change(change_id="CHG-001", **overrides):
    data = {
        "id": change_id,
        "initiative_ids": ["INIT-001"],
        "title": "Modernize Patient Cases",
        "description": "Improve presentation architecture.",
        "rationale": "Improve separation of concerns.",
        "expected_outcome": "Independent presentation state.",
        "target_components": [PRIMARY_FILE],
        "dependencies": [],
        "evidence": ["Architecture assessment finding."],
    }

    data.update(overrides)

    return PlannedChange(**data)


def make_plan(**overrides):
    data = {
        "title": "Patient Cases modernization",
        "summary": "Focused modernization iteration.",
        "objective": "Improve architecture and testability.",
        "changes": [make_change()],
        "deferred_changes": [],
        "out_of_scope": ["Authentication"],
        "success_criteria": ["Presentation state is testable."],
        "assumptions": [],
        "risks": [],
    }

    data.update(overrides)

    return ScopedModernizationPlan(**data)


def make_initiative(initiative_id, dependencies=None):
    return SimpleNamespace(
        id=initiative_id,
        dependencies=dependencies or [],
    )


def make_coverage(initiative_ids, decision="included"):
    return SimpleNamespace(
        initiative_ids=initiative_ids,
        decision=decision,
    )


def make_roadmap(initiatives=None, coverage=None):
    if initiatives is None:
        initiatives = [
            make_initiative("INIT-001"),
            make_initiative("INIT-002"),
            make_initiative("INIT-003"),
        ]

    if coverage is None:
        coverage = [make_coverage([initiative.id for initiative in initiatives])]

    return SimpleNamespace(
        phases=[SimpleNamespace(initiatives=initiatives)],
        coverage=coverage,
    )


class TestPlanValidator:
    @pytest.fixture
    def validator(self):
        return PlanValidator()

    @pytest.fixture
    def request_model(self):
        return ModernizationRequest(
            focus="Patient Cases",
            max_tickets=5,
        )

    @pytest.fixture
    def scope(self):
        return make_scope()

    @pytest.fixture
    def roadmap(self):
        return make_roadmap()

    def test_accepts_valid_plan(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                make_plan(),
            )
            == []
        )

    def test_empty_plan_requires_explanation(self, validator, request_model, scope, roadmap):
        errors = validator.validate(request_model, scope, roadmap, make_plan(changes=[]))
        assert any("deferred_changes or risks" in error for error in errors)

    def test_read_only_file_is_not_a_plan_target(self, validator, request_model, scope, roadmap):
        path = "shared/Contract.kt"
        scope.investigation_files = [path]
        plan = make_plan(changes=[make_change(target_components=[path])])
        errors = validator.validate(request_model, scope, roadmap, plan)
        assert any("outside the permitted scope" in error for error in errors)

    def test_accepts_empty_plan(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(
            changes=[],
            success_criteria=[],
            deferred_changes=["No actionable changes identified."],
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_rejects_actionable_plan_for_unresolved_scope(
        self,
        validator,
        request_model,
        roadmap,
    ):
        scope = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient evidence."],
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            make_plan(),
        )

        assert any("unresolved scope" in error for error in errors)

    def test_accepts_empty_plan_for_unresolved_scope(
        self,
        validator,
        request_model,
        roadmap,
    ):
        scope = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient evidence."],
        )

        plan = make_plan(
            changes=[],
            success_criteria=[],
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_accepts_partially_resolved_scope(
        self,
        validator,
        request_model,
        roadmap,
    ):
        scope = make_scope(
            status="partially_resolved",
            limitations=["Shared dependencies are unverified."],
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                make_plan(),
            )
            == []
        )

    def test_allows_related_changes_to_share_a_ticket(
        self,
        validator,
        scope,
        roadmap,
    ):
        request_model = ModernizationRequest(max_tickets=1)

        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change("CHG-002"),
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert errors == []

    def test_accepts_plan_at_ticket_budget(
        self,
        validator,
        scope,
        roadmap,
    ):
        request_model = ModernizationRequest(max_tickets=2)

        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change("CHG-002"),
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_rejects_components_outside_scope(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(changes=[make_change(target_components=["feature/auth/LoginScreen.kt"])])

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("outside the permitted scope" in error for error in errors)

    def test_accepts_supporting_components(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(
            changes=[
                make_change(
                    target_components=[
                        PRIMARY_FILE,
                        SUPPORTING_FILE,
                    ]
                )
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_rejects_disallowed_supporting_components(
        self,
        validator,
        scope,
        roadmap,
    ):
        request_model = ModernizationRequest(allow_supporting_changes=False)

        plan = make_plan(changes=[make_change(target_components=[SUPPORTING_FILE])])

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("outside the permitted scope" in error for error in errors)

    def test_rejects_duplicate_target_components(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(
            changes=[
                make_change(
                    target_components=[
                        PRIMARY_FILE,
                        PRIMARY_FILE,
                    ]
                )
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("duplicate target components" in error for error in errors)

    def test_requires_exact_resolved_component_path(
        self,
        validator,
        request_model,
        roadmap,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/patientcases",
                    component_type="directory",
                )
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            make_plan(),
        )

        assert any("outside the permitted scope" in error for error in errors)

    def test_accepts_resolved_directory_target(
        self,
        validator,
        request_model,
        roadmap,
    ):
        directory = "feature/patientcases"

        scope = make_scope(
            primary_scope=[
                make_component(
                    directory,
                    component_type="directory",
                )
            ]
        )

        plan = make_plan(changes=[make_change(target_components=[directory])])

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_rejects_unknown_initiative(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(changes=[make_change(initiative_ids=["INIT-999"])])

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("unknown roadmap initiatives" in error for error in errors)

    def test_accepts_multiple_initiatives(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(
            changes=[
                make_change(
                    initiative_ids=[
                        "INIT-001",
                        "INIT-002",
                    ]
                )
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_rejects_duplicate_initiative_references(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(
            changes=[
                make_change(
                    initiative_ids=[
                        "INIT-001",
                        "INIT-001",
                    ]
                )
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("duplicate initiative references" in error for error in errors)

    @pytest.mark.parametrize(
        "decision",
        ["deferred", "not_recommended"],
    )
    def test_allows_revisiting_global_decisions(
        self,
        validator,
        request_model,
        scope,
        decision,
    ):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(
                    ["INIT-001"],
                    decision=decision,
                )
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            make_plan(),
        )

        assert errors == []

    def test_accepts_investigation_initiative(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(
                    ["INIT-001"],
                    decision="requires_investigation",
                )
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                make_plan(),
            )
            == []
        )

    def test_accepts_mixed_coverage_initiative(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(
                    ["INIT-001"],
                    decision="included",
                ),
                make_coverage(
                    ["INIT-001"],
                    decision="deferred",
                ),
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                make_plan(),
            )
            == []
        )

    def test_accepts_alternative_without_roadmap_prerequisite(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
            ]
        )

        plan = make_plan(changes=[make_change(initiative_ids=["INIT-002"])])

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert errors == []

    def test_does_not_infer_scoped_dependencies(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
            ]
        )

        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                ),
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert errors == []

    def test_accepts_ordered_prerequisite_changes(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
            ]
        )

        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                    dependencies=["CHG-001"],
                ),
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_accepts_transitive_dependencies(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
                make_initiative(
                    "INIT-003",
                    dependencies=[
                        "INIT-001",
                        "INIT-002",
                    ],
                ),
            ]
        )

        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                    dependencies=["CHG-001"],
                ),
                make_change(
                    "CHG-003",
                    initiative_ids=["INIT-003"],
                    dependencies=["CHG-002"],
                ),
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    def test_allows_subset_of_global_prerequisites(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
            ]
        )

        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change("CHG-002"),
                make_change(
                    "CHG-003",
                    initiative_ids=["INIT-002"],
                    dependencies=["CHG-001"],
                ),
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert errors == []

    def test_accepts_combined_prerequisite_initiatives(
        self,
        validator,
        request_model,
        scope,
    ):
        roadmap = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
            ]
        )

        plan = make_plan(
            changes=[
                make_change(
                    initiative_ids=[
                        "INIT-001",
                        "INIT-002",
                    ]
                )
            ]
        )

        assert (
            validator.validate(
                request_model,
                scope,
                roadmap,
                plan,
            )
            == []
        )

    @pytest.mark.parametrize(
        "field",
        ["title", "summary", "objective"],
    )
    def test_rejects_blank_plan_fields(
        self,
        validator,
        request_model,
        scope,
        roadmap,
        field,
    ):
        plan = make_plan(**{field: "   "})

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any(f"empty {field}" in error for error in errors)

    @pytest.mark.parametrize(
        "field",
        [
            "title",
            "description",
            "rationale",
            "expected_outcome",
        ],
    )
    def test_rejects_blank_change_fields(
        self,
        validator,
        request_model,
        scope,
        roadmap,
        field,
    ):
        plan = make_plan(changes=[make_change(**{field: "   "})])

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any(f"empty {field}" in error for error in errors)

    def test_rejects_blank_evidence(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(changes=[make_change(evidence=["", "   "])])

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("no meaningful supporting evidence" in error for error in errors)

    def test_rejects_missing_success_criteria(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        # Bypass model validation to test the defensive check.
        plan = make_plan().model_copy(update={"success_criteria": []})

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("meaningful success criteria" in error for error in errors)

    def test_collects_multiple_validation_errors(
        self,
        validator,
        request_model,
        scope,
        roadmap,
    ):
        plan = make_plan(
            changes=[
                make_change(
                    initiative_ids=["INIT-999"],
                    target_components=["Unknown.kt"],
                    evidence=["   "],
                )
            ]
        )

        errors = validator.validate(
            request_model,
            scope,
            roadmap,
            plan,
        )

        assert any("unknown roadmap initiatives" in error for error in errors)

        assert any("outside the permitted scope" in error for error in errors)

        assert any("no meaningful supporting evidence" in error for error in errors)
