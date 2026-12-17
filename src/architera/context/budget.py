"""UTF-8 input budgets for local message representations, independent of tokenizers."""

import json
import logging
from collections.abc import Iterable
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from architera.knowledge.context import knowledge_variants
from architera.prompts.loader import load_prompt

logger = logging.getLogger("architera.workflow.progress")


class ContextBudget(BaseSettings):
    """Limits for one request. Repository and scoped ceilings also apply independently."""

    model_config = SettingsConfigDict(
        env_prefix="CONTEXT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )
    repository_bytes: int = Field(default=65536, gt=0)
    examples: int = Field(default=3, ge=0)
    input_bytes: int = Field(default=262144, gt=0)
    planning_bytes: int = Field(default=98304, gt=0)

    def limit(self, stage: str) -> int:
        if stage in {"resolve_scope", "generate_plan", "decompose_tickets"}:
            return min(self.planning_bytes, self.input_bytes)
        return self.input_bytes


class ContextBudgetError(ValueError):
    """No complete, safe representation fits the configured limit."""


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def size(value: str) -> int:
    return len(value.encode("utf-8"))


def report(stage: str, original: int, compacted: int, limit: int, level: int, omitted: int):
    logger.debug(
        "context stage=%s original_bytes=%d compacted_bytes=%d budget_bytes=%d level=%d omitted=%d",
        stage,
        original,
        compacted,
        limit,
        level,
        omitted,
    )


def measure(messages: list[BaseMessage], definitions: Any) -> int:
    """Count message payloads and local schemas, excluding provider-specific framing."""
    payload = [message.model_dump(mode="json", exclude_none=True) for message in messages]
    return size(compact_json({"messages": payload, "definitions": definitions}))


def tool_definitions(tools: list) -> list[dict]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.get_input_schema().model_json_schema(),
        }
        for tool in tools
    ]


def check_history(
    messages: list[BaseMessage], definitions: list[dict], budget: ContextBudget
) -> None:
    """Every investigation turn must retain its tool calls and observations intact."""
    total = measure(messages, definitions)
    report("investigate_ticket", total, total, budget.input_bytes, 0, 0)
    if total > budget.input_bytes:
        raise ContextBudgetError("Investigation history and tools exceed CONTEXT_INPUT_BYTES.")


def fit_messages(
    stage: str,
    system: str,
    variants: Iterable[tuple[str, int]],
    correction: str,
    schema: type[BaseModel],
    budget: ContextBudget,
    *,
    knowledge_context: str | None = None,
) -> list[BaseMessage]:
    """Try progressively leaner complete inputs before spending a model call."""
    limit = budget.limit(stage)
    definitions = schema.model_json_schema()
    original = 0
    for level, (context, omitted) in enumerate(variants):
        messages = [SystemMessage(content=system), HumanMessage(content=context + correction)]
        total = measure(messages, definitions)
        if level == 0:
            original = total
        if total > limit:
            continue
        # Freeze the best fitting repository view before considering optional guidance.
        if knowledge_context:
            guarded = SystemMessage(content=system + "\n\n" + load_prompt("external_knowledge"))
            for guidance, dropped in knowledge_variants(knowledge_context):
                if not guidance:
                    omitted += dropped
                    break
                candidate = [guarded, HumanMessage(content=context + guidance + correction)]
                measured = measure(candidate, definitions)
                if not dropped:
                    original += measured - total
                if measured <= limit:
                    messages, total = candidate, measured
                    omitted += dropped
                    break
        report(stage, original, total, limit, level, omitted)
        return messages
    if original:
        report(stage, original, total, limit, level, omitted)
    raise ContextBudgetError(
        f"Mandatory input for {stage} exceeds the {limit}-byte context budget."
    )
