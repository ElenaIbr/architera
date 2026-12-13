"""Ticket generation and revision using a mocked model."""

import pytest

from architera.models.evaluation.result import EvaluationIssue
from architera.ticket.generator import TicketGenerator


def test_generate_batch(snapshot, analysis, roadmap, initiative, batch, llm, structured_llm):
    structured_llm.invoke.return_value = batch
    result = TicketGenerator(llm=llm).generate(snapshot, analysis, roadmap, initiative)
    assert result == batch
    structured_llm.invoke.assert_called_once()


def test_completed_initiative_rejected(
    snapshot, analysis, roadmap, initiative, llm, structured_llm
):
    with pytest.raises(ValueError):
        TicketGenerator(llm=llm).generate(
            snapshot, analysis, roadmap, initiative, completed_ids={initiative.id}
        )
    structured_llm.invoke.assert_not_called()


def test_blocked_initiative_rejected(snapshot, analysis, roadmap, llm, structured_llm):
    with pytest.raises(ValueError):
        TicketGenerator(llm=llm).generate(
            snapshot, analysis, roadmap, roadmap.phases[0].initiatives[1]
        )
    structured_llm.invoke.assert_not_called()


def test_wrong_batch_rejected(snapshot, analysis, roadmap, initiative, batch, llm, structured_llm):
    structured_llm.invoke.return_value = batch.model_copy(update={"initiative_id": "OTHER"})
    with pytest.raises(ValueError):
        TicketGenerator(llm=llm).generate(snapshot, analysis, roadmap, initiative)


def test_revision_requires_evaluation(snapshot, analysis, roadmap, initiative, batch, llm):
    with pytest.raises(ValueError):
        TicketGenerator(llm=llm).generate(
            snapshot, analysis, roadmap, initiative, previous_batch=batch
        )


def test_revision(snapshot, analysis, roadmap, initiative, batch, evaluation, llm, structured_llm):
    structured_llm.invoke.return_value = batch
    issue = EvaluationIssue(
        ticket_id=batch.tickets[0].id,
        source="semantic",
        category="quality",
        severity="error",
        description="Clarify scope",
        recommendation="Add explicit acceptance criteria",
        evidence=[],
    )
    failed = evaluation.model_copy(update={"issues": [issue]})
    result = TicketGenerator(llm=llm).generate(
        snapshot, analysis, roadmap, initiative, previous_batch=batch, evaluation=failed
    )
    assert result == batch
    messages = structured_llm.invoke.call_args.args[0]
    assert batch.tickets[0].id in str(messages)
