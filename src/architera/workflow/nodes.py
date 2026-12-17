"""Workflow nodes for strategic and scoped software modernization."""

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
from architera.ticket.refiner import RefinementFailure, TicketRefiner
from architera.workflow.state import (
    RevisionAction,
    RevisionRecord,
    ScopedWorkflowState,
    StrategicWorkflowState,
)

BUDGET_EXHAUSTED = "The global ticket revision budget is exhausted."


def _knowledge(state: StrategicWorkflowState | ScopedWorkflowState) -> dict[str, str]:
    context = state.get("knowledge_context")
    return {"knowledge_context": context} if context else {}


class StrategicWorkflowNodes:
    """Coordinate architecture analysis and strategic modernization.

    Provides repository-level analysis and roadmap generation
    independently of scoped planning and ticket processing.
    """

    def __init__(
        self,
        analyzer: ArchitectureAnalyzer,
        roadmap_generator: RoadmapGenerator,
    ) -> None:
        self.analyzer = analyzer
        self.roadmap_generator = roadmap_generator

    def analyze(
        self,
        state: StrategicWorkflowState,
    ) -> dict[str, Any]:
        """Analyze repository architecture using the collected snapshot."""

        # Structural summaries may only be included when
        # explicitly authorized by the user.
        analysis = self.analyzer.analyze(
            state["snapshot"],
            allow_structural_summary=state.get(
                "allow_structural_summary",
                False,
            ),
            **_knowledge(state),
        )

        # Return only the updated state fields.
        # LangGraph merges these updates into the existing state.
        return {"analysis": analysis}

    def generate_roadmap(
        self,
        state: StrategicWorkflowState,
    ) -> dict[str, Any]:
        """Generate a global modernization roadmap from architecture analysis."""

        roadmap = self.roadmap_generator.generate(
            snapshot=state["snapshot"],
            analysis=state["analysis"],
            **_knowledge(state),
        )

        return {"roadmap": roadmap}


class ScopedWorkflowNodes:
    """Coordinate independent, evidence-grounded scoped modernization.

    Handles scope resolution, iteration planning, ticket generation,
    source investigation, evaluation and targeted revision.

    Previously generated strategic artifacts may provide additional
    context but are not required for workflow execution.
    """

    def __init__(
        self,
        scope_resolver: ScopeResolver,
        planner: ScopedPlanner,
        decomposer: TicketDecomposer,
        investigator: InvestigationAgent,
        refiner: TicketRefiner,
        individual_evaluator: IndividualTicketEvaluator,
        batch_evaluator: BatchEvaluator,
    ) -> None:
        # Initialize only the components required for scoped modernization.
        self.scope_resolver = scope_resolver
        self.planner = planner
        self.decomposer = decomposer
        self.investigator = investigator
        self.refiner = refiner
        self.individual_evaluator = individual_evaluator
        self.batch_evaluator = batch_evaluator

    def resolve_scope(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Resolve the boundaries of the current iteration.

        Repository evidence and the modernization request
        are sufficient to perform scope resolution.
        Strategic artifacts provide optional guidance.
        """

        scope = self.scope_resolver.resolve(
            snapshot=state["snapshot"],
            request=state["request"],
            analysis=state.get("analysis"),
            roadmap=state.get("roadmap"),
        )

        # Stop further planning when the requested modernization
        # scope cannot be resolved.
        if scope.status == "unresolved":
            return {
                "scope": scope,
                "status": "unresolved_scope",
                "termination_reason": "Unable to resolve modernization scope.",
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
            scope=state["scope"],
            analysis=state.get("analysis"),
            roadmap=state.get("roadmap"),
            **_knowledge(state),
        )

        # A valid modernization plan may contain no actionable changes.
        # In this case, ticket generation is unnecessary.
        if not plan.changes:
            return {
                "plan": plan,
                "status": "no_actionable_changes",
                "termination_reason": "No actionable scoped changes were identified.",
            }

        return {"plan": plan}

    def decompose_tickets(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Create draft tickets and establish their processing order."""

        batch = self.decomposer.decompose(
            snapshot=state["snapshot"],
            request=state["request"],
            scope=state["scope"],
            plan=state["plan"],
            analysis=state.get("analysis"),
            roadmap=state.get("roadmap"),
        )

        # Build a dependency graph where each ticket is associated
        # with the identifiers of its prerequisites.
        dependencies = {ticket.id: tuple(ticket.dependencies) for ticket in batch.tickets}

        # Topological sorting ensures that prerequisite tickets
        # are processed before their dependent tickets.
        ordered_ids = list(TopologicalSorter(dependencies).static_order())

        updates = {
            "draft_batch": batch,
            "pending_ticket_ids": ordered_ids,
        }

        # Draft generation does not require source access.
        # Investigation requires separate explicit authorization.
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

        # First processing attempts do not consume the revision budget.
        # Repeated attempts must remain within the configured budget.
        if revision is not None and state["revision_count"] >= state["max_revisions"]:
            return {
                "current_ticket_id": None,
                "status": "revision_limit_reached",
                "termination_reason": BUDGET_EXHAUSTED,
            }

        # Copy the existing state collections before modifying them.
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
                # A passing individual evaluation may still have
                # blocking feedback from batch evaluation.
                "triggered_by": ("batch" if previous and previous.passed else "individual"),
                "previous_evaluation_passed": False,
                "batch_passed": None,
                "evaluation_passed": None,
                "new_evidence": None,
            }

            history.append(record)

        # Selecting a ticket invalidates previous aggregate results.
        # They must be rebuilt from the latest ticket specifications.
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
        """Investigate the selected ticket within the permitted scope."""

        ticket = self._current_draft(state)

        # Enforce explicit authorization independently of graph routing.
        if not state["allow_source_access"]:
            raise ValueError("Source access must be explicitly enabled.")

        scope = state["scope"]

        if scope.status == "unresolved":
            raise ValueError("Cannot investigate an unresolved scope.")

        # Create restricted, read-only repository access.
        # Investigation paths may differ from modification paths.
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

        # Execute the bounded investigation agent.
        # The agent receives repository tools instead of unrestricted
        # filesystem access.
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

        # Track whether a reinvestigation discovered additional evidence.
        if previous and history and state["revision_actions"].get(ticket.id) == "reinvestigate":
            history[-1] = {
                **history[-1],
                "new_evidence": _has_new_evidence(
                    previous,
                    investigation,
                ),
            }

        # A failed evidence refresh must not erase a previously
        # successful evidence collection.
        if previous and previous.evidence and not investigation.evidence:
            investigation = previous

        investigations[ticket.id] = investigation

        # Investigation results have changed, so any previous
        # evaluation of this ticket is no longer current.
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
                **_knowledge(state),
            )

        except OutputParserException as error:
            # Preserve the remaining workflow if a structured
            # ticket response cannot be parsed or validated.
            investigation = state["investigations"][ticket.id]

            previous = state["refined_tickets"].get(ticket.id)

            reason = "Ticket refinement failed validation. Review the draft and source evidence."

            if previous and state["revision_actions"].get(ticket.id) == "revise_ticket":
                # Evidence is unchanged. Preserve grounded implementation
                # steps from the previous ticket but flag the failed revision.
                refined = previous.model_copy(deep=True)

                refined.specification.status = "needs_investigation"

                refined.specification.open_questions.append(reason)

                refined.specification.open_questions.extend(
                    issue.description
                    for issue in state["revision_feedback"].get(ticket.id, [])
                    if issue.severity == "error"
                )

            else:
                # Create a blocked specification instead of losing
                # the ticket completely.
                specification = TicketRefiner.incomplete_specification(
                    ticket,
                    investigation,
                    state["scope"],
                )

                specification.status = "blocked"
                specification.blockers = [reason]
                if isinstance(error, RefinementFailure):
                    specification.blockers.extend(error.reasons)

                refined = RefinedTicket(
                    draft=ticket,
                    specification=specification,
                    investigation_status=investigation.status,
                )

        refined_tickets = dict(state["refined_tickets"])
        refined_tickets[ticket.id] = refined

        # A new specification requires a new individual evaluation.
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

        # If this evaluation follows a revision, record its outcome
        # and mark the scheduled revision action as completed.
        if actions.pop(ticket.id, None) and history:
            history[-1] = {
                **history[-1],
                "evaluation_passed": evaluation.passed,
            }

        # Previously supplied revision feedback has now been processed.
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

        # Return the revision decision directly when it is actionable
        # or when the decision originates from batch evaluation.
        if "status" not in decision or state.get("batch_evaluation") is not None:
            return decision

        ticket_id = self._current_draft(state).id

        evaluations = dict(state["individual_evaluations"])

        evaluation = evaluations[ticket_id]

        reason = decision["termination_reason"]

        # An unresolved individual ticket must not prevent unrelated
        # tickets from receiving their first processing attempt.
        evaluations[ticket_id] = evaluation.model_copy(
            update={
                "limitations": [
                    *evaluation.limitations,
                    reason,
                ]
            }
        )

        return {
            "individual_evaluations": evaluations,
            "current_ticket_id": None,
            "termination_reason": reason,
        }

    def _revision_decision(
        self,
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Determine corrective actions from evaluation feedback."""

        batch_evaluation = state.get("batch_evaluation")

        # Use batch-level feedback when available.
        # Otherwise, use feedback from the selected individual ticket.
        if batch_evaluation is not None:
            issues = batch_evaluation.issues
        else:
            ticket = self._current_draft(state)
            issues = state["individual_evaluations"][ticket.id].issues

        # Warnings do not require automatic corrective actions.
        blocking_issues = [issue for issue in issues if issue.severity == "error"]

        if not blocking_issues:
            return {
                "status": "human_review_required",
                "termination_reason": "Evaluation failed without actionable feedback.",
            }

        # Check whether the reported problems can be addressed
        # through further investigation or require engineering input.
        for issue in blocking_issues:
            if issue.action not in {
                "reinvestigate",
                "human_review",
            }:
                continue

            for ticket_id in issue.ticket_ids:
                reason = _review_reason(
                    state,
                    ticket_id,
                    issue,
                )

                if reason:
                    return {
                        "status": "human_review_required",
                        "termination_reason": reason,
                    }

        if any(issue.action == "human_review" for issue in blocking_issues):
            return {
                "status": "human_review_required",
                "termination_reason": "Evaluation requires an engineering decision.",
            }

        # Prevent unbounded evaluation and revision cycles.
        if state["revision_count"] >= state["max_revisions"]:
            return {
                "status": "revision_limit_reached",
                "termination_reason": BUDGET_EXHAUSTED,
            }

        known_ids = {ticket.id for ticket in state["draft_batch"].tickets}

        actions: dict[str, RevisionAction] = dict(state["revision_actions"])

        feedback: dict[str, list[EvaluationIssue]] = {
            ticket_id: list(items) for ticket_id, items in state["revision_feedback"].items()
        }

        targeted_ids: set[str] = set()

        # Validate that every corrective action targets an existing ticket
        # and is supported by the revision workflow.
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

                # Reinvestigation takes priority over refinement-only
                # revision when evidence must be refreshed.
                if actions.get(ticket_id) != "reinvestigate":
                    actions[ticket_id] = (
                        "reinvestigate" if issue.action == "reinvestigate" else "revise_ticket"
                    )

        # Associate each targeted ticket with its relevant feedback.
        for ticket_id in targeted_ids:
            feedback[ticket_id] = [
                issue for issue in issues if not issue.ticket_ids or ticket_id in issue.ticket_ids
            ]

        pending_ids = set(state["pending_ticket_ids"]) | targeted_ids

        dependencies = {
            ticket.id: tuple(ticket.dependencies) for ticket in state["draft_batch"].tickets
        }

        # Rebuild the processing order while preserving
        # dependencies between tickets.
        ordered_pending = [
            ticket_id
            for ticket_id in TopologicalSorter(dependencies).static_order()
            if ticket_id in pending_ids
        ]

        # Reserve the remaining budget exclusively for revisions.
        # First attempts must always remain in the processing queue.
        remaining = state["max_revisions"] - state["revision_count"]

        revisions = [key for key in ordered_pending if key in actions]

        # Remove revisions that exceed the remaining global budget.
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

        # Every draft must have a refined specification
        # and an individual evaluation before batch evaluation.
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

        # Assemble the complete batch from the latest refined tickets.
        batch = RefinedTicketBatch(
            title=draft_batch.title,
            summary=draft_batch.summary,
            objective=draft_batch.objective,
            tickets=[state["refined_tickets"][draft.id] for draft in draft_batch.tickets],
            assumptions=list(draft_batch.assumptions),
            risks=list(draft_batch.risks),
        )

        evaluations = [state["individual_evaluations"][draft.id] for draft in draft_batch.tickets]

        # Evaluate relationships, dependencies and consistency
        # across the entire modernization iteration.
        # A global roadmap is optional advisory context.
        result = self.batch_evaluator.evaluate(
            request=state["request"],
            scope=state["scope"],
            roadmap=state.get("roadmap"),
            plan=state["plan"],
            draft_batch=draft_batch,
            batch=batch,
            ticket_evaluations=evaluations,
        )

        # Record batch evaluation outcomes for previously revised tickets.
        history = [
            {
                **record,
                "batch_passed": result.passed,
            }
            if (record["batch_passed"] is None and record["evaluation_passed"])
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

        # Preserve a terminal status already established by another node.
        if state["status"] != "running":
            return {}

        evaluation = state.get("batch_evaluation")

        batch = state.get("refined_batch")

        # Tickets are ready for human review only when all required
        # evaluations have passed and no pending work remains.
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

        # Preserve an existing termination reason and classify
        # exhausted revision budgets separately.
        if reason := state.get("termination_reason"):
            return {
                "status": (
                    "revision_limit_reached"
                    if reason == BUDGET_EXHAUSTED
                    else "human_review_required"
                ),
                "termination_reason": reason,
            }

        # Incomplete and unresolved results are preserved
        # for manual engineering review.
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


def _has_new_evidence(
    previous: InvestigationResult,
    current: InvestigationResult,
) -> bool:
    """Compare observed ranges independently of generated evidence IDs."""

    # Compare actual evidence locations and content instead of
    # generated identifiers, which may change between investigations.
    old = {
        (
            evidence.path,
            evidence.start_line,
            evidence.end_line,
            evidence.content,
        )
        for evidence in previous.evidence
    }

    return any(
        (
            evidence.path,
            evidence.start_line,
            evidence.end_line,
            evidence.content,
        )
        not in old
        for evidence in current.evidence
    )


def _review_reason(
    state: ScopedWorkflowState,
    ticket_id: str,
    issue: EvaluationIssue,
) -> str | None:
    """Determine whether a ticket requires manual engineering input."""

    texts = [
        issue.description,
        issue.recommendation,
    ]

    ticket = state["refined_tickets"].get(ticket_id)

    if ticket:
        texts.extend(ticket.specification.blockers)
        texts.extend(ticket.specification.open_questions)

    investigation = state["investigations"].get(ticket_id)

    # Collect limitations and unanswered investigation questions.
    if investigation and investigation.status != "completed":
        texts.extend(investigation.assessment.limitations)

        for answer in investigation.assessment.question_answers:
            if answer.status != "answered":
                texts.extend(
                    [
                        answer.question,
                        answer.answer,
                    ]
                )

    # Some investigation problems cannot be resolved by additional
    # automatic model calls and require human input.
    barrier = investigation_barrier(texts)

    if barrier:
        return barrier

    if issue.action == "reinvestigate":
        # Find the most recent reinvestigation of the same ticket.
        last = next(
            (
                record
                for record in reversed(state.get("revision_history", []))
                if (record["ticket_id"] == ticket_id and record["action"] == "reinvestigate")
            ),
            None,
        )

        # Stop repeating an unsuccessful investigation when it
        # discovers no additional evidence.
        if (
            last
            and last["new_evidence"] is False
            and (not last["evaluation_passed"] or last["batch_passed"] is False)
        ):
            return "Reinvestigation found no new evidence. Review scope or supply missing facts."

    return None
