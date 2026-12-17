"""Offline usage accounting with LangChain callbacks, fake providers and real parsers."""

import json
from unittest.mock import Mock

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.export.usage import export_usage
from architera.llm.config import LLMSettings
from architera.llm.resilience import ProviderFailure, RetryingModel
from architera.llm.usage import UsageReport, UsageSession, active_usage
from architera.workflow.progress import stage
from test_investigation import codebase as codebase

USAGE = {
    "input_tokens": 10,
    "output_tokens": 4,
    "total_tokens": 14,
    "input_token_details": {"cache_read": 3, "cache_creation": 2},
    "output_token_details": {"reasoning": 1},
}


class Chat(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=tools)


class Answer(BaseModel):
    answer: str


def response(payload=None):
    calls = (
        []
        if payload is None
        else [
            {
                "name": type(payload).__name__,
                "args": payload.model_dump(mode="json"),
                "id": "private-id",
            }
        ]
    )
    return AIMessage(
        content="private-response",
        tool_calls=calls,
        usage_metadata=USAGE,
        response_metadata={
            "headers": {"Authorization": "Bearer private-secret"},
            "token_usage": {"total_tokens": 999},
        },
    )


@pytest.fixture
def usage():
    report = UsageReport.start(
        LLMSettings(
            llm_provider="openai",
            llm_model="test-model",
            openai_api_key="private-secret",
            llm_input_usd_per_million=2,
            llm_output_usd_per_million=5,
        )
    )
    session = UsageSession(report, Mock())
    token = active_usage.set(session)
    try:
        yield report
    finally:
        active_usage.reset(token)


def test_regular_structured_and_tool_calls_are_counted_once(usage, tmp_path):
    answer = Answer(answer="private-argument")
    client = Chat(responses=[response(), response(answer), response(answer)])
    model = RetryingModel(client, 0)
    with stage("investigate_ticket", ticket_id="T01"):
        assert model.invoke("private-prompt").content == "private-response"
        assert model.bind_tools([Answer]).invoke("private-prompt").tool_calls
    with stage("refine_ticket", ticket_id="T01"):
        assert model.with_structured_output(Answer).invoke("private-prompt") == answer
    row = usage.overall
    assert row.logical_calls == row.provider_attempts == row.successful_attempts == 3
    assert row.failed_attempts == row.retries == 0
    assert (row.input_tokens, row.output_tokens, row.total_tokens) == (30, 12, 42)
    assert (row.cached_input_tokens, row.cache_creation_tokens, row.reasoning_tokens) == (9, 6, 3)
    assert row.estimated_cost_usd == pytest.approx(0.00012)
    assert usage.by_ticket["T01"] == row
    assert usage.by_stage["investigate_ticket"].logical_calls == 2
    assert usage.by_stage["refine_ticket"].total_tokens == 14
    assert row.llm_seconds > 0 and usage.workflow_seconds >= row.llm_seconds
    paths = export_usage(usage, tmp_path, (b"private-secret",))
    data = json.loads(paths[0].read_text())
    assert data["by_ticket"]["T01"]["total_tokens"] == 42
    assert data["provider"] == "openai" and data["model"] == "test-model"
    markdown = paths[1].read_text()
    assert "T01" in markdown and "investigate_ticket" in markdown and "$0.00012000" in markdown
    for path in paths:
        assert "private-" not in path.read_text() and "Authorization" not in path.read_text()


def test_correction_aggregates_structured_responses(usage, analysis, snapshot):
    invalid = analysis.model_copy(update={"area_assessments": []})
    model = RetryingModel(Chat(responses=[response(invalid), response(analysis)]), 0)
    with stage("analyze"):
        assert ArchitectureAnalyzer(model).analyze(snapshot) == analysis
    row = usage.by_stage["analyze"]
    assert row.logical_calls == row.provider_attempts == 2
    assert row.total_tokens == 28 and row.retries == 0
    assert usage.by_ticket == {}


def test_retries_failures_and_missing_usage(usage, monkeypatch):
    monkeypatch.setattr("architera.llm.resilience.time.sleep", Mock())
    provider = Mock()
    provider.invoke.side_effect = [
        TimeoutError("private-error"),
        response(),
        AIMessage(content=""),
        TimeoutError(),
        TimeoutError(),
    ]
    model = RetryingModel(provider, 1)
    with stage("refine_ticket", ticket_id="T01"):
        model.invoke([])
    with stage("refine_ticket", ticket_id="T02"):
        model.invoke([])
        with pytest.raises(ProviderFailure):
            model.invoke([])
    row = usage.overall
    assert row.logical_calls == 3 and row.provider_attempts == 5 and row.retries == 2
    assert row.failed_attempts == 3 and row.successful_attempts == 2
    assert row.total_tokens == 14 and row.reported_attempts["total_tokens"] == 1
    assert row.availability == "partial" and row.estimated_cost_usd is None
    assert usage.by_stage["refine_ticket"] == row
    assert usage.by_ticket["T02"].total_tokens is None
    assert usage.by_ticket["T02"].availability == "unknown"
    assert "private" not in usage.model_dump_json()


@pytest.mark.parametrize(
    ("provider", "metadata"),
    [
        (
            "openai",
            {
                "token_usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 4,
                    "prompt_tokens_details": {"cached_tokens": 3},
                    "completion_tokens_details": {"reasoning_tokens": 1},
                }
            },
        ),
        (
            "google_genai",
            {
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 3,
                    "thoughtsTokenCount": 1,
                    "cachedContentTokenCount": 3,
                }
            },
        ),
        (
            "anthropic",
            {
                "usage": {
                    "input_tokens": 5,
                    "output_tokens": 4,
                    "cache_read_input_tokens": 3,
                    "cache_creation_input_tokens": 2,
                }
            },
        ),
    ],
)
def test_native_metadata_without_pricing(provider, metadata):
    report = UsageReport(provider=provider, model="fake")
    token = active_usage.set(UsageSession(report, Mock()))
    try:
        model = RetryingModel(
            Chat(responses=[AIMessage(content="", response_metadata=metadata)]), 0
        )
        model.invoke("test")
    finally:
        active_usage.reset(token)
    row = report.overall
    assert (row.input_tokens, row.output_tokens, row.total_tokens) == (10, 4, 14)
    assert row.cached_input_tokens == 3 and row.estimated_cost_usd is None
    if provider == "anthropic":
        assert row.cache_creation_tokens == 2 and row.reasoning_tokens is None
    else:
        assert row.reasoning_tokens == 1 and row.cache_creation_tokens is None


def test_local_usage_write_timeout_never_retries_provider(usage):
    session = active_usage.get()
    session.save.side_effect = [TimeoutError(), None]
    provider = Mock()
    provider.invoke.return_value = response()
    RetryingModel(provider, 2).invoke([])
    provider.invoke.assert_called_once()
    session.finish()
    assert session.save.call_count == 2 and usage.overall.total_tokens == 14


def test_failed_attempt_with_reported_zero_and_missing_counts(usage):
    failure = TimeoutError("private-error")
    failure.usage_metadata = {"input_tokens": 8, "output_tokens": 0, "total_tokens": 8}
    provider = Mock()
    provider.invoke.side_effect = failure
    with pytest.raises(ProviderFailure):
        RetryingModel(provider, 0).invoke([])
    assert usage.overall.failed_attempts == 1
    assert usage.overall.total_tokens == 8 and usage.overall.output_tokens == 0
    assert usage.overall.reasoning_tokens is None


def test_structured_parse_failure_preserves_successful_provider_usage(usage):
    from pydantic import ValidationError

    msg = response(Answer(answer="private-response"))
    msg.tool_calls[0]["args"] = {}
    model = RetryingModel(Chat(responses=[msg]), 2).with_structured_output(Answer)
    with pytest.raises(ValidationError):
        model.invoke("private-prompt")
    assert usage.overall.logical_calls == usage.overall.successful_attempts == 1
    assert usage.overall.total_tokens == 14 and usage.overall.retries == 0


def test_investigation_turns_summary_and_retries_share_one_ticket(
    usage, llm, codebase, monkeypatch
):
    from architera.investigation.agent import InvestigationAgent
    from test_investigation import make_assessment, make_ticket, make_tool_response

    monkeypatch.setattr("architera.llm.resilience.time.sleep", Mock())
    tool_response = make_tool_response()
    tool_response.usage_metadata = USAGE
    llm.bind_tools.return_value.invoke.side_effect = [TimeoutError(), tool_response, response()]
    llm.with_structured_output.return_value.invoke.return_value = make_assessment()
    with stage("investigate_ticket", ticket_id="T01"):
        result = InvestigationAgent(llm=RetryingModel(llm, 1)).investigate(make_ticket(), codebase)
    row = usage.by_ticket["T01"]
    assert row == usage.overall == usage.by_stage["investigate_ticket"]
    assert row.logical_calls == result.model_calls == 3 and result.tool_calls == 1
    assert row.provider_attempts == 4 and row.retries == 1
    assert row.total_tokens == 28 and row.availability == "partial"
