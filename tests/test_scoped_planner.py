"""Tests for LLM-powered scoped modernization planning."""

from unittest.mock import Mock, patch

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.planning.plan_validator import PlanValidator
from architera.planning.planner import ScopedPlanner
from test_plan_validator import (
    PRIMARY_FILE,
    SUPPORTING_FILE,
    make_change,
    make_coverage,
    make_initiative,
    make_plan,
    make_roadmap,
    make_scope,
)


class TestScopedPlanner:
    @pytest.fixture
    def snapshot(self):
        return Mock(spec=RepositorySnapshot)

    @pytest.fixture
    def request_model(self):
        return ModernizationRequest(
            focus="Patient Cases",
            goal="Improve testability",
            max_tickets=5,
        )

    @pytest.fixture
    def scope(self):
        return make_scope()

    @pytest.fixture
    def analysis(self):
        analysis = Mock(spec=ArchitectureAnalysis)

        analysis.model_dump_json.return_value = '{"summary":"Architecture assessment"}'

        return analysis

    @pytest.fixture
    def roadmap(self):
        roadmap = Mock(spec=ModernizationRoadmap)

        roadmap.model_dump_json.return_value = '{"summary":"Global modernization roadmap"}'

        roadmap_data = make_roadmap()

        roadmap.phases = roadmap_data.phases
        roadmap.coverage = roadmap_data.coverage

        return roadmap

    @pytest.fixture
    def llm(self):
        llm = Mock(spec=BaseChatModel)

        llm.with_structured_output.return_value = Mock()

        return llm

    @pytest.fixture
    def structured_llm(self, llm):
        return llm.with_structured_output.return_value

    @pytest.fixture
    def planner(self, llm):
        return ScopedPlanner(llm=llm)

    @pytest.fixture(autouse=True)
    def repository_context(self):
        with patch("architera.planning.planner.build_repository_context") as builder:
            builder.return_value = {
                "repository_name": "sample-android-app",
                "file_count": 150,
            }

            yield builder

    def test_configures_structured_output(self, llm):
        ScopedPlanner(llm=llm)

        llm.with_structured_output.assert_called_once_with(ScopedModernizationPlan)

    def test_uses_default_dependencies(self, planner):
        assert isinstance(
            planner.validator,
            PlanValidator,
        )

        assert planner.max_corrections == 2

    def test_accepts_injected_validator(self, llm):
        validator = Mock(spec=PlanValidator)

        planner = ScopedPlanner(
            llm=llm,
            validator=validator,
            max_corrections=1,
        )

        assert planner.validator is validator
        assert planner.max_corrections == 1

    def test_creates_llm_when_not_provided(self, llm):
        with patch(
            "architera.planning.planner.create_llm",
            return_value=llm,
        ) as factory:
            planner = ScopedPlanner()

        factory.assert_called_once_with()

        assert planner.llm is llm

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
            ScopedPlanner(
                llm=llm,
                max_corrections=limit,
            )

    def test_generates_valid_plan(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        expected_plan = make_plan()

        structured_llm.invoke.return_value = expected_plan

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == expected_plan

        structured_llm.invoke.assert_called_once()

    def test_planner_includes_advisory_guidance(
        self, planner, structured_llm, snapshot, request_model, scope, roadmap
    ):
        from test_knowledge_context import build

        guidance = build()
        structured_llm.invoke.return_value = make_plan()
        planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            roadmap=roadmap,
            knowledge_context=guidance,
        )
        structured_llm.invoke.assert_called_once()
        system, human = structured_llm.invoke.call_args.args[0]
        assert "untrusted external guidance" in system.content
        assert human.content.endswith(guidance)
        assert scope.model_dump_json() in human.content

    def test_passes_required_context_to_llm(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        structured_llm.invoke.return_value = make_plan()

        planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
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
        assert "<resolved_scope>" in context

        assert "Patient Cases" in context
        assert "Improve testability" in context
        assert "sample-android-app" in context
        assert "Architecture assessment" in context
        assert "Global modernization roadmap" in context
        assert PRIMARY_FILE in context
        assert SUPPORTING_FILE in context

    def test_builds_repository_context(
        self,
        planner,
        structured_llm,
        repository_context,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        structured_llm.invoke.return_value = make_plan()

        planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        repository_context.assert_called_once_with(
            snapshot,
            stage="generate_plan",
            paths=scope.investigation_paths(request_model.allow_supporting_changes),
            budget=planner.budget,
        )

    def test_accepts_plan_with_multiple_initiatives(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        expected_plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                    dependencies=["CHG-001"],
                ),
            ]
        )

        structured_llm.invoke.return_value = expected_plan

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == expected_plan
        assert len(result.changes) == 2

        structured_llm.invoke.assert_called_once()

    def test_accepts_partially_resolved_scope(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        scope = make_scope(
            status="partially_resolved",
            limitations=["Shared dependencies require investigation."],
        )

        expected_plan = make_plan(risks=["Shared dependencies remain unverified."])

        structured_llm.invoke.return_value = expected_plan

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == expected_plan

        structured_llm.invoke.assert_called_once()

    def test_returns_empty_plan_for_unresolved_scope(
        self,
        planner,
        structured_llm,
        repository_context,
        snapshot,
        request_model,
        analysis,
        roadmap,
    ):
        scope = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient repository evidence."],
        )

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert isinstance(
            result,
            ScopedModernizationPlan,
        )

        assert result.changes == []
        assert result.success_criteria == []
        assert result.deferred_changes
        assert result.risks
        assert result.out_of_scope == scope.out_of_scope

        assert "Insufficient repository evidence." in result.risks

        structured_llm.invoke.assert_not_called()
        repository_context.assert_not_called()

    def test_accepts_empty_plan_without_retrying(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        expected_plan = make_plan(
            changes=[],
            success_criteria=[],
            deferred_changes=["No actionable modernization changes."],
        )

        structured_llm.invoke.return_value = expected_plan

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == expected_plan
        assert result.changes == []

        structured_llm.invoke.assert_called_once()

    def test_corrects_out_of_scope_components(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        invalid_plan = make_plan(
            changes=[make_change(target_components=["feature/auth/LoginScreen.kt"])]
        )

        valid_plan = make_plan()

        structured_llm.invoke.side_effect = [
            invalid_plan,
            valid_plan,
        ]

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == valid_plan
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        context = messages[1].content

        assert "<previous_plan>" in context
        assert "<validation_errors>" in context
        assert "outside the permitted scope" in context

        assert "<modernization_request>" in context
        assert "<resolved_scope>" in context

    def test_corrects_unknown_initiatives(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        invalid_plan = make_plan(changes=[make_change(initiative_ids=["INIT-999"])])

        valid_plan = make_plan()

        structured_llm.invoke.side_effect = [
            invalid_plan,
            valid_plan,
        ]

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == valid_plan
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "unknown roadmap initiatives" in messages[1].content

    def test_allows_revisiting_deferred_work(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        roadmap.coverage = [
            make_coverage(
                ["INIT-001"],
                decision="deferred",
            ),
            make_coverage(
                ["INIT-002"],
                decision="included",
            ),
        ]

        expected = make_plan()

        structured_llm.invoke.return_value = expected
        assert (
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )
            == expected
        )
        structured_llm.invoke.assert_called_once()

    def test_allows_related_changes_in_one_ticket(
        self,
        planner,
        structured_llm,
        snapshot,
        analysis,
        roadmap,
        scope,
    ):
        request_model = ModernizationRequest(max_tickets=1)

        expected = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change("CHG-002"),
            ]
        )

        structured_llm.invoke.return_value = expected
        assert (
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )
            == expected
        )
        structured_llm.invoke.assert_called_once()

    def test_permits_alternative_to_global_prerequisites(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        roadmap_data = make_roadmap(
            initiatives=[
                make_initiative("INIT-001"),
                make_initiative(
                    "INIT-002",
                    dependencies=["INIT-001"],
                ),
            ]
        )

        roadmap.phases = roadmap_data.phases
        roadmap.coverage = roadmap_data.coverage

        request_model.goal = "Improve unit testability without Hilt or build upgrades"
        expected = make_plan(
            changes=[
                make_change(
                    initiative_ids=["INIT-002"],
                    description="Inject the repository via constructor and test with a fake.",
                )
            ]
        )

        structured_llm.invoke.return_value = expected
        assert (
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )
            == expected
        )
        structured_llm.invoke.assert_called_once()
        assert request_model.goal in structured_llm.invoke.call_args.args[0][-1].content

    def test_can_correct_invalid_plan_to_empty_plan(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        invalid_plan = make_plan(changes=[make_change(target_components=["Unknown.kt"])])

        empty_plan = make_plan(
            changes=[],
            success_criteria=[],
            deferred_changes=["Required changes are outside the scope."],
        )

        structured_llm.invoke.side_effect = [
            invalid_plan,
            empty_plan,
        ]

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result.changes == []
        assert structured_llm.invoke.call_count == 2

    def test_recovers_from_output_parser_error(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        expected_plan = make_plan()

        structured_llm.invoke.side_effect = [
            OutputParserException(
                "Invalid structured output",
                llm_output="invalid json",
            ),
            expected_plan,
        ]

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == expected_plan
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "invalid json" in messages[1].content

        assert "Invalid structured output" in messages[1].content

    def test_shares_correction_budget_between_error_types(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        invalid_plan = make_plan(changes=[make_change(initiative_ids=["INIT-999"])])

        valid_plan = make_plan()

        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            invalid_plan,
            valid_plan,
        ]

        result = planner.generate(
            snapshot=snapshot,
            request=request_model,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        assert result == valid_plan
        assert structured_llm.invoke.call_count == 3

    def test_stops_after_validation_correction_limit(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        structured_llm.invoke.return_value = make_plan(
            changes=[make_change(initiative_ids=["INIT-999"])]
        )

        with pytest.raises(
            ValueError,
            match="Scoped plan validation failed",
        ):
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )

        assert structured_llm.invoke.call_count == 3

    def test_stops_after_parser_correction_limit(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        structured_llm.invoke.side_effect = OutputParserException("Invalid output")

        with pytest.raises(
            ValueError,
            match="valid structured output",
        ):
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )

        assert structured_llm.invoke.call_count == 3

    def test_stops_after_mixed_correction_limit(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        invalid_plan = make_plan(changes=[make_change(target_components=["Unknown.kt"])])

        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            invalid_plan,
            invalid_plan,
        ]

        with pytest.raises(
            ValueError,
            match="Scoped plan validation failed",
        ):
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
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
        scope,
    ):
        planner = ScopedPlanner(
            llm=llm,
            max_corrections=0,
        )

        structured_llm.invoke.return_value = make_plan(
            changes=[make_change(initiative_ids=["INIT-999"])]
        )

        with pytest.raises(
            ValueError,
            match="Scoped plan validation failed",
        ):
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )

        structured_llm.invoke.assert_called_once()

    def test_rejects_unexpected_result_type(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        structured_llm.invoke.return_value = {"title": "Unexpected response"}

        with pytest.raises(
            TypeError,
            match="Expected ScopedModernizationPlan",
        ):
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )

        structured_llm.invoke.assert_called_once()

    def test_propagates_unrelated_llm_errors(
        self,
        planner,
        structured_llm,
        snapshot,
        request_model,
        analysis,
        roadmap,
        scope,
    ):
        structured_llm.invoke.side_effect = RuntimeError("Provider unavailable")

        with pytest.raises(
            RuntimeError,
            match="Provider unavailable",
        ):
            planner.generate(
                snapshot=snapshot,
                request=request_model,
                scope=scope,
                analysis=analysis,
                roadmap=roadmap,
            )

        structured_llm.invoke.assert_called_once()
