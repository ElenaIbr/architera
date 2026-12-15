"""Execution budgets for targeted codebase investigation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class InvestigationConfig:
    """Bound investigation execution per ticket."""

    max_model_calls: int = 8
    max_tool_calls: int = 16
    max_tool_output_chars: int = 12000
    max_total_output_chars: int = 60000
    max_summary_corrections: int = 1

    def __post_init__(self) -> None:
        limits = (
            self.max_model_calls,
            self.max_tool_calls,
            self.max_tool_output_chars,
            self.max_total_output_chars,
        )

        if any(limit < 1 for limit in limits):
            raise ValueError("Investigation limits must be positive.")

        if self.max_summary_corrections < 0:
            raise ValueError("Summary corrections must be non-negative.")
