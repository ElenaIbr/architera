"""Offline transport, budget and error classification checks."""

from unittest.mock import Mock

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage

from architera.investigation.agent import InvestigationAgent
from architera.llm.resilience import ProviderFailure, RetryingModel, classify, retry_delay
from test_investigation import codebase as codebase
from test_investigation import make_assessment, make_ticket, make_tool_response


class Failure(Exception):
    def __init__(self, status, reason="private-error", headers=None):
        self.status_code = status
        self.headers = headers or {}
        super().__init__(reason)


@pytest.fixture
def delays(monkeypatch):
    waits = []
    monkeypatch.setattr("architera.llm.resilience.time.sleep", waits.append)
    monkeypatch.setattr("architera.llm.resilience.random.uniform", lambda low, high: high)
    return waits


@pytest.mark.parametrize(
    "error,category",
    [
        (Failure(503), "unavailable"),
        (Failure(502), "unavailable"),
        (Failure(429, "quota exceeded for metric requests per minute"), "rate_limit"),
        (
            Failure(
                429,
                "You exceeded your current quota, check your plan and "
                "billing details. RequestsPerMinute",
            ),
            "rate_limit",
        ),
        (ConnectionError(), "network"),
        (TimeoutError(), "timeout"),
        (Failure(408), "timeout"),
    ],
)
def test_bounded_retries(error, category, delays):
    client = Mock()
    client.invoke.side_effect = error
    with pytest.raises(ProviderFailure) as caught:
        RetryingModel(client, 2).invoke([])
    assert caught.value.exhausted and caught.value.category == category
    assert caught.value.__cause__ is error and "private-error" not in str(caught.value)
    assert client.invoke.call_count == 3 and delays == [1, 2]


@pytest.mark.parametrize(
    "status,reason,category",
    [
        (401, "invalid", "authentication"),
        (403, "invalid", "authentication"),
        (400, "invalid", "invalid_request"),
        (404, "missing", "model"),
        (429, "insufficient_quota", "quota"),
        (429, "daily quota", "quota"),
        (429, "Quota exceeded for metric requests, limit: 0", "quota"),
        (402, "billing", "quota"),
        (400, "credit balance too low", "quota"),
    ],
)
def test_permanent(status, reason, category, delays):
    client = Mock()
    client.invoke.side_effect = Failure(status, reason)
    with pytest.raises(ProviderFailure) as caught:
        RetryingModel(client, 2).invoke([])
    assert caught.value.category == category and not caught.value.exhausted
    client.invoke.assert_called_once()
    assert not delays


@pytest.mark.parametrize(
    "error,category",
    [(RuntimeError(), "internal"), (OutputParserException("invalid"), "structured_output")],
)
def test_non_transport(error, category, delays):
    client = Mock()
    client.invoke.side_effect = error
    with pytest.raises(type(error)):
        RetryingModel(client, 2).invoke([])
    assert classify(error).category == category
    assert not delays


def test_retry_hints(delays):
    inner = Failure(503, headers={"Retry-After": "120"})
    outer = RuntimeError()
    outer.__cause__ = inner
    assert classify(outer).status == 503
    assert retry_delay(outer, 0) == 30
    inner.headers = {"retry-after-ms": "5000"}
    assert retry_delay(outer, 0) == 5
    inner.details = {"error": {"details": [{"retryDelay": "7s"}]}}
    assert retry_delay(outer, 0) == 7


def test_logical_budget(llm, codebase, delays):
    llm.bind_tools.return_value.invoke.side_effect = [
        Failure(503),
        make_tool_response(),
        AIMessage(content="done"),
    ]
    llm.with_structured_output.return_value.invoke.side_effect = [TimeoutError(), make_assessment()]
    result = InvestigationAgent(llm=RetryingModel(llm, 1)).investigate(make_ticket(), codebase)
    assert result.model_calls == 3 and result.tool_calls == 1
    assert delays == [1, 1]
