"""Workflow nodes for continuous software modernization."""

from graphlib import TopologicalSorter
from typing import Any

from langchain_core.exceptions import OutputParserException

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.codebase.access import RepositoryAccess
from architera.codebase.policy import AccessPolicy
from architera.codebase.tools import CodebaseTools
from architera.context.build_versions import build_versions
from architera.evaluation.batch_evaluator import BatchEvaluator
from architera.evaluation.individual import IndividualTicketEvaluator
from architera.investigation.agent import InvestigationAgent
from architera.models.evaluation.scoped import EvaluationIssue
from architera.models.investigation.result import InvestigationResult
from architera.models.ticket.draft import DraftTicket
from architera.models.ticket.refined import RefinedTicket
from architera.models.ticket.refined_batch import RefinedTicketBatch
from architera.planning.planner import ScopedPlanner
from architera.planning.resolver import ScopeResolver
from architera.roadmap.generator import RoadmapGenerator
from architera.ticket.decomposer import TicketDecomposer
from architera.ticket.questions import investigation_barrier
from architera.ticket.refiner import TicketRefiner
from architera.workflow.state import (
    RevisionAction,
    RevisionRecord,
    ScopedWorkflowState,
)

BUDGET_EXHAUSTED = "The global ticket revision budget is exhausted."


class ScopedWorkflowNodes:
    """Coordinate the scoped agentic modernization workflow."""

    def __init__(
        self,
        analyzer: ArchitectureAnalyzer,
        roadmap_generator: RoadmapGenerator,
        scope_resolver: ScopeResolver,
        planner: ScopedPlanner,
        decomposer: TicketDecomposer,
        investigator: InvestigationAgent,
        refiner: TicketRefiner,
        individual_evaluator: IndividualTicketEvaluator,
        batch_evaluator: BatchEvaluator,
    ) -> None:
        self.analyzer = analyzer
        self.roadmap_generator = roadmap_generator
        self.scope_resolver = scope_resolver
        self.planner = planner
        self.decomposer = decomposer
        self.investigator = investigator
        self.refiner = refiner
        self.individual_evaluator = individual_evaluator
        self.batch_evaluator = batch_evaluator

    def analyze(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Analyze the repository architecture."""
        return {
            "analysis": self.analyzer.analyze(
                state["snapshot"],
                allow_structural_summary=state.get("allow_structural_summary", False),
            ),
        }

    def generate_roadmap(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Generate the global modernization roadmap."""
        return {
            "roadmap": self.roadmap_generator.generate(
                snapshot=state["snapshot"],
                analysis=state["analysis"],
            ),
        }

    def resolve_scope(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Resolve the boundaries of the current iteration."""
        scope = self.scope_resolver.resolve(
            snapshot=state["snapshot"],
            request=state["request"],
            analysis=state["analysis"],
            roadmap=state["roadmap"],
        )

        if scope.status == "unresolved":
            return {
                "scope": scope,
                "status": "unresolved_scope",
                "termination_reason": ("Unable to resolve modernization scope."),
            }

        return {"scope": scope}

    def generate_plan(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Generate an actionable scoped modernization plan."""
        plan = self.planner.generate(
            snapshot=state["snapshot"],
            request=state["request"],
            analysis=state["analysis"],
            roadmap=state["roadmap"],
            scope=state["scope"],
        )

        if not plan.changes:
            return {
                "plan": plan,
                "status": "no_actionable_changes",
                "termination_reason": ("No actionable scoped changes were identified."),
            }

        return {"plan": plan}

    def decompose_tickets(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Create draft tickets and establish processing order."""
        batch = self.decomposer.decompose(
            snapshot=state["snapshot"],
            request=state["request"],
            analysis=state["analysis"],
            roadmap=state["roadmap"],
            scope=state["scope"],
            plan=state["plan"],
        )

        dependencies = {ticket.id: tuple(ticket.dependencies) for ticket in batch.tickets}

        ordered_ids = list(TopologicalSorter(dependencies).static_order())

        updates = {
            "draft_batch": batch,
            "pending_ticket_ids": ordered_ids,
        }

        if not state["allow_source_access"]:
            updates.update(
                {
                    "status": "source_access_required",
                    "termination_reason": (
                        "Source access must be explicitly enabled before investigation."
                    ),
                }
            )

        return updates

    def select_ticket(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Select the next ticket and invalidate stale evaluations."""
        pending = state["pending_ticket_ids"]

        if not pending:
            return {"current_ticket_id": None}

        ticket_id = pending[0]
        revision = state["revision_actions"].get(ticket_id)

        if revision is not None and state["revision_count"] >= state["max_revisions"]:
            return {
                "current_ticket_id": None,
                "status": "revision_limit_reached",
                "termination_reason": BUDGET_EXHAUSTED,
            }

        evaluations = dict(state["individual_evaluations"])
        previous = evaluations.pop(ticket_id, None)
        history = list(state.get("revision_history", []))
        if revision:
            issues = state["revision_feedback"].get(ticket_id, [])
            reasons = sorted(
                {
                    f"{issue.source} {issue.category}"
                    for issue in issues
                    if issue.severity == "error"
                }
            )
            record: RevisionRecord = {
                "ticket_id": ticket_id,
                "revision_number": state["revision_count"] + 1,
                "action": revision,
                "reason": ", ".join(reasons) or "evaluation failure",
                # A passing individual evaluation can still have blocking batch feedback.
                "triggered_by": "batch" if previous and previous.passed else "individual",
                "previous_evaluation_passed": False,
                "batch_passed": None,
                "evaluation_passed": None,
                "new_evidence": None,
            }
            history.append(record)

        return {
            "current_ticket_id": ticket_id,
            "pending_ticket_ids": pending[1:],
            "revision_history": history,
            "individual_evaluations": evaluations,
            "refined_batch": None,
            "batch_evaluation": None,
            "revision_count": (state["revision_count"] + int(revision is not None)),
        }

    def investigate_ticket(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Investigate the selected ticket within permitted scope."""
        ticket = self._current_draft(state)

        if not state["allow_source_access"]:
            raise ValueError("Source access must be explicitly enabled.")

        scope = state["scope"]

        if scope.status == "unresolved":
            raise ValueError("Cannot investigate an unresolved scope.")

        access = RepositoryAccess(
            root=state["repository_root"],
            snapshot=state["snapshot"],
            policy=AccessPolicy(
                allow_source_access=True,
                allowed_components=scope.investigation_paths(
                    state["request"].allow_supporting_changes
                ),
            ),
        )

        investigation = self.investigator.investigate(
            ticket=ticket,
            codebase=CodebaseTools(access),
            versions=build_versions(state["snapshot"]),
            feedback=state["revision_feedback"].get(ticket.id),
            previous_investigation=state["investigations"].get(ticket.id),
        )

        investigations = dict(state["investigations"])
        previous = investigations.get(ticket.id)
        history = list(state.get("revision_history", []))
        if previous and history and state["revision_actions"].get(ticket.id) == "reinvestigate":
            history[-1] = {
                **history[-1],
                "new_evidence": _has_new_evidence(previous, investigation),
            }
        # A failed evidence refresh must not erase the previous grounded result.
        if previous and previous.evidence and not investigation.evidence:
            investigation = previous
        investigations[ticket.id] = investigation

        evaluations = dict(state["individual_evaluations"])
        evaluations.pop(ticket.id, None)

        return {
            "investigations": investigations,
            "revision_history": history,
            "individual_evaluations": evaluations,
            "refined_batch": None,
            "batch_evaluation": None,
        }

    def refine_ticket(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Generate or revise the selected ticket specification."""
        ticket = self._current_draft(state)

        try:
            refined = self.refiner.refine(
                ticket=ticket,
                investigation=state["investigations"][ticket.id],
                request=state["request"],
                scope=state["scope"],
                plan=state["plan"],
                versions=build_versions(state["snapshot"]),
                feedback=state["revision_feedback"].get(ticket.id),
                previous_ticket=state["refined_tickets"].get(ticket.id),
            )
        except OutputParserException:
            investigation = state["investigations"][ticket.id]
            previous = state["refined_tickets"].get(ticket.id)
            reason = "Ticket refinement failed validation. Review the draft and source evidence."
            if previous and state["revision_actions"].get(ticket.id) == "revise_ticket":
                # Evidence is unchanged. Preserve grounded steps but flag the failed revision.
                refined = previous.model_copy(deep=True)
                refined.specification.status = "needs_investigation"
                refined.specification.open_questions.append(reason)
                refined.specification.open_questions.extend(
                    issue.description
                    for issue in state["revision_feedback"].get(ticket.id, [])
                    if issue.severity == "error"
                )
            else:
                specification = TicketRefiner.incomplete_specification(
                    ticket, investigation, state["scope"]
                )
                specification.status = "blocked"
                specification.blockers = [reason]
                refined = RefinedTicket(
                    draft=ticket,
                    specification=specification,
                    investigation_status=investigation.status,
                )

        refined_tickets = dict(state["refined_tickets"])
        refined_tickets[ticket.id] = refined

        evaluations = dict(state["individual_evaluations"])
        evaluations.pop(ticket.id, None)

        return {
            "refined_tickets": refined_tickets,
            "individual_evaluations": evaluations,
            "refined_batch": None,
            "batch_evaluation": None,
        }

    def evaluate_ticket(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Evaluate the latest specification and investigation."""
        ticket = self._current_draft(state)

        evaluation = self.individual_evaluator.evaluate(
            draft=ticket,
            ticket=state["refined_tickets"][ticket.id],
            investigation=state["investigations"][ticket.id],
            request=state["request"],
            scope=state["scope"],
        )

        evaluations = dict(state["individual_evaluations"])
        evaluations[ticket.id] = evaluation

        actions = dict(state["revision_actions"])
        history = list(state.get("revision_history", []))
        if actions.pop(ticket.id, None) and history:
            history[-1] = {**history[-1], "evaluation_passed": evaluation.passed}

        feedback = dict(state["revision_feedback"])
        feedback.pop(ticket.id, None)

        return {
            "individual_evaluations": evaluations,
            "revision_history": history,
            "revision_actions": actions,
            "revision_feedback": feedback,
        }

    def schedule_revision(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Keep unresolved individual results and continue the dependency-ordered queue."""
        decision = self._revision_decision(state)
        if "status" not in decision or state.get("batch_evaluation") is not None:
            return decision

        ticket_id = self._current_draft(state).id
        evaluations = dict(state["individual_evaluations"])
        evaluation = evaluations[ticket_id]
        reason = decision["termination_reason"]
        evaluations[ticket_id] = evaluation.model_copy(
            update={"limitations": [*evaluation.limitations, reason]}
        )
        return {
            "individual_evaluations": evaluations,
            "current_ticket_id": None,
            "termination_reason": reason,
        }

    def _revision_decision(self, state: ScopedWorkflowState) -> dict[str, Any]:
        """Only batch-level feedback can revisit individually evaluated work."""
        batch_evaluation = state.get("batch_evaluation")

        if batch_evaluation is not None:
            issues = batch_evaluation.issues
        else:
            ticket = self._current_draft(state)
            issues = state["individual_evaluations"][ticket.id].issues

        blocking_issues = [issue for issue in issues if issue.severity == "error"]

        if not blocking_issues:
            return {
                "status": "human_review_required",
                "termination_reason": ("Evaluation failed without actionable feedback."),
            }

        for issue in blocking_issues:
            if issue.action not in {"reinvestigate", "human_review"}:
                continue
            for ticket_id in issue.ticket_ids:
                reason = _review_reason(state, ticket_id, issue)
                if reason:
                    return {"status": "human_review_required", "termination_reason": reason}

        if any(issue.action == "human_review" for issue in blocking_issues):
            return {
                "status": "human_review_required",
                "termination_reason": ("Evaluation requires an engineering decision."),
            }

        if state["revision_count"] >= state["max_revisions"]:
            return {
                "status": "revision_limit_reached",
                "termination_reason": BUDGET_EXHAUSTED,
            }

        known_ids = {ticket.id for ticket in state["draft_batch"].tickets}

        actions: dict[str, RevisionAction] = dict(state["revision_actions"])

        feedback: dict[str, list[EvaluationIssue]] = {
            ticket_id: list(items) for ticket_id, items in (state["revision_feedback"].items())
        }

        targeted_ids: set[str] = set()

        for issue in blocking_issues:
            if (
                issue.action
                not in {
                    "reinvestigate",
                    "revise_ticket",
                }
                or not issue.ticket_ids
                or set(issue.ticket_ids) - known_ids
            ):
                return {
                    "status": "human_review_required",
                    "termination_reason": (
                        "Evaluation contains unsupported or untargeted corrective actions."
                    ),
                }

            for ticket_id in issue.ticket_ids:
                targeted_ids.add(ticket_id)

                if actions.get(ticket_id) != "reinvestigate":
                    actions[ticket_id] = (
                        "reinvestigate" if issue.action == "reinvestigate" else "revise_ticket"
                    )

        for ticket_id in targeted_ids:
            feedback[ticket_id] = [
                issue for issue in issues if not issue.ticket_ids or ticket_id in issue.ticket_ids
            ]

        pending_ids = set(state["pending_ticket_ids"]) | targeted_ids

        dependencies = {
            ticket.id: tuple(ticket.dependencies) for ticket in state["draft_batch"].tickets
        }

        ordered_pending = [
            ticket_id
            for ticket_id in (TopologicalSorter(dependencies).static_order())
            if ticket_id in pending_ids
        ]

        # Reserve budget only for revisions. First attempts always stay in the queue.
        remaining = state["max_revisions"] - state["revision_count"]
        revisions = [key for key in ordered_pending if key in actions]
        for key in revisions[remaining:]:
            ordered_pending.remove(key)
            actions.pop(key)
            feedback.pop(key, None)

        return {
            "current_ticket_id": None,
            "pending_ticket_ids": ordered_pending,
            "revision_actions": actions,
            "revision_feedback": feedback,
        }

    def evaluate_batch(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Evaluate consistency across all refined tickets."""
        draft_batch = state["draft_batch"]

        missing = [
            draft.id
            for draft in draft_batch.tickets
            if (
                draft.id not in state["refined_tickets"]
                or draft.id not in state["individual_evaluations"]
            )
        ]

        if missing:
            raise ValueError(f"Batch contains unprocessed tickets: {missing}.")

        batch = RefinedTicketBatch(
            title=draft_batch.title,
            summary=draft_batch.summary,
            objective=draft_batch.objective,
            tickets=[state["refined_tickets"][draft.id] for draft in draft_batch.tickets],
            assumptions=list(draft_batch.assumptions),
            risks=list(draft_batch.risks),
        )

        evaluations = [state["individual_evaluations"][draft.id] for draft in draft_batch.tickets]

        result = self.batch_evaluator.evaluate(
            request=state["request"],
            scope=state["scope"],
            roadmap=state["roadmap"],
            plan=state["plan"],
            draft_batch=draft_batch,
            batch=batch,
            ticket_evaluations=evaluations,
        )

        history = [
            {**record, "batch_passed": result.passed}
            if record["batch_passed"] is None and record["evaluation_passed"]
            else record
            for record in state.get("revision_history", [])
        ]
        return {
            "current_ticket_id": None,
            "revision_history": history,
            "refined_batch": batch,
            "batch_evaluation": result,
        }

    def finalize(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Determine the terminal workflow status."""
        if state["status"] != "running":
            return {}

        evaluation = state.get("batch_evaluation")
        batch = state.get("refined_batch")

        if (
            evaluation is not None
            and evaluation.passed
            and batch is not None
            and batch.all_ready
            and not state["pending_ticket_ids"]
            and not state["revision_actions"]
        ):
            return {
                "status": "ready_for_review",
                "termination_reason": ("All tickets passed individual and batch evaluation."),
            }

        if reason := state.get("termination_reason"):
            return {
                "status": "revision_limit_reached"
                if reason == BUDGET_EXHAUSTED
                else "human_review_required",
                "termination_reason": reason,
            }

        return {
            "status": "human_review_required",
            "termination_reason": (
                "Workflow ended without a fully evaluated and ready ticket batch."
            ),
        }

    def _current_draft(
        self,
        state: ScopedWorkflowState,
    ) -> DraftTicket:
        """Resolve the selected draft using its immutable identifier."""
        ticket_id = state["current_ticket_id"]

        if ticket_id is None:
            raise ValueError("No current ticket selected.")

        for ticket in state["draft_batch"].tickets:
            if ticket.id == ticket_id:
                return ticket

        raise ValueError("Selected ticket is absent from draft batch.")


def _has_new_evidence(previous: InvestigationResult, current: InvestigationResult) -> bool:
    """Compare observed ranges independently of generated evidence IDs."""
    old = {(e.path, e.start_line, e.end_line, e.content) for e in previous.evidence}
    return any((e.path, e.start_line, e.end_line, e.content) not in old for e in current.evidence)


def _review_reason(
    state: ScopedWorkflowState, ticket_id: str, issue: EvaluationIssue
) -> str | None:
    texts = [issue.description, issue.recommendation]
    ticket = state["refined_tickets"].get(ticket_id)
    if ticket:
        texts.extend(ticket.specification.blockers)
        texts.extend(ticket.specification.open_questions)
    investigation = state["investigations"].get(ticket_id)
    if investigation and investigation.status != "completed":
        texts.extend(investigation.assessment.limitations)
        for answer in investigation.assessment.question_answers:
            if answer.status != "answered":
                texts.extend([answer.question, answer.answer])
    barrier = investigation_barrier(texts)
    if barrier:
        return barrier
    if issue.action == "reinvestigate":
        last = next(
            (
                r
                for r in reversed(state.get("revision_history", []))
                if r["ticket_id"] == ticket_id and r["action"] == "reinvestigate"
            ),
            None,
        )
        if (
            last
            and last["new_evidence"] is False
            and (not last["evaluation_passed"] or last["batch_passed"] is False)
        ):
            return "Reinvestigation found no new evidence. Review scope or supply missing facts."
    return None
