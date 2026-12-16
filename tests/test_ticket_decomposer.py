"""Tests for LLM-powered modernization ticket decomposition."""

from unittest.mock import Mock, patch

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.planning.request import ModernizationRequest
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.draft_batch import DraftTicketBatch
from architera.ticket.decomposer import TicketDecomposer
from architera.ticket.decomposition_validator import DecompositionValidator
from test_draft_ticket_models import (
    PRIMARY_FILE,
    SUPPORTING_FILE,
    make_batch,
    make_draft,
)
from test_plan_validator import (
    make_change,
    make_coverage,
    make_plan,
    make_roadmap,
    make_scope,
)


class TestTicketDecomposer:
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
    def scope(self):
        return make_scope()

    @pytest.fixture
    def plan(self):
        return make_plan()

    @pytest.fixture
    def llm(self):
        llm = Mock(spec=BaseChatModel)
        llm.with_structured_output.return_value = Mock()
        return llm

    @pytest.fixture
    def structured_llm(self, llm):
        return llm.with_structured_output.return_value

    @pytest.fixture
    def decomposer(self, llm):
        return TicketDecomposer(llm=llm)

    @pytest.fixture(autouse=True)
    def repository_context(self):
        with patch("architera.ticket.decomposer.build_repository_context") as builder:
            builder.return_value = {
                "repository_name": "sample-android-app",
                "file_count": 150,
            }

            yield builder

    @pytest.fixture
    def inputs(self, snapshot, request_model, analysis, roadmap, scope, plan):
        return {
            "snapshot": snapshot,
            "request": request_model,
            "analysis": analysis,
            "roadmap": roadmap,
            "scope": scope,
            "plan": plan,
        }

    def test_configures_structured_output(self, llm):
        TicketDecomposer(llm=llm)

        llm.with_structured_output.assert_called_once_with(DraftTicketBatch)

    def test_uses_default_dependencies(self, decomposer):
        assert isinstance(
            decomposer.validator,
            DecompositionValidator,
        )

        assert decomposer.max_corrections == 2

    def test_accepts_injected_validator(self, llm):
        validator = Mock(spec=DecompositionValidator)

        decomposer = TicketDecomposer(
            llm=llm,
            validator=validator,
            max_corrections=1,
        )

        assert decomposer.validator is validator
        assert decomposer.max_corrections == 1

    def test_creates_llm_when_not_provided(self, llm):
        with patch(
            "architera.ticket.decomposer.create_llm",
            return_value=llm,
        ) as factory:
            decomposer = TicketDecomposer()

        factory.assert_called_once_with()

        assert decomposer.llm is llm

    @pytest.mark.parametrize("limit", [-1, -5])
    def test_rejects_negative_correction_limit(self, llm, limit):
        with pytest.raises(
            ValueError,
            match="Maximum corrections must be non-negative",
        ):
            TicketDecomposer(
                llm=llm,
                max_corrections=limit,
            )

    def test_generates_valid_batch(self, decomposer, structured_llm, inputs):
        expected_batch = make_batch()

        structured_llm.invoke.return_value = expected_batch

        result = decomposer.decompose(**inputs)

        assert result == expected_batch
        structured_llm.invoke.assert_called_once()

    @pytest.mark.parametrize("with_analysis", [False, True])
    @pytest.mark.parametrize("with_roadmap", [False, True])
    def test_optional_context(
        self, decomposer, structured_llm, inputs, with_analysis, with_roadmap
    ):
        if not with_analysis:
            del inputs["analysis"]
        if not with_roadmap:
            del inputs["roadmap"]
        ids = ["INIT-001"] if with_roadmap else []
        inputs["plan"] = make_plan(changes=[make_change(initiative_ids=ids)])
        expected = make_batch(tickets=[make_draft(initiative_ids=ids)])
        structured_llm.invoke.return_value = expected

        assert decomposer.decompose(**inputs) == expected
        structured_llm.invoke.assert_called_once()
        context = structured_llm.invoke.call_args.args[0][1].content
        assert ("<architecture_analysis>" in context) == with_analysis
        assert ('"summary":"Architecture assessment"' in context) == with_analysis
        assert ("<modernization_roadmap>" in context) == with_roadmap
        assert ("Global modernization roadmap" in context) == with_roadmap
        assert "sample-android-app" in context
        for field in ("request", "scope", "plan"):
            assert inputs[field].model_dump_json() in context

    @pytest.mark.parametrize("with_roadmap", [False, True])
    def test_invalid_plan_links_fail_before_generation(
        self, decomposer, structured_llm, inputs, with_roadmap
    ):
        if not with_roadmap:
            del inputs["roadmap"]
        inputs["plan"] = make_plan(changes=[make_change(initiative_ids=["INIT-999"])])
        with pytest.raises(ValueError, match="roadmap"):
            decomposer.decompose(**inputs)
        structured_llm.invoke.assert_not_called()

    def test_independent_corrections_share_budget(self, decomposer, structured_llm, inputs):
        del inputs["analysis"], inputs["roadmap"]
        inputs["plan"] = make_plan(changes=[make_change(initiative_ids=[])])
        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            make_batch(),
            make_batch(tickets=[make_draft(initiative_ids=[], candidate_components=["Other.kt"])]),
        ]
        with pytest.raises(ValueError, match="outside the permitted scope"):
            decomposer.decompose(**inputs)
        assert structured_llm.invoke.call_count == 3
        context = structured_llm.invoke.call_args.args[0][1].content
        assert "references unrelated initiatives" in context
        assert "<modernization_roadmap>" not in context

    def test_passes_required_context_to_llm(self, decomposer, structured_llm, inputs):
        structured_llm.invoke.return_value = make_batch()

        decomposer.decompose(**inputs)

        messages = structured_llm.invoke.call_args.args[0]

        assert len(messages) == 2
        assert isinstance(messages[0], SystemMessage)
        assert isinstance(messages[1], HumanMessage)

        assert messages[0].content

        context = messages[1].content

        expected_sections = [
            "<modernization_request>",
            "<repository_context>",
            "<architecture_analysis>",
            "<modernization_roadmap>",
            "<resolved_scope>",
            "<scoped_modernization_plan>",
        ]

        for section in expected_sections:
            assert section in context

        expected_content = [
            "Patient Cases",
            "Improve testability",
            "sample-android-app",
            "Architecture assessment",
            "Global modernization roadmap",
            PRIMARY_FILE,
            SUPPORTING_FILE,
            "CHG-001",
            "INIT-001",
        ]

        for value in expected_content:
            assert value in context

    def test_builds_repository_context(
        self,
        decomposer,
        structured_llm,
        repository_context,
        inputs,
        snapshot,
    ):
        structured_llm.invoke.return_value = make_batch()

        decomposer.decompose(**inputs)

        repository_context.assert_called_once_with(
            snapshot,
            stage="decompose_tickets",
            paths=inputs["scope"].investigation_paths(inputs["request"].allow_supporting_changes),
            budget=decomposer.budget,
        )

    def test_rejects_unresolved_scope_without_llm_call(
        self,
        decomposer,
        structured_llm,
        repository_context,
        inputs,
    ):
        inputs["scope"] = make_scope(
            status="unresolved",
            primary_scope=[],
            supporting_scope=[],
            limitations=["Insufficient evidence."],
        )

        with pytest.raises(
            ValueError,
            match="unresolved scope",
        ):
            decomposer.decompose(**inputs)

        structured_llm.invoke.assert_not_called()
        repository_context.assert_not_called()

    def test_rejects_empty_plan_without_llm_call(
        self,
        decomposer,
        structured_llm,
        repository_context,
        inputs,
    ):
        inputs["plan"] = make_plan(
            changes=[],
            success_criteria=[],
        )

        with pytest.raises(
            ValueError,
            match="empty modernization plan",
        ):
            decomposer.decompose(**inputs)

        structured_llm.invoke.assert_not_called()
        repository_context.assert_not_called()

    def test_accepts_partially_resolved_scope(self, decomposer, structured_llm, inputs):
        inputs["scope"] = make_scope(
            status="partially_resolved",
            limitations=["Shared dependencies require investigation."],
        )

        expected_batch = make_batch()

        structured_llm.invoke.return_value = expected_batch

        assert decomposer.decompose(**inputs) == expected_batch

        structured_llm.invoke.assert_called_once()

    def test_accepts_batch_with_multiple_initiatives(self, decomposer, structured_llm, inputs):
        inputs["plan"] = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                    dependencies=["CHG-001"],
                ),
            ]
        )

        expected_batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                    initiative_ids=["INIT-002"],
                    dependencies=["T01"],
                ),
            ]
        )

        structured_llm.invoke.return_value = expected_batch

        result = decomposer.decompose(**inputs)

        assert result == expected_batch
        assert result.initiative_ids == ["INIT-001", "INIT-002"]

    def test_corrects_out_of_scope_components(self, decomposer, structured_llm, inputs):
        invalid_batch = make_batch(
            tickets=[make_draft(candidate_components=["feature/auth/LoginScreen.kt"])]
        )

        valid_batch = make_batch()

        structured_llm.invoke.side_effect = [
            invalid_batch,
            valid_batch,
        ]

        result = decomposer.decompose(**inputs)

        assert result == valid_batch
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]
        context = messages[1].content

        assert "<previous_draft_batch>" in context
        assert "<validation_errors>" in context
        assert "outside the permitted scope" in context
        assert "<modernization_request>" in context
        assert "<scoped_modernization_plan>" in context

    def test_corrects_missing_planned_changes(self, decomposer, structured_llm, inputs):
        inputs["plan"] = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change("CHG-002"),
            ]
        )

        invalid_batch = make_batch()

        valid_batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                ),
            ]
        )

        structured_llm.invoke.side_effect = [
            invalid_batch,
            valid_batch,
        ]

        result = decomposer.decompose(**inputs)

        assert result == valid_batch
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "does not cover planned changes" in messages[1].content

    def test_corrects_unrelated_initiatives(self, decomposer, structured_llm, inputs):
        invalid_batch = make_batch(tickets=[make_draft(initiative_ids=["INIT-001", "INIT-999"])])

        valid_batch = make_batch()

        structured_llm.invoke.side_effect = [
            invalid_batch,
            valid_batch,
        ]

        assert decomposer.decompose(**inputs) == valid_batch

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "references unrelated initiatives" in messages[1].content

    def test_corrects_exceeded_ticket_budget(self, decomposer, structured_llm, inputs):
        inputs["request"] = ModernizationRequest(max_tickets=1)

        invalid_batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02"),
            ]
        )

        valid_batch = make_batch()

        structured_llm.invoke.side_effect = [
            invalid_batch,
            valid_batch,
        ]

        result = decomposer.decompose(**inputs)

        assert result.ticket_count == 1
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "exceeding the ticket budget" in messages[1].content

    def test_corrects_missing_ticket_dependencies(self, decomposer, structured_llm, inputs):
        inputs["plan"] = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
            ]
        )

        invalid_batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                ),
            ]
        )

        valid_batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                    dependencies=["T01"],
                ),
            ]
        )

        structured_llm.invoke.side_effect = [
            invalid_batch,
            valid_batch,
        ]

        assert decomposer.decompose(**inputs) == valid_batch

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "does not depend on all tickets" in messages[1].content

    def test_uses_scoped_task_type_over_global_advice(
        self, decomposer, structured_llm, inputs, roadmap
    ):
        roadmap.coverage = [
            make_coverage(
                ["INIT-001"],
                decision="requires_investigation",
            )
        ]

        structured_llm.invoke.return_value = make_batch()
        result = decomposer.decompose(**inputs)
        assert result.tickets[0].task_type == "implementation"
        structured_llm.invoke.assert_called_once()

    def test_corrects_blank_investigation_questions(self, decomposer, structured_llm, inputs):
        invalid_batch = make_batch(tickets=[make_draft(investigation_questions=[" "])])

        valid_batch = make_batch()

        structured_llm.invoke.side_effect = [
            invalid_batch,
            valid_batch,
        ]

        assert decomposer.decompose(**inputs) == valid_batch

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "no meaningful investigation questions" in messages[1].content

    def test_recovers_from_output_parser_error(self, decomposer, structured_llm, inputs):
        expected_batch = make_batch()

        structured_llm.invoke.side_effect = [
            OutputParserException(
                "Invalid structured output",
                llm_output="invalid json",
            ),
            expected_batch,
        ]

        result = decomposer.decompose(**inputs)

        assert result == expected_batch
        assert structured_llm.invoke.call_count == 2

        messages = structured_llm.invoke.call_args_list[1].args[0]

        assert "invalid json" in messages[1].content
        assert "Invalid structured output" in messages[1].content

    def test_shares_correction_budget_between_error_types(self, decomposer, structured_llm, inputs):
        invalid_batch = make_batch(tickets=[make_draft(candidate_components=["Unknown.kt"])])

        valid_batch = make_batch()

        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            invalid_batch,
            valid_batch,
        ]

        assert decomposer.decompose(**inputs) == valid_batch
        assert structured_llm.invoke.call_count == 3

    def test_stops_after_validation_correction_limit(self, decomposer, structured_llm, inputs):
        structured_llm.invoke.return_value = make_batch(
            tickets=[make_draft(candidate_components=["Unknown.kt"])]
        )

        with pytest.raises(
            ValueError,
            match="Ticket decomposition validation failed",
        ):
            decomposer.decompose(**inputs)

        assert structured_llm.invoke.call_count == 3

    def test_stops_after_parser_correction_limit(self, decomposer, structured_llm, inputs):
        structured_llm.invoke.side_effect = OutputParserException("Invalid structured output")

        with pytest.raises(
            ValueError,
            match="valid structured output",
        ):
            decomposer.decompose(**inputs)

        assert structured_llm.invoke.call_count == 3

    def test_stops_after_mixed_correction_limit(self, decomposer, structured_llm, inputs):
        invalid_batch = make_batch(tickets=[make_draft(candidate_components=["Unknown.kt"])])

        structured_llm.invoke.side_effect = [
            OutputParserException("Invalid output"),
            invalid_batch,
            invalid_batch,
        ]

        with pytest.raises(
            ValueError,
            match="Ticket decomposition validation failed",
        ):
            decomposer.decompose(**inputs)

        assert structured_llm.invoke.call_count == 3

    def test_zero_corrections_disables_retries(self, llm, structured_llm, inputs):
        decomposer = TicketDecomposer(
            llm=llm,
            max_corrections=0,
        )

        structured_llm.invoke.return_value = make_batch(
            tickets=[make_draft(candidate_components=["Unknown.kt"])]
        )

        with pytest.raises(
            ValueError,
            match="Ticket decomposition validation failed",
        ):
            decomposer.decompose(**inputs)

        structured_llm.invoke.assert_called_once()

    def test_rejects_unexpected_result_type(self, decomposer, structured_llm, inputs):
        structured_llm.invoke.return_value = {"title": "Unexpected result"}

        with pytest.raises(
            TypeError,
            match="Expected DraftTicketBatch",
        ):
            decomposer.decompose(**inputs)

        structured_llm.invoke.assert_called_once()

    def test_propagates_unrelated_llm_errors(self, decomposer, structured_llm, inputs):
        structured_llm.invoke.side_effect = RuntimeError("Provider unavailable")

        with pytest.raises(
            RuntimeError,
            match="Provider unavailable",
        ):
            decomposer.decompose(**inputs)

        structured_llm.invoke.assert_called_once()
