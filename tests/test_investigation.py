"""Tests for bounded evidence-grounded repository investigation."""

import json
from unittest.mock import Mock

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage

from architera.codebase.models import ReadResult
from architera.investigation.agent import InvestigationAgent
from architera.investigation.collector import EvidenceCollector
from architera.investigation.config import InvestigationConfig
from architera.investigation.toolset import build_investigation_tools
from architera.investigation.validator import InvestigationValidator
from architera.models.investigation.evidence import InvestigationFinding
from architera.models.investigation.result import (
    InvestigationAssessment,
    QuestionAnswer,
)
from test_codebase_tools import make_tools, write_file
from test_draft_ticket_models import make_draft

SOURCE_FILE = "feature/cases/Screen.kt"
QUESTION = "Which component owns presentation state?"


def make_ticket():
    return make_draft(
        candidate_components=[SOURCE_FILE],
        investigation_questions=[QUESTION],
    )


def make_read_result():
    return ReadResult(
        path=SOURCE_FILE,
        start_line=1,
        end_line=2,
        total_lines=2,
        content="class Screen\nval state = ScreenState()",
        truncated=False,
    )


def make_assessment(**overrides):
    data = {
        "summary": "Screen state is declared in the source file.",
        "findings": [
            InvestigationFinding(
                description="The source declares ScreenState.",
                relevance="Relevant to presentation architecture.",
                evidence_ids=["EV-0001"],
            )
        ],
        "question_answers": [
            QuestionAnswer(
                question=QUESTION,
                status="answered",
                answer="The screen declares presentation state.",
                evidence_ids=["EV-0001"],
            )
        ],
        "relevant_files": [SOURCE_FILE],
        "risks": [],
        "limitations": [],
        "recommendations": ["Preserve the existing state contract."],
    }

    data.update(overrides)

    return InvestigationAssessment(**data)


def make_tool_response(
    name="read_file",
    args=None,
    call_id="call-1",
):
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": (args if args is not None else {"path": SOURCE_FILE}),
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


@pytest.fixture
def codebase(tmp_path):
    write_file(
        tmp_path,
        SOURCE_FILE,
        "class Screen\nval state = ScreenState()\n",
    )

    return make_tools(
        tmp_path,
        [SOURCE_FILE],
        allowed_components=("feature/cases",),
    )


@pytest.fixture
def llm():
    model = Mock(spec=BaseChatModel)
    model.bind_tools.return_value = Mock()
    model.with_structured_output.return_value = Mock()

    return model


@pytest.fixture
def tool_model(llm):
    return llm.bind_tools.return_value


@pytest.fixture
def summary_model(llm):
    return llm.with_structured_output.return_value


class TestInvestigationConfig:
    @pytest.mark.parametrize(
        "field",
        [
            "max_model_calls",
            "max_tool_calls",
            "max_tool_output_chars",
            "max_total_output_chars",
        ],
    )
    def test_rejects_invalid_limits(self, field):
        with pytest.raises(ValueError):
            InvestigationConfig(**{field: 0})

    def test_rejects_negative_summary_corrections(self):
        with pytest.raises(ValueError):
            InvestigationConfig(max_summary_corrections=-1)


class TestEvidenceCollector:
    def test_collects_observed_source(self):
        collector = EvidenceCollector()

        evidence = collector.record_read(make_read_result())

        assert len(evidence) == 1
        assert evidence[0].id == "EV-0001"
        assert evidence[0].path == SOURCE_FILE
        assert evidence[0].start_line == 1
        assert evidence[0].end_line == 2

    def test_deduplicates_identical_evidence(self):
        collector = EvidenceCollector()

        first = collector.record_read(make_read_result())

        second = collector.record_read(make_read_result())

        assert first == second
        assert len(collector.evidence) == 1

    def test_preserves_truncation(self):
        collector = EvidenceCollector()

        result = make_read_result().model_copy(update={"truncated": True})

        evidence = collector.record_read(result)

        assert evidence[0].truncated

    def test_ignores_empty_content(self):
        collector = EvidenceCollector()

        result = make_read_result().model_copy(update={"content": ""})

        assert collector.record_read(result) == []

    def test_rolls_back_undelivered_evidence(self):
        collector = EvidenceCollector()

        checkpoint = collector.checkpoint()

        collector.record_read(make_read_result())

        collector.rollback(checkpoint)

        assert collector.evidence == []


class TestInvestigationToolset:
    def test_exposes_only_approved_tools(self, codebase):
        tools = build_investigation_tools(
            codebase,
            EvidenceCollector(),
        )

        assert {operation.name for operation in tools} == {
            "list_files",
            "read_file",
            "search_code",
            "find_references",
        }

    def test_read_file_collects_evidence(self, codebase):
        collector = EvidenceCollector()

        tools = {
            operation.name: operation
            for operation in build_investigation_tools(
                codebase,
                collector,
            )
        }

        output = tools["read_file"].invoke({"path": SOURCE_FILE})

        data = json.loads(output)

        assert data["evidence"][0]["id"] == "EV-0001"
        assert len(collector.evidence) == 1

    def test_list_files_does_not_create_source_evidence(self, codebase):
        collector = EvidenceCollector()

        tools = {
            operation.name: operation
            for operation in build_investigation_tools(
                codebase,
                collector,
            )
        }

        output = tools["list_files"].invoke({})

        assert SOURCE_FILE in output
        assert collector.evidence == []

    def test_search_creates_evidence(self, codebase):
        collector = EvidenceCollector()

        tools = {
            operation.name: operation
            for operation in build_investigation_tools(
                codebase,
                collector,
            )
        }

        output = tools["search_code"].invoke({"query": "ScreenState"})

        data = json.loads(output)

        assert len(data["evidence"]) == 1
        assert collector.evidence[0].start_line == 2


class TestInvestigationValidator:
    @pytest.fixture
    def evidence(self):
        collector = EvidenceCollector()

        return collector.record_read(make_read_result())

    def test_accepts_grounded_assessment(self, evidence):
        errors = InvestigationValidator().validate(
            make_ticket(),
            make_assessment(),
            evidence,
        )

        assert errors == []

    def test_rejects_unknown_evidence(self, evidence):
        assessment = make_assessment(
            findings=[
                InvestigationFinding(
                    description="Unsupported finding.",
                    relevance="Relevant.",
                    evidence_ids=["EV-9999"],
                )
            ]
        )

        errors = InvestigationValidator().validate(
            make_ticket(),
            assessment,
            evidence,
        )

        assert any("unknown evidence" in error for error in errors)

    def test_rejects_unobserved_files(self, evidence):
        assessment = make_assessment(relevant_files=["Unknown.kt"])

        errors = InvestigationValidator().validate(
            make_ticket(),
            assessment,
            evidence,
        )

        assert any("unobserved files" in error for error in errors)

    def test_requires_all_original_questions(self, evidence):
        assessment = make_assessment(question_answers=[])

        errors = InvestigationValidator().validate(
            make_ticket(),
            assessment,
            evidence,
        )

        assert any("every original question" in error for error in errors)

    def test_rejects_duplicate_question_answers(self, evidence):
        answer = make_assessment().question_answers[0]

        assessment = make_assessment(question_answers=[answer, answer])

        errors = InvestigationValidator().validate(
            make_ticket(),
            assessment,
            evidence,
        )

        assert any("exactly once" in error for error in errors)

    @pytest.mark.parametrize(
        "status",
        ["answered", "partially_answered"],
    )
    def test_requires_evidence_for_answers(self, evidence, status):
        assessment = make_assessment(
            question_answers=[
                QuestionAnswer(
                    question=QUESTION,
                    status=status,
                    answer="Unsupported answer.",
                    evidence_ids=[],
                )
            ]
        )

        errors = InvestigationValidator().validate(
            make_ticket(),
            assessment,
            evidence,
        )

        assert any("must reference evidence" in error for error in errors)

    def test_accepts_unanswered_question(self, evidence):
        assessment = make_assessment(
            question_answers=[
                QuestionAnswer(
                    question=QUESTION,
                    status="unanswered",
                    answer="Insufficient evidence.",
                    evidence_ids=[],
                )
            ]
        )

        errors = InvestigationValidator().validate(
            make_ticket(),
            assessment,
            evidence,
        )

        assert errors == []


class TestInvestigationAgent:
    def test_investigates_ticket(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Investigation completed."),
        ]

        summary_model.invoke.return_value = make_assessment()

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.status == "completed"
        assert result.ticket_id == "T01"
        assert result.tool_calls == 1
        assert result.model_calls == 3
        assert len(result.evidence) == 1

    def test_returns_tool_observation_to_model(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
        ]

        summary_model.invoke.return_value = make_assessment()

        InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        messages = tool_model.invoke.call_args.args[0]

        observations = [message for message in messages if isinstance(message, ToolMessage)]

        assert len(observations) == 1
        assert observations[0].tool_call_id == "call-1"
        assert "EV-0001" in observations[0].content

    def test_stops_at_model_call_limit(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.return_value = make_tool_response()

        summary_model.invoke.return_value = make_assessment()

        agent = InvestigationAgent(
            llm=llm,
            config=InvestigationConfig(max_model_calls=1),
        )

        result = agent.investigate(
            make_ticket(),
            codebase,
        )

        assert result.termination_reason == "model_call_limit"
        assert result.status == "partial"
        assert result.model_calls == 2

    def test_stops_at_tool_call_limit(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.return_value = make_tool_response()

        summary_model.invoke.return_value = make_assessment()

        agent = InvestigationAgent(
            llm=llm,
            config=InvestigationConfig(max_tool_calls=1),
        )

        result = agent.investigate(
            make_ticket(),
            codebase,
        )

        assert result.tool_calls == 1
        assert result.termination_reason == "tool_call_limit"
        assert result.status == "partial"

    def test_rejects_source_access_without_permission(self, llm, tmp_path):
        codebase = make_tools(
            tmp_path,
            [],
            allow_source_access=False,
        )

        with pytest.raises(
            ValueError,
            match="Source code access is disabled",
        ):
            InvestigationAgent(llm=llm).investigate(
                make_ticket(),
                codebase,
            )

        llm.bind_tools.assert_not_called()

    def test_requires_explicit_scope_boundaries(self, llm, tmp_path):
        codebase = make_tools(tmp_path, [])

        with pytest.raises(
            ValueError,
            match="explicit component boundaries",
        ):
            InvestigationAgent(llm=llm).investigate(
                make_ticket(),
                codebase,
            )

        llm.bind_tools.assert_not_called()

    def test_handles_unknown_tool(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(
                name="execute_command",
                args={"command": "not permitted"},
            ),
            AIMessage(content="Done."),
        ]

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.status == "insufficient_evidence"
        assert result.evidence == []
        summary_model.invoke.assert_not_called()

    def test_rejects_out_of_scope_read(self, llm, tool_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(args={"path": "../private.txt"}),
            AIMessage(content="Done."),
        ]

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.evidence == []
        assert result.status == "insufficient_evidence"

    def test_handles_no_tool_calls(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.return_value = AIMessage(content="No evidence available.")

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.tool_calls == 0
        assert result.status == "insufficient_evidence"

        assert result.assessment.question_answers[0].status == "unanswered"

        summary_model.invoke.assert_not_called()

    def test_discards_oversized_tool_evidence(self, llm, tool_model, codebase):
        tool_model.invoke.return_value = make_tool_response()

        agent = InvestigationAgent(
            llm=llm,
            config=InvestigationConfig(
                max_model_calls=1,
                max_tool_output_chars=100,
            ),
        )

        result = agent.investigate(
            make_ticket(),
            codebase,
        )

        assert result.evidence == []
        assert result.output_chars <= 100

    def test_respects_total_output_budget(self, llm, tool_model, codebase):
        tool_model.invoke.return_value = make_tool_response()

        agent = InvestigationAgent(
            llm=llm,
            config=InvestigationConfig(max_total_output_chars=1),
        )

        result = agent.investigate(
            make_ticket(),
            codebase,
        )

        assert result.output_chars <= 1

        assert result.termination_reason == "output_budget_exhausted"

        assert result.evidence == []

    def test_corrects_invalid_summary(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
        ]

        summary_model.invoke.side_effect = [
            make_assessment(relevant_files=["Unknown.kt"]),
            make_assessment(),
        ]

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.status == "completed"
        assert summary_model.invoke.call_count == 2
        assert result.model_calls == 4

    def test_recovers_from_summary_parser_error(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
        ]

        summary_model.invoke.side_effect = [
            OutputParserException("Invalid output"),
            make_assessment(),
        ]

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.status == "completed"
        assert summary_model.invoke.call_count == 2

    def test_rejects_persistently_invalid_summary(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
        ]

        summary_model.invoke.return_value = make_assessment(relevant_files=["Unknown.kt"])

        with pytest.raises(
            ValueError,
            match="Investigation assessment validation failed",
        ):
            collector = EvidenceCollector()
            collector.record_read(make_read_result())
            InvestigationAgent(llm=llm)._summarize(make_ticket(), collector)

        assert summary_model.invoke.call_count == 2
        result = InvestigationAgent(llm=llm).investigate(make_ticket(), codebase)
        assert result.status == "partial"
        assert result.evidence and not result.assessment.findings
        assert not result.assessment.relevant_files
        assert "failed validation" in result.assessment.summary
        assert "Unknown.kt" not in result.model_dump_json()

    def test_marks_unanswered_questions_as_partial(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
        ]

        summary_model.invoke.return_value = make_assessment(
            question_answers=[
                QuestionAnswer(
                    question=QUESTION,
                    status="unanswered",
                    answer="Insufficient evidence.",
                    evidence_ids=[],
                )
            ]
        )

        result = InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        assert result.status == "partial"

    def test_summary_receives_observed_evidence(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
        ]

        summary_model.invoke.return_value = make_assessment()

        InvestigationAgent(llm=llm).investigate(
            make_ticket(),
            codebase,
        )

        messages = summary_model.invoke.call_args.args[0]
        context = messages[1].content

        assert "<observed_evidence>" in context
        assert "EV-0001" in context
        assert SOURCE_FILE in context
        assert "ScreenState" in context

    def test_does_not_leak_evidence_between_tickets(self, llm, tool_model, summary_model, codebase):
        tool_model.invoke.side_effect = [
            make_tool_response(),
            AIMessage(content="Done."),
            AIMessage(content="No further evidence."),
        ]

        summary_model.invoke.return_value = make_assessment()

        agent = InvestigationAgent(llm=llm)

        first = agent.investigate(
            make_ticket(),
            codebase,
        )

        second = agent.investigate(
            make_ticket(),
            codebase,
        )

        assert len(first.evidence) == 1
        assert second.evidence == []


def test_snapshot_build_versions_and_correction(snapshot, codebase, llm, tool_model, summary_model):
    from architera.context.build_versions import build_versions

    versions = build_versions(snapshot)
    assert versions == {"gradle_version": "6.7.1", "agp_version": "4.2.2"}
    tool_model.invoke.side_effect = [make_tool_response(), AIMessage(content="done")]
    summary_model.invoke.side_effect = [
        make_assessment(summary="Gradle wrapper version is 4.2.2."),
        make_assessment(summary="Gradle 6.7.1 with AGP 4.2.2."),
    ]
    result = InvestigationAgent(llm=llm).investigate(make_ticket(), codebase, versions=versions)
    assert result.assessment.summary == "Gradle 6.7.1 with AGP 4.2.2."
    for model in (tool_model, summary_model):
        context = model.invoke.call_args.args[0][1].content
        assert '"gradle_version": "6.7.1"' in context
        assert '"agp_version": "4.2.2"' in context
    snapshot.android.configuration.agp_version = "8.0.0"
    assert "agp_version" not in build_versions(snapshot)


def test_omitted_answer_is_unknown_without_retry(llm, tool_model, summary_model, codebase):
    tool_model.invoke.side_effect = [make_tool_response(), AIMessage(content="Done.")]
    summary_model.invoke.return_value = make_assessment(question_answers=[])
    result = InvestigationAgent(llm=llm).investigate(make_ticket(), codebase)
    assert result.status == "partial"
    (answer,) = result.assessment.question_answers
    assert answer.question == QUESTION
    assert answer.status == "unanswered"
    assert answer.evidence_ids == []
    summary_model.invoke.assert_called_once()


def test_context_budget_checks_tools_and_history(llm, tool_model, codebase, monkeypatch, caplog):
    from architera.context.budget import ContextBudgetError

    caplog.set_level("DEBUG", logger="architera.workflow.progress")
    monkeypatch.setenv("CONTEXT_INPUT_BYTES", "1")
    with pytest.raises(ContextBudgetError, match="tools"):
        InvestigationAgent(llm=llm).investigate(make_ticket(), codebase)
    tool_model.invoke.assert_not_called()

    # Use the measured first turn as an exact ceiling for a second run.
    import re

    first = re.search(r"original_bytes=(\d+)", caplog.text)
    monkeypatch.setenv("CONTEXT_INPUT_BYTES", first.group(1))
    tool_model.invoke.return_value = make_tool_response()
    with pytest.raises(ContextBudgetError, match="history"):
        InvestigationAgent(llm=llm).investigate(make_ticket(), codebase)
    tool_model.invoke.assert_called_once()
    assert "ScreenState" not in caplog.text and SOURCE_FILE not in caplog.text
