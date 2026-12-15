"""Tests for deterministic modernization scope validation."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import (
    ResolvedScope,
    ScopeComponent,
)
from architera.models.snapshot import RepositorySnapshot
from architera.planning.validator import ScopeValidator

PRIMARY_FILE = "feature/patientcases/PatientCasesScreen.kt"
SUPPORTING_FILE = "core/navigation/ChatNavigator.kt"


def make_snapshot(*paths: str) -> RepositorySnapshot:
    snapshot = Mock(spec=RepositorySnapshot)

    snapshot.files = [SimpleNamespace(path=path) for path in paths]

    return snapshot


def make_component(
    path: str = PRIMARY_FILE,
    component_type: str = "file",
    **overrides,
) -> ScopeComponent:
    data = {
        "path": path,
        "component_type": component_type,
        "description": "Relevant repository component.",
        "rationale": "Required for the selected modernization.",
        "evidence": ["Identified in repository metadata."],
    }

    data.update(overrides)

    return ScopeComponent(**data)


def make_scope(**overrides) -> ResolvedScope:
    data = {
        "name": "Patient Cases",
        "summary": "Patient Cases modernization scope.",
        "status": "resolved",
        "primary_scope": [make_component()],
        "supporting_scope": [],
        "out_of_scope": ["Authentication"],
        "constraints": ["Preserve existing behavior."],
        "limitations": [],
    }

    data.update(overrides)

    return ResolvedScope(**data)


class TestScopeValidator:
    @pytest.fixture
    def validator(self):
        return ScopeValidator()

    @pytest.fixture
    def snapshot(self):
        return make_snapshot(
            PRIMARY_FILE,
            "feature/patientcases/PatientCasesViewModel.kt",
            SUPPORTING_FILE,
            "feature/auth/LoginScreen.kt",
            "build.gradle.kts",
        )

    @pytest.fixture
    def request_model(self):
        return ModernizationRequest(focus="Patient Cases")

    def test_accepts_valid_scope(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope()

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    def test_accepts_valid_supporting_components(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(supporting_scope=[make_component(SUPPORTING_FILE)])

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    def test_rejects_unknown_file(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(primary_scope=[make_component("feature/patientcases/UnknownFile.kt")])

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("Unknown repository file" in error for error in errors)

    @pytest.mark.parametrize(
        "component_type",
        ["directory", "module"],
    )
    def test_accepts_existing_directory(
        self,
        validator,
        snapshot,
        request_model,
        component_type,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/patientcases",
                    component_type=component_type,
                )
            ]
        )

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    @pytest.mark.parametrize(
        "component_type",
        ["directory", "module"],
    )
    def test_rejects_unknown_directory(
        self,
        validator,
        snapshot,
        request_model,
        component_type,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/unknown",
                    component_type=component_type,
                )
            ]
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("Unknown repository directory" in error for error in errors)

    def test_rejects_directory_declared_as_file(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/patientcases",
                    component_type="file",
                )
            ]
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("Unknown repository file" in error for error in errors)

    def test_rejects_file_declared_as_directory(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    PRIMARY_FILE,
                    component_type="directory",
                )
            ]
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("Unknown repository directory" in error for error in errors)

    @pytest.mark.parametrize(
        "path",
        [
            "/etc/passwd",
            "../credentials.json",
            "feature/../../secrets.txt",
            "feature/../core/Api.kt",
            "C:/Users/example/private.txt",
            r"C:\Users\example\private.txt",
            r"feature\patientcases\Screen.kt",
            "./feature/patientcases/Screen.kt",
            "feature//patientcases/Screen.kt",
            "feature/patientcases/",
            " feature/Screen.kt",
            "feature/Screen.kt ",
            "feature/\nScreen.kt",
            "feature/\x00Screen.kt",
            ".",
        ],
    )
    def test_rejects_unsafe_paths(
        self,
        validator,
        snapshot,
        request_model,
        path,
    ):
        scope = make_scope(primary_scope=[make_component(path)])

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("Invalid repository-relative path" in error for error in errors)

    def test_rejects_supporting_scope_when_not_allowed(
        self,
        validator,
        snapshot,
    ):
        request_model = ModernizationRequest(
            focus="Patient Cases",
            allow_supporting_changes=False,
        )

        scope = make_scope(supporting_scope=[make_component(SUPPORTING_FILE)])

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("Supporting components are not allowed" in error for error in errors)

    def test_accepts_empty_supporting_scope_when_not_allowed(
        self,
        validator,
        snapshot,
    ):
        request_model = ModernizationRequest(allow_supporting_changes=False)

        assert (
            validator.validate(
                snapshot,
                request_model,
                make_scope(),
            )
            == []
        )

    def test_rejects_supporting_file_inside_primary_directory(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/patientcases",
                    component_type="directory",
                )
            ],
            supporting_scope=[make_component(PRIMARY_FILE)],
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("overlap" in error for error in errors)

    def test_rejects_primary_file_inside_supporting_directory(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            supporting_scope=[
                make_component(
                    "feature",
                    component_type="directory",
                )
            ]
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("overlap" in error for error in errors)

    def test_rejects_overlapping_directories(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature",
                    component_type="directory",
                )
            ],
            supporting_scope=[
                make_component(
                    "feature/patientcases",
                    component_type="directory",
                )
            ],
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("overlap" in error for error in errors)

    def test_accepts_nested_components_in_same_scope(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/patientcases",
                    component_type="directory",
                ),
                make_component(PRIMARY_FILE),
            ]
        )

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    def test_does_not_confuse_similar_directory_names(
        self,
        validator,
        request_model,
    ):
        snapshot = make_snapshot(
            "feature/patient/Screen.kt",
            "feature/patientcases/Screen.kt",
        )

        scope = make_scope(
            primary_scope=[
                make_component(
                    "feature/patient",
                    component_type="directory",
                )
            ],
            supporting_scope=[make_component("feature/patientcases/Screen.kt")],
        )

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    def test_accepts_partially_resolved_scope(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            status="partially_resolved",
            limitations=["Shared dependencies require investigation."],
        )

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    def test_rejects_partial_scope_without_primary_components(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            status="partially_resolved",
            primary_scope=[],
            limitations=["Insufficient evidence."],
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("at least one primary component" in error for error in errors)

    @pytest.mark.parametrize(
        "status",
        ["partially_resolved", "unresolved"],
    )
    def test_incomplete_scope_requires_limitations(
        self,
        validator,
        snapshot,
        request_model,
        status,
    ):
        scope = make_scope(
            status=status,
            limitations=[],
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any("investigation limitations" in error for error in errors)

    def test_accepts_unresolved_scope(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["No reliable primary components were found."],
        )

        assert (
            validator.validate(
                snapshot,
                request_model,
                scope,
            )
            == []
        )

    @pytest.mark.parametrize(
        ("overrides", "expected_error"),
        [
            (
                {"description": "   "},
                "empty description",
            ),
            (
                {"rationale": "   "},
                "empty rationale",
            ),
            (
                {"evidence": ["", "   "]},
                "no meaningful evidence",
            ),
        ],
    )
    def test_rejects_blank_component_metadata(
        self,
        validator,
        snapshot,
        request_model,
        overrides,
        expected_error,
    ):
        scope = make_scope(primary_scope=[make_component(**overrides)])

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert any(expected_error in error for error in errors)

    def test_collects_multiple_validation_errors(
        self,
        validator,
        snapshot,
        request_model,
    ):
        scope = make_scope(
            primary_scope=[
                make_component("Unknown.kt"),
                make_component("../Outside.kt"),
            ]
        )

        errors = validator.validate(
            snapshot,
            request_model,
            scope,
        )

        assert len(errors) == 2

        assert any("Unknown repository file" in error for error in errors)

        assert any("Invalid repository-relative path" in error for error in errors)
