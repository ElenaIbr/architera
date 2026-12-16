"""Tests for LLM-powered modernization scope resolution."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import (
    ResolvedScope,
    ScopeComponent,
)
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.planning.discovery import CandidateDiscovery
from architera.planning.resolver import ScopeResolver
from architera.planning.validator import ScopeValidator

PRIMARY_FILE = "feature/patientcases/PatientCasesScreen.kt"
SUPPORTING_FILE = "core/navigation/ChatNavigator.kt"


def make_component(
    path: str = PRIMARY_FILE,
) -> ScopeComponent:
    return ScopeComponent(
        path=path,
        component_type="file",
        description="Relevant Patient Cases component.",
        rationale="Required for focused modernization.",
        evidence=["Identified in repository metadata."],
    )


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


class TestScopeResolver:
    @pytest.fixture
    def snapshot(self):
        snapshot = Mock(spec=RepositorySnapshot, android=None)

        snapshot.files = [
            SimpleNamespace(path=PRIMARY_FILE),
            SimpleNamespace(path=SUPPORTING_FILE),
            SimpleNamespace(path="feature/auth/LoginScreen.kt"),
        ]

        return snapshot

    @pytest.fixture
    def analysis(self):
        analysis = Mock(spec=ArchitectureAnalysis)

        analysis.model_dump_json.return_value = '{"summary":"Architecture assessment"}'

        return analysis

    @pytest.fixture
    def roadmap(self):
        roadmap = Mock(spec=ModernizationRoadmap)

        roadmap.model_dump_json.return_value = '{"summary":"Global modernization roadmap"}'

        return roadmap

    @pytest.fixture
    def request_model(self):
        return ModernizationRequest(
            focus="Patient Cases",
            goal="Improve testability",
            max_tickets=5,
        )

    @pytest.fixture
    def llm(self):
        llm = Mock(spec=BaseChatModel)

        llm.with_structured_output.return_value = Mock()

        return llm

    @pytest.fixture
    def structured_llm(self, llm):
        return llm.with_structured_output.return_value

    @pytest.fixture
    def resolver(self, llm):
        return ScopeResolver(llm=llm)

    @pytest.fixture(autouse=True)
    def repository_context(self):
        with patch("architera.planning.resolver.build_repository_context") as builder:
            builder.return_value = {
                "repository_name": "sample-android-app",
                "file_count": 3,
            }

            yield builder

    def test_configures_structured_output(self, llm):
        ScopeResolver(llm=llm)

        llm.with_structured_output.assert_called_once_with(ResolvedScope)

    def test_uses_default_dependencies(self, resolver):
        assert isinstance(
            resolver.discovery,
            CandidateDiscovery,
        )

        assert isinstance(
            resolver.validator,
            ScopeValidator,
        )

        assert resolver.max_candidates == 100
        assert resolver.max_corrections == 2

    def test_accepts_injected_dependencies(self, llm):
        discovery = Mock(spec=CandidateDiscovery)
        validator = Mock(spec=ScopeValidator)

        resolver = ScopeResolver(
            llm=llm,
            discovery=discovery,
            validator=validator,
            max_candidates=20,
            max_corrections=1,
        )

        assert resolver.discovery is discovery
        assert resolver.validator is validator
        assert resolver.max_candidates == 20
        assert resolver.max_corrections == 1

    def test_creates_llm_when_not_provided(self, llm):
        with patch(
            "architera.planning.resolver.create_llm",
            return_value=llm,
        ) as factory:
            resolver = ScopeResolver()

        factory.assert_called_once_with()

        assert resolver.llm is llm

    @pytest.mark.parametrize(
        "limit",
        [0, -1],
    )
    def test_rejects_invalid_candidate_limit(
        self,
        llm,
        limit,
    ):
        with pytest.raises(
            ValueError,
            match="Maximum candidates must be positive",
        ):
            ScopeResolver(
                llm=llm,
                max_candidates=limit,
            )

    @pytest.mark.parametrize(
        "limit",
        [-1, -5],
    )
    def test_rejects_negative_correction_limit(
        self,
        llm,
        limit,
    ):
        with pytest.raises(
            ValueError,
            match="Maximum corrections must be non-negative",
        ):
            ScopeResolver(
                llm=llm,
                max_corrections=limit,
            )

    def test_resolves_valid_scope(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        expected_scope = make_scope()

        structured_llm.invoke.return_value = expected_scope

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result == expected_scope

        structured_llm.invoke.assert_called_once()

    def test_passes_required_context_to_llm(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        structured_llm.invoke.return_value = make_scope()

        resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        messages = structured_llm.invoke.call_args.args[0]

        assert len(messages) == 2
        assert isinstance(messages[0], SystemMessage)
        assert isinstance(messages[1], HumanMessage)

        assert messages[0].content

        context = messages[1].content

        assert "<modernization_request>" in context
        assert "<repository_context>" in context
        assert "<architecture_analysis>" in context
        assert "<modernization_roadmap>" in context
        assert "<candidate_components>" in context

        assert "Patient Cases" in context
        assert "Improve testability" in context
        assert "sample-android-app" in context
        assert "Architecture assessment" in context
        assert "Global modernization roadmap" in context
        assert PRIMARY_FILE in context

    def test_uses_explicit_focus_for_discovery(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        resolver.discovery = Mock(spec=CandidateDiscovery)
        resolver.discovery.discover.return_value = []

        structured_llm.invoke.return_value = make_scope()

        resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        resolver.discovery.discover.assert_called_once_with(
            snapshot=snapshot,
            focus="Patient Cases",
            max_candidates=100,
        )

    def test_uses_goal_when_focus_is_missing(
        self,
        resolver,
        structured_llm,
        snapshot,
        analysis,
        roadmap,
    ):
        resolver.discovery = Mock(spec=CandidateDiscovery)
        resolver.discovery.discover.return_value = []

        request_model = ModernizationRequest(goal="Migrate to Compose")

        structured_llm.invoke.return_value = make_scope()

        resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        resolver.discovery.discover.assert_called_once_with(
            snapshot=snapshot,
            focus="Migrate to Compose",
            max_candidates=100,
        )

    def test_uses_prioritized_initiative_in_automatic_mode(
        self,
        resolver,
        structured_llm,
        snapshot,
        analysis,
        roadmap,
    ):
        resolver.prioritizer = Mock()

        resolver.prioritizer.select_next.return_value = SimpleNamespace(
            title="Improve Patient Cases architecture"
        )

        resolver.discovery = Mock(spec=CandidateDiscovery)
        resolver.discovery.discover.return_value = []

        structured_llm.invoke.return_value = make_scope()

        resolver.resolve(
            snapshot,
            ModernizationRequest(),
            analysis,
            roadmap,
        )

        resolver.prioritizer.select_next.assert_called_once_with(roadmap)

        resolver.discovery.discover.assert_called_once_with(
            snapshot=snapshot,
            focus="Improve Patient Cases architecture",
            max_candidates=100,
        )

    def test_skips_discovery_when_no_focus_is_available(
        self,
        resolver,
        structured_llm,
        snapshot,
        analysis,
        roadmap,
    ):
        resolver.prioritizer = Mock()
        resolver.prioritizer.select_next.return_value = None

        resolver.discovery = Mock(spec=CandidateDiscovery)

        expected_scope = make_scope(
            status="unresolved",
            primary_scope=[],
            limitations=["No actionable scope identified."],
        )

        structured_llm.invoke.return_value = expected_scope

        result = resolver.resolve(
            snapshot,
            ModernizationRequest(),
            analysis,
            roadmap,
        )

        resolver.discovery.discover.assert_not_called()

        assert result == expected_scope

    def test_respects_configured_candidate_limit(
        self,
        llm,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        discovery = Mock(spec=CandidateDiscovery)
        discovery.discover.return_value = []

        resolver = ScopeResolver(
            llm=llm,
            discovery=discovery,
            max_candidates=10,
        )

        structured_llm.invoke.return_value = make_scope()

        resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        discovery.discover.assert_called_once_with(
            snapshot=snapshot,
            focus="Patient Cases",
            max_candidates=10,
        )

    def test_corrects_invalid_repository_paths(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        invalid_scope = make_scope(primary_scope=[make_component("UnknownFile.kt")])

        valid_scope = make_scope()

        structured_llm.invoke.side_effect = [
            invalid_scope,
            valid_scope,
        ]

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result == valid_scope
        assert structured_llm.invoke.call_count == 2

        correction_messages = structured_llm.invoke.call_args_list[1].args[0]

        correction_context = correction_messages[1].content

        assert "<previous_scope>" in correction_context
        assert "<validation_errors>" in correction_context
        assert "Unknown repository file" in correction_context
        assert "UnknownFile.kt" in correction_context

        # The original context must remain available.
        assert "<modernization_request>" in correction_context
        assert "<candidate_components>" in correction_context

    def test_corrects_disallowed_supporting_scope(
        self,
        resolver,
        structured_llm,
        snapshot,
        analysis,
        roadmap,
    ):
        request_model = ModernizationRequest(
            focus="Patient Cases",
            allow_supporting_changes=False,
        )

        invalid_scope = make_scope(supporting_scope=[make_component(SUPPORTING_FILE)])

        valid_scope = make_scope()

        structured_llm.invoke.side_effect = [
            invalid_scope,
            valid_scope,
        ]

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result.supporting_scope == []
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "Supporting components are not allowed" in messages[1].content

    def test_recovers_from_output_parser_error(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        valid_scope = make_scope()

        structured_llm.invoke.side_effect = [
            OutputParserException(
                "Invalid structured output",
                llm_output="invalid json",
            ),
            valid_scope,
        ]

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result == valid_scope
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "invalid json" in messages[1].content

        assert "Invalid structured output" in messages[1].content

    def test_shares_correction_budget_between_error_types(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        invalid_scope = make_scope(primary_scope=[make_component("Unknown.kt")])

        valid_scope = make_scope()

        structured_llm.invoke.side_effect = [
            OutputParserException(
                "Invalid response",
                llm_output="invalid json",
            ),
            invalid_scope,
            valid_scope,
        ]

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result == valid_scope
        assert structured_llm.invoke.call_count == 3

    def test_stops_after_validation_correction_limit(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        structured_llm.invoke.return_value = make_scope(
            primary_scope=[make_component("Unknown.kt")]
        )

        with pytest.raises(
            ValueError,
            match="Scope validation failed",
        ):
            resolver.resolve(
                snapshot,
                request_model,
                analysis,
                roadmap,
            )

        assert structured_llm.invoke.call_count == 3

    def test_stops_after_parser_correction_limit(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        structured_llm.invoke.side_effect = OutputParserException("Invalid structured output")

        with pytest.raises(
            ValueError,
            match="valid structured output",
        ):
            resolver.resolve(
                snapshot,
                request_model,
                analysis,
                roadmap,
            )

        assert structured_llm.invoke.call_count == 3

    def test_stops_after_mixed_correction_limit(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        invalid_scope = make_scope(primary_scope=[make_component("Unknown.kt")])

        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            invalid_scope,
            invalid_scope,
        ]

        with pytest.raises(
            ValueError,
            match="Scope validation failed",
        ):
            resolver.resolve(
                snapshot,
                request_model,
                analysis,
                roadmap,
            )

        assert structured_llm.invoke.call_count == 3

    def test_zero_corrections_disables_retries(
        self,
        llm,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        resolver = ScopeResolver(
            llm=llm,
            max_corrections=0,
        )

        structured_llm.invoke.return_value = make_scope(
            primary_scope=[make_component("Unknown.kt")]
        )

        with pytest.raises(
            ValueError,
            match="Scope validation failed",
        ):
            resolver.resolve(
                snapshot,
                request_model,
                analysis,
                roadmap,
            )

        structured_llm.invoke.assert_called_once()

    def test_rejects_unexpected_result_type(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        structured_llm.invoke.return_value = {"name": "Patient Cases"}

        with pytest.raises(
            TypeError,
            match="Expected ResolvedScope",
        ):
            resolver.resolve(
                snapshot,
                request_model,
                analysis,
                roadmap,
            )

        structured_llm.invoke.assert_called_once()

    def test_propagates_unrelated_llm_errors(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        structured_llm.invoke.side_effect = RuntimeError("Provider unavailable")

        with pytest.raises(
            RuntimeError,
            match="Provider unavailable",
        ):
            resolver.resolve(
                snapshot,
                request_model,
                analysis,
                roadmap,
            )

        structured_llm.invoke.assert_called_once()

    def test_accepts_partially_resolved_scope(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        expected_scope = make_scope(
            status="partially_resolved",
            limitations=["Shared dependencies require investigation."],
        )

        structured_llm.invoke.return_value = expected_scope

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result == expected_scope
        assert result.status == "partially_resolved"

        structured_llm.invoke.assert_called_once()

    def test_accepts_unresolved_scope_without_retrying(
        self,
        resolver,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        expected_scope = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient evidence to resolve the scope."],
        )

        structured_llm.invoke.return_value = expected_scope

        result = resolver.resolve(
            snapshot,
            request_model,
            analysis,
            roadmap,
        )

        assert result == expected_scope
        assert result.status == "unresolved"

        structured_llm.invoke.assert_called_once()


@pytest.mark.parametrize("allowed", [True, False])
def test_android_supporting_candidates(snapshot, analysis, roadmap, llm, allowed):
    import json

    from architera.codebase.policy import AccessPolicy
    from architera.context.budget import ContextBudget

    snapshot.files.append(
        snapshot.files[0].model_copy(update={"path": "private/.aws/settings.gradle"})
    )
    context = ScopeResolver(llm=llm)._build_context(
        snapshot,
        ModernizationRequest(focus="Gradle modernization", allow_supporting_changes=allowed),
        analysis,
        roadmap,
    )
    data = json.loads(
        next(context.variants(ContextBudget()))[0]
        .split("<candidate_components>")[1]
        .split("</candidate_components>")[0]
    )
    paths = data["supporting_candidates"]
    assert all(AccessPolicy().permits_path(c["path"]) for c in data["candidates"])
    assert "settings.gradle" in paths
    assert "gradle/wrapper/gradle-wrapper.properties" in paths
    assert "app/src/main/AndroidManifest.xml" in paths
    assert any(p.endswith("MyApplication.kt") for p in paths)
    assert set(paths) <= {f.path for f in snapshot.files if AccessPolicy().permits_path(f.path)}


@pytest.mark.parametrize(
    "path", ["../outside.kt", "private/.env", "missing.kt", PRIMARY_FILE, "shared/Contract.kt"]
)
def test_validate_investigation_files(snapshot, path):
    snapshot.files = [
        snapshot.files[0].model_copy(update={"path": item})
        for item in [PRIMARY_FILE, "private/.env", "shared/Contract.kt"]
    ]
    scope = make_scope(investigation_files=[path])
    errors = ScopeValidator().validate(
        snapshot, ModernizationRequest(allow_supporting_changes=False), scope
    )
    assert bool(errors) == (path != "shared/Contract.kt")
