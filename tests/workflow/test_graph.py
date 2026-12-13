"""Real LangGraph orchestration with mocked structured LLM responses."""

from unittest.mock import Mock

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.result import EvaluationIssue, EvaluationResult
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.ticket.batch import TicketBatch
from architera.workflow.graph import ModernizationWorkflow


def configure_llm(llm, analysis, roadmap, batches, evaluations):
    outputs = {
        ArchitectureAnalysis: [analysis],
        ModernizationRoadmap: [roadmap],
        TicketBatch: batches,
        EvaluationResult: evaluations,
    }
    mocks = {schema: Mock() for schema in outputs}
    for schema, values in outputs.items():
        mocks[schema].invoke.side_effect = values
    llm.with_structured_output.side_effect = lambda schema: mocks[schema]
    return mocks


def failed_evaluation(evaluation):
    issue = EvaluationIssue(
        ticket_id=None,
        source="semantic",
        category="quality",
        severity="error",
        description="Invalid",
        recommendation="Fix",
        evidence=[],
    )
    return evaluation.model_copy(update={"issues": [issue]})


def test_success(snapshot, analysis, roadmap, batch, evaluation, llm):
    configure_llm(llm, analysis, roadmap, [batch], [evaluation])
    state = ModernizationWorkflow(llm=llm).run(snapshot, max_revisions=0)
    assert state["status"] == "ready_for_review"
    assert state["revision_count"] == 0
    assert state["ticket_batch"] == batch


def test_revision_then_success(snapshot, analysis, roadmap, batch, evaluation, llm):
    mocks = configure_llm(
        llm, analysis, roadmap, [batch, batch], [failed_evaluation(evaluation), evaluation]
    )
    state = ModernizationWorkflow(llm=llm).run(snapshot, max_revisions=1)
    assert state["status"] == "ready_for_review"
    assert state["revision_count"] == 1
    assert mocks[TicketBatch].invoke.call_count == 2


def test_revision_limit(snapshot, analysis, roadmap, batch, evaluation, llm):
    configure_llm(llm, analysis, roadmap, [batch], [failed_evaluation(evaluation)])
    state = ModernizationWorkflow(llm=llm).run(snapshot, max_revisions=0)
    assert state["status"] == "revision_limit_reached"
    assert state["revision_count"] == 0


def test_no_actionable_initiatives(snapshot, analysis, roadmap, llm):
    mocks = configure_llm(llm, analysis, roadmap, [], [])
    completed = {i.id for phase in roadmap.phases for i in phase.initiatives}
    state = ModernizationWorkflow(llm=llm).run(snapshot, completed_ids=completed)
    assert state["status"] == "no_actionable_initiatives"
    mocks[TicketBatch].invoke.assert_not_called()


def test_deferred_roadmap_skips_ticket_generation(snapshot, analysis, roadmap, llm):
    for entry in roadmap.coverage:
        entry.decision = "deferred"
        entry.prerequisites = ["Pending approval"]
    mocks = configure_llm(llm, analysis, roadmap, [], [])
    state = ModernizationWorkflow(llm=llm).run(snapshot)
    assert state["status"] == "no_actionable_initiatives"
    mocks[TicketBatch].invoke.assert_not_called()
    mocks[EvaluationResult].invoke.assert_not_called()
