"""Run-local accounting for synchronous provider attempts. Never retain message payloads."""

import logging
import sqlite3
from collections.abc import Callable
from contextvars import ContextVar
from time import perf_counter
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tracers.context import register_configure_hook
from pydantic import BaseModel, Field, computed_field

from architera.llm.config import LLMSettings

TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cached_input_tokens",
    "cache_creation_tokens",
    "reasoning_tokens",
)


def _count(data, *names) -> int | None:
    if isinstance(data, dict):
        for name in names:
            value = data.get(name)
            if type(value) is int and value >= 0:
                return value
    return None


def _tokens(data) -> dict[str, int]:
    """Prefer LangChain's normalized counts. Also accept native response metadata."""
    if not isinstance(data, dict):
        return {}
    for key in ("usage_metadata", "token_usage", "usage", "usageMetadata"):
        if isinstance(data.get(key), dict):
            data = data[key]
            break
    inputs = (
        data.get("input_token_details")
        or data.get("prompt_tokens_details")
        or data.get("input_tokens_details")
    )
    outputs = (
        data.get("output_token_details")
        or data.get("completion_tokens_details")
        or data.get("output_tokens_details")
    )
    read = _count(inputs, "cache_read", "cached_tokens")
    if read is None:
        read = _count(
            data, "cache_read_input_tokens", "cached_content_token_count", "cachedContentTokenCount"
        )
    created = _count(inputs, "cache_creation")
    short = _count(inputs, "ephemeral_5m_input_tokens")
    long = _count(inputs, "ephemeral_1h_input_tokens")
    if short is not None or long is not None:
        created = (short or 0) + (long or 0)
    if created is None:
        created = _count(data, "cache_creation_input_tokens")
    reasoning = _count(outputs, "reasoning", "reasoning_tokens")
    if reasoning is None:
        reasoning = _count(data, "thoughts_token_count", "thoughtsTokenCount")

    incoming = _count(
        data, "input_tokens", "prompt_tokens", "prompt_token_count", "promptTokenCount"
    )
    if incoming is not None:
        incoming += _count(data, "tool_use_prompt_token_count", "toolUsePromptTokenCount") or 0
    if incoming is not None and (
        "cache_read_input_tokens" in data or "cache_creation_input_tokens" in data
    ):
        # Native Anthropic input excludes cache reads and writes. Normalized input includes them.
        incoming += (read or 0) + (created or 0)
    outgoing = _count(data, "output_tokens", "completion_tokens")
    if outgoing is None:
        outgoing = _count(data, "candidates_token_count", "candidatesTokenCount")
        if outgoing is not None:
            outgoing += reasoning or 0
    total = _count(data, "total_tokens", "total_token_count", "totalTokenCount")
    if total is None and incoming is not None and outgoing is not None:
        total = incoming + outgoing
    counts = (incoming, outgoing, total, read, created, reasoning)
    return {k: v for k, v in zip(TOKEN_FIELDS, counts, strict=True) if v is not None}


class _Capture(BaseCallbackHandler):
    """Observe the underlying chat result before structured parsing, once per attempt."""

    def __init__(self):
        self.tokens = {}
        self.responded = False

    def observe(self, message):
        if not self.tokens:
            self.tokens = _tokens(getattr(message, "response_metadata", None))
            self.tokens.update(_tokens(getattr(message, "usage_metadata", None)))

    def on_llm_end(self, response, **kwargs):
        self.responded = True
        self._read(response)

    def on_llm_error(self, error, **kwargs):
        if (response := kwargs.get("response")) is not None:
            self._read(response)

    def _read(self, response):
        for group in response.generations:
            for generation in group:
                self.observe(getattr(generation, "message", None))
        if not self.tokens:
            self.tokens = _tokens(response.llm_output)


_capture: ContextVar[_Capture | None] = ContextVar("architera_capture", default=None)
# LangChain propagates this local callback through bound tools and structured runnables.
register_configure_hook(_capture, inheritable=True)
stage_context: ContextVar[tuple[str, str | None]] = ContextVar(
    "usage_stage", default=("unknown", None)
)


class Totals(BaseModel):
    logical_calls: int = 0
    provider_attempts: int = 0
    successful_attempts: int = 0
    failed_attempts: int = 0
    retries: int = 0
    llm_seconds: float = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_input_tokens: int | None = None
    cache_creation_tokens: int | None = None
    reasoning_tokens: int | None = None
    reported_attempts: dict[str, int] = Field(default_factory=dict)
    estimated_cost_usd: float | None = None

    def add(
        self, capture: _Capture, retry: bool, seconds: float, rates: tuple[float, float] | None
    ):
        self.logical_calls += int(not retry)
        self.provider_attempts += 1
        self.successful_attempts += int(capture.responded)
        self.failed_attempts += int(not capture.responded)
        self.retries += int(retry)
        self.llm_seconds += seconds
        for key, value in capture.tokens.items():
            setattr(self, key, (getattr(self, key) or 0) + value)
            self.reported_attempts[key] = self.reported_attempts.get(key, 0) + 1
        if rates and all(
            self.reported_attempts.get(k) == self.provider_attempts
            for k in ("input_tokens", "output_tokens")
        ):
            self.estimated_cost_usd = (
                self.input_tokens * rates[0] + self.output_tokens * rates[1]
            ) / 1_000_000
        else:
            self.estimated_cost_usd = None

    @computed_field
    @property
    def availability(self) -> str:
        reported = self.reported_attempts.get("total_tokens", 0)
        if not reported:
            return "unknown"
        return "complete" if reported == self.provider_attempts else "partial"


class UsageReport(BaseModel):
    provider: str
    model: str
    input_usd_per_million: float | None = None
    output_usd_per_million: float | None = None
    workflow_seconds: float = 0
    prior_usage_unknown: bool = False
    overall: Totals = Field(default_factory=Totals)
    by_stage: dict[str, Totals] = Field(default_factory=dict)
    by_ticket: dict[str, Totals] = Field(default_factory=dict)

    @classmethod
    def start(cls, settings: LLMSettings, *, resume=False):
        return cls(
            provider=settings.llm_provider,
            model=settings.llm_model,
            input_usd_per_million=settings.llm_input_usd_per_million,
            output_usd_per_million=settings.llm_output_usd_per_million,
            prior_usage_unknown=resume,
        )

    def record(self, capture, retry, seconds):
        stage, ticket = stage_context.get()
        rates = None
        if self.input_usd_per_million is not None and self.output_usd_per_million is not None:
            rates = (self.input_usd_per_million, self.output_usd_per_million)
        groups = [self.overall, self.by_stage.setdefault(stage, Totals())]
        if ticket:
            groups.append(self.by_ticket.setdefault(ticket, Totals()))
        for group in groups:
            group.add(capture, retry, seconds, rates)
        if self.prior_usage_unknown:
            self.overall.estimated_cost_usd = None


class UsageSession:
    """Persist cumulative counters separately from replayable graph state."""

    def __init__(self, report: UsageReport, save: Callable[[UsageReport], None]):
        self.report = report
        self.save = save
        self.started = perf_counter()
        self.previous = report.workflow_seconds
        self.finished = False

    def finish(self):
        if not self.finished:
            self.flush()
            self.finished = True

    def flush(self):
        self.report.workflow_seconds = self.previous + (perf_counter() - self.started)
        self.save(self.report)


active_usage: ContextVar[UsageSession | None] = ContextVar("active_usage", default=None)


def invoke_attempt(invoke, retry: bool, *args, **kwargs) -> Any:
    session = active_usage.get()
    if session is None:
        return invoke(*args, **kwargs)
    capture = _Capture()
    token = _capture.set(capture)
    start = perf_counter()
    try:
        result = invoke(*args, **kwargs)
        capture.responded = True
        capture.observe(result)
        return result
    except Exception as error:
        # Some failed calls carry usage even when there is no final message.
        capture.observe(error)
        raise
    finally:
        _capture.reset(token)
        session.report.record(capture, retry, perf_counter() - start)
        try:
            session.flush()
        except (OSError, sqlite3.Error):
            # Keep the in-memory counters for the next flush. Never retry a paid call
            # because its local accounting write failed.
            logging.getLogger("architera.workflow.progress").warning(
                "Usage checkpoint write failed. Counters remain in memory."
            )
