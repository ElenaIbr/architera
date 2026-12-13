"""Semantic and deterministic evaluation integration."""

import pytest

from architera.evaluation.evaluator import TicketEvaluator
from architera.models.evaluation.result import EvaluationIssue


def test_pass(snapshot, analysis, roadmap, initiative, batch, evaluation, llm, structured_llm):
    structured_llm.invoke.return_value = evaluation
    result = TicketEvaluator(llm=llm).evaluate(snapshot, analysis, roadmap, initiative, batch)
    assert result.passed
    assert result.error_count == 0


def test_deterministic_failure_preserved(
    snapshot, analysis, roadmap, initiative, batch, evaluation, llm, structured_llm
):
    batch.tickets[0].affected_files = ["nonexistent.kt"]
    structured_llm.invoke.return_value = evaluation
    result = TicketEvaluator(llm=llm).evaluate(snapshot, analysis, roadmap, initiative, batch)
    assert not result.passed
    assert result.error_count >= 1
    assert any(issue.source == "deterministic" for issue in result.issues)


def test_semantic_issue(
    snapshot, analysis, roadmap, initiative, batch, evaluation, llm, structured_llm
):
    issue = EvaluationIssue(
        ticket_id=batch.tickets[0].id,
        source="semantic",
        category="quality",
        severity="warning",
        description="Review scope",
        recommendation="Clarify scope",
        evidence=[],
    )
    structured_llm.invoke.return_value = evaluation.model_copy(update={"issues": [issue]})
    result = TicketEvaluator(llm=llm).evaluate(snapshot, analysis, roadmap, initiative, batch)
    assert result.passed
    assert result.warning_count == 1


def test_wrong_initiative(
    snapshot, analysis, roadmap, initiative, batch, evaluation, llm, structured_llm
):
    structured_llm.invoke.return_value = evaluation.model_copy(update={"initiative_id": "OTHER"})
    with pytest.raises(ValueError):
        TicketEvaluator(llm=llm).evaluate(snapshot, analysis, roadmap, initiative, batch)
