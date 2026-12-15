"""Evaluation models for scoped modernization tickets."""

from typing import Literal

from pydantic import BaseModel, Field


class EvidenceReference(BaseModel):
    """Reference to evidence collected for a particular ticket."""

    ticket_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)


class SemanticIssue(BaseModel):
    """An issue identified during semantic evaluation."""

    ticket_ids: list[str]

    category: Literal[
        "grounding",
        "scope",
        "completeness",
        "implementability",
        "testability",
        "compatibility",
        "dependency",
        "duplication",
        "conflict",
        "readiness",
    ]

    severity: Literal[
        "error",
        "warning",
        "info",
    ]

    description: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)

    action: Literal[
        "revise_ticket",
        "reinvestigate",
        "human_review",
        "none",
    ]

    evidence_references: list[EvidenceReference]


class EvaluationIssue(SemanticIssue):
    """An issue with trusted evaluation source metadata."""

    source: Literal[
        "deterministic",
        "semantic",
    ]


class SemanticAssessment(BaseModel):
    """Structured output produced by a semantic evaluator."""

    summary: str = Field(min_length=1)
    issues: list[SemanticIssue]
    strengths: list[str]
    limitations: list[str]


class IndividualEvaluationResult(BaseModel):
    """Evaluation of one refined engineering ticket."""

    ticket_id: str
    summary: str

    issues: list[EvaluationIssue]
    strengths: list[str]
    limitations: list[str]

    semantic_evaluated: bool

    @property
    def error_count(self) -> int:
        return sum(issue.severity == "error" for issue in self.issues)

    @property
    def warning_count(self) -> int:
        return sum(issue.severity == "warning" for issue in self.issues)

    @property
    def passed(self) -> bool:
        return self.semantic_evaluated and self.error_count == 0


class BatchEvaluationResult(BaseModel):
    """Evaluation of an entire scoped modernization iteration."""

    summary: str

    ticket_evaluations: list[IndividualEvaluationResult]

    issues: list[EvaluationIssue]
    strengths: list[str]
    limitations: list[str]

    semantic_evaluated: bool

    @property
    def all_issues(self) -> list[EvaluationIssue]:
        return [
            *self.issues,
            *[issue for evaluation in self.ticket_evaluations for issue in evaluation.issues],
        ]

    @property
    def error_count(self) -> int:
        return sum(issue.severity == "error" for issue in self.all_issues)

    @property
    def warning_count(self) -> int:
        return sum(issue.severity == "warning" for issue in self.all_issues)

    @property
    def passed(self) -> bool:
        return (
            self.semantic_evaluated
            and bool(self.ticket_evaluations)
            and all(evaluation.passed for evaluation in self.ticket_evaluations)
            and self.error_count == 0
        )

    @property
    def tickets_requiring_revision(self) -> list[str]:
        return sorted(
            {
                ticket_id
                for issue in self.all_issues
                if issue.severity == "error" and issue.action == "revise_ticket"
                for ticket_id in issue.ticket_ids
            }
        )

    @property
    def tickets_requiring_investigation(self) -> list[str]:
        return sorted(
            {
                ticket_id
                for issue in self.all_issues
                if issue.severity == "error" and issue.action == "reinvestigate"
                for ticket_id in issue.ticket_ids
            }
        )

    @property
    def requires_human_review(self) -> bool:
        return any(
            issue.severity == "error" and issue.action == "human_review"
            for issue in self.all_issues
        )

    def feedback_for(
        self,
        ticket_id: str,
    ) -> list[EvaluationIssue]:
        """Return ticket-specific and batch-wide feedback."""
        return [
            issue
            for issue in self.all_issues
            if not issue.ticket_ids or ticket_id in issue.ticket_ids
        ]
