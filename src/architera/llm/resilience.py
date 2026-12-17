"""One retry budget per logical synchronous model invocation."""

import logging
import random
import time
from contextlib import suppress
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

from architera.context.budget import ContextBudgetError
from architera.llm.usage import invoke_attempt

MAX_DELAY = 30.0
TRANSIENT = {"unavailable", "rate_limit", "timeout", "network"}
logger = logging.getLogger("architera.workflow.progress")


class ProviderFailure(RuntimeError):
    """Only sanitized fields may leave the provider boundary."""

    def __init__(self, category: str, status: int | None = None, *, exhausted: bool = False):
        self.category = category
        self.status = status
        self.exhausted = exhausted
        super().__init__(category)


def classify(error: BaseException) -> ProviderFailure:
    """Follow SDK wrappers without returning error bodies, headers or URLs."""
    status = None
    names = set()
    details = []
    for _ in range(6):
        if isinstance(error, ContextBudgetError):
            return ProviderFailure("context_budget")
        if isinstance(error, ProviderFailure):
            return error
        if isinstance(error, (OutputParserException, ValidationError)):
            return ProviderFailure("structured_output")
        names.update(c.__name__ for c in type(error).__mro__)
        for code in (
            getattr(error, "status_code", None),
            getattr(error, "code", None),
            getattr(getattr(error, "response", None), "status_code", None),
        ):
            if isinstance(code, int) and 400 <= code <= 599:
                status = int(code)
                break
        if status or type(error).__module__.startswith(
            ("google.", "langchain_google", "openai", "anthropic")
        ):
            details.extend(
                str(getattr(error, k, ""))[:4096] for k in ("code", "body", "details", "message")
            )
            details.append(str(error)[:4096])
        cause = error.__cause__ or error.__context__
        if not cause:
            break
        error = cause

    text = " ".join(details).lower()
    if status == 402 or any(
        marker in text
        for marker in (
            "insufficient_quota",
            "billing_hard_limit",
            "billing disabled",
            "billing account",
            "billing issue",
            "billing limit",
            "payment required",
            "credit balance",
            "quota exhausted",
            "daily quota",
            "limit: 0",
            "quota_limit_value: 0",
            "spending limit",
            "hard_limit",
            "perday",
            "per_day",
        )
    ):
        category = "quota"
    elif (
        status in {401, 403}
        or "api_key_invalid" in text
        or names & {"AuthenticationError", "PermissionDeniedError"}
    ):
        category = "authentication"
    elif "LLMConfigurationError" in names:
        category = "configuration"
    elif status == 404 or any(
        marker in text
        for marker in (
            "model_not_found",
            "model_not_supported",
            "unsupported model",
            "model is not supported",
            "model does not exist",
            "invalid_model",
        )
    ):
        category = "model"
    elif status == 429 or names & {"RateLimitError", "GoogleRateLimitError"}:
        category = "rate_limit"
    elif status == 408 or names & {
        "TimeoutError",
        "TimeoutException",
        "APITimeoutError",
        "GoogleTimeoutError",
        "ReadTimeout",
        "ConnectTimeout",
    }:
        category = "timeout"
    elif status in {500, 502, 503, 504, 529} or names & {
        "ServiceUnavailable",
        "InternalServerError",
    }:
        category = "unavailable"
    elif status is not None or names & {"BadRequestError", "GoogleInvalidRequestError"}:
        category = "invalid_request"
    elif names & {
        "ConnectionError",
        "NetworkError",
        "APIConnectionError",
        "ConnectError",
        "RemoteProtocolError",
        "gaierror",
    }:
        category = "network"
    else:
        category = "internal"
    return ProviderFailure(category, status)


def retry_delay(error: Exception, attempt: int) -> float:
    """Honor retry-after seconds, dates and milliseconds within the wait cap."""
    delay = random.uniform(0.5, 1.0) * 2 ** min(attempt, 6)
    current: BaseException | None = error
    for _ in range(6):
        if not current:
            break
        headers = (
            getattr(getattr(current, "response", None), "headers", None)
            or getattr(current, "headers", {})
            or {}
        )
        details = getattr(current, "details", None)
        if isinstance(details, dict):
            details = details.get("error", details)
            if isinstance(details, dict):
                details = details.get("details")
        if isinstance(details, list):
            for item in details:
                if isinstance(item, dict) and isinstance(item.get("retryDelay"), str):
                    with suppress(ValueError):
                        delay = max(delay, float(item["retryDelay"].removesuffix("s")))
        value = headers.get("retry-after") or headers.get("Retry-After")
        try:
            if headers.get("retry-after-ms"):
                delay = max(delay, float(headers["retry-after-ms"]) / 1000)
            elif value:
                try:
                    delay = max(delay, float(value))
                except ValueError:
                    delay = max(
                        delay, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
                    )
        except (TypeError, ValueError, OverflowError):
            pass
        current = current.__cause__ or current.__context__
    return min(MAX_DELAY, delay)


class RetryingModel:
    """Apply the same transport policy after binding tools or response schemas."""

    def __init__(self, client: Any, retries: int):
        self.client = client
        self.retries = retries

    def bind_tools(self, *args, **kwargs) -> "RetryingModel":
        return RetryingModel(self.client.bind_tools(*args, **kwargs), self.retries)

    def with_structured_output(self, *args, **kwargs) -> "RetryingModel":
        return RetryingModel(self.client.with_structured_output(*args, **kwargs), self.retries)

    def invoke(self, *args, **kwargs) -> Any:
        for attempt in range(self.retries + 1):
            try:
                return invoke_attempt(self.client.invoke, attempt > 0, *args, **kwargs)
            except (OutputParserException, ValidationError):
                raise
            except Exception as error:
                failure = classify(error)
                if failure.category == "internal":
                    raise
                if failure.category not in TRANSIENT or attempt == self.retries:
                    failure.exhausted = failure.category in TRANSIENT
                    raise failure from error
                delay = retry_delay(error, attempt)
                logger.debug(
                    "provider_retry category=%s retry=%d delay=%.2fs",
                    failure.category,
                    attempt + 1,
                    delay,
                )
                time.sleep(delay)
