"""Data models for modernization ticket quality evaluation."""

from typing import Literal

from pydantic import BaseModel, Field


class EvaluationIssue(BaseModel):
    """Represents an identified ticket quality issue."""

    ticket_id: str | None = Field(
        description="Affected ticket identifier, or null for batch-level issues."
    )

    source: Literal["deterministic", "semantic"] = Field(
        description="Evaluation mechanism that identified the issue."
    )

    category: str = Field(description="Category of the identified quality issue.")

    severity: Literal["error", "warning", "info"] = Field(
        description="Severity of the identified issue."
    )

    description: str = Field(description="Explanation of the identified problem.")

    recommendation: str = Field(description="Suggested correction or improvement.")

    evidence: list[str] = Field(description="Facts supporting the identified issue.")


class EvaluationResult(BaseModel):
    """Represents the combined result of ticket quality evaluation."""

    initiative_id: str = Field(description="Identifier of the evaluated modernization initiative.")

    summary: str = Field(description="Overview of the evaluation results.")

    issues: list[EvaluationIssue] = Field(
        description="Issues identified during quality evaluation."
    )

    strengths: list[str] = Field(description="Positive observations about the generated tickets.")

    limitations: list[str] = Field(description="Limitations and uncertainties of the evaluation.")

    @property
    def passed(self) -> bool:
        """Return whether the evaluation contains no blocking errors."""
        return not any(issue.severity == "error" for issue in self.issues)

    @property
    def error_count(self) -> int:
        """Return the number of blocking errors."""
        return sum(issue.severity == "error" for issue in self.issues)

    @property
    def warning_count(self) -> int:
        """Return the number of warnings."""
        return sum(issue.severity == "warning" for issue in self.issues)
