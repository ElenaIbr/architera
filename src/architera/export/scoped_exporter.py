"""Export scoped modernization workflow artifacts."""

from datetime import UTC, datetime
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Any

from architera.export.strategic_exporter import StrategicReportExporter
from architera.workflow.state import ScopedWorkflowState


class ScopedReportExporter(StrategicReportExporter):
    """Export scoped modernization and engineering ticket reports.

    Reuses strategic report generation, JSON and Markdown rendering,
    and atomic publication from StrategicReportExporter.

    Extends the exported artifacts with scoped planning,
    investigation, ticket refinement, evaluation and revision history.
    """

    def _export_reports(
        self,
        state: ScopedWorkflowState,
        output_dir: Path,
    ) -> list[Path]:
        """Export strategic and scoped modernization artifacts."""

        # Reuse repository-level report generation:
        # snapshot, architecture analysis and global roadmap.
        exported = super()._export_reports(
            state,
            output_dir,
        )

        # Export the resolved modernization scope.
        scope = state.get("scope")

        if scope is not None:
            self._export_artifact(
                exported,
                output_dir,
                "scope",
                "Resolved Modernization Scope",
                scope,
            )

        # Export the scoped modernization plan.
        plan = state.get("plan")

        if plan is not None:
            self._export_artifact(
                exported,
                output_dir,
                "plan",
                "Scoped Modernization Plan",
                plan,
            )

        # Export initial engineering tickets generated from the plan.
        draft_batch = state.get("draft_batch")

        if draft_batch is not None:
            self._export_artifact(
                exported,
                output_dir,
                "draft_tickets",
                "Draft Modernization Tickets",
                draft_batch,
            )

        # Export investigation results without raw source snippets.
        investigations = state["investigations"]

        if investigations:
            investigation_data = {
                "investigations": [
                    investigation.model_dump(
                        mode="json",
                        exclude={
                            "evidence": {
                                "__all__": {"content"},
                            },
                        },
                    )
                    for investigation in investigations.values()
                ],
                "raw_evidence_content_included": False,
            }

            self._export_artifact(
                exported,
                output_dir,
                "investigations",
                "Ticket Investigations",
                investigation_data,
            )

        # Export refined engineering tickets.
        # Incomplete and blocked tickets are preserved for review.
        if state["refined_tickets"]:
            self._export_artifact(
                exported,
                output_dir,
                "tickets",
                "Refined Modernization Tickets",
                self._build_ticket_data(state),
            )

        # Export individual and batch evaluation results.
        if state["individual_evaluations"] or state.get("batch_evaluation") is not None:
            self._export_artifact(
                exported,
                output_dir,
                "evaluation",
                "Ticket Quality Evaluation",
                self._build_evaluation_data(state),
            )

        return exported

    @staticmethod
    def _build_ticket_data(
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Build a ticket report without presenting partial results as final."""

        batch = state.get("refined_batch")

        evaluations = state["individual_evaluations"]

        pending_revisions = state["revision_actions"]

        tickets = []

        # Identify tickets that are incomplete, unevaluated,
        # or have failed individual evaluation.
        unresolved = {
            key
            for key, item in state["refined_tickets"].items()
            if (not item.is_ready or key not in evaluations or not evaluations[key].passed)
        }

        # Include tickets affected by blocking batch-level issues.
        evaluation = state.get("batch_evaluation")

        if evaluation:
            unresolved.update(
                key
                for issue in evaluation.issues
                if issue.severity == "error"
                for key in issue.ticket_ids
            )

        # Build dependencies between all currently refined tickets.
        dependencies = {key: item.dependencies for key, item in state["refined_tickets"].items()}

        # Tickets awaiting revision cannot be considered ready.
        unresolved.update(pending_revisions)

        # Propagate unresolved prerequisite status to dependent tickets.
        for key in TopologicalSorter(dependencies).static_order():
            if key not in dependencies or unresolved.intersection(dependencies[key]):
                unresolved.add(key)

        # Build the exported representation of every refined ticket.
        for ticket_id, ticket in state["refined_tickets"].items():
            data = ticket.model_dump(mode="json")

            evaluation = evaluations.get(ticket_id)

            data["evaluation_passed"] = evaluation.passed if evaluation is not None else None

            data["revision_pending"] = ticket_id in pending_revisions

            # Identify unresolved dependencies that block this ticket.
            data["blocked_by"] = sorted(set(ticket.dependencies) & unresolved)

            # Determine the ticket's review status using specification
            # readiness, evaluation results and dependency integrity.
            if data["blocked_by"]:
                data["review_status"] = "blocked"

            elif not ticket.is_ready:
                data["review_status"] = ticket.specification.status

            elif ticket_id in unresolved:
                data["review_status"] = "needs_review"

            else:
                data["review_status"] = "ready_for_review"

            tickets.append(data)

        return {
            "workflow_status": state["status"],
            "ready_for_review": (state["status"] == "ready_for_review"),
            "batch_assembled": batch is not None,
            "ticket_count": len(tickets),
            "tickets": tickets,
            "pending_ticket_ids": state["pending_ticket_ids"],
            # Generated tickets always require an engineering decision.
            "human_approval_required": True,
        }

    @staticmethod
    def _build_evaluation_data(
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Serialize individual and batch evaluation results."""

        individual_results = []

        # Export individual ticket evaluation results,
        # including computed quality metrics.
        for evaluation in state["individual_evaluations"].values():
            data = evaluation.model_dump(mode="json")

            data.update(
                {
                    "passed": evaluation.passed,
                    "error_count": evaluation.error_count,
                    "warning_count": evaluation.warning_count,
                }
            )

            individual_results.append(data)

        batch = state.get("batch_evaluation")

        batch_data = None

        if batch is not None:
            # Individual evaluations are already exported separately.
            # Exclude them from the batch representation to avoid duplication.
            batch_data = batch.model_dump(
                mode="json",
                exclude={"ticket_evaluations"},
            )

            batch_data.update(
                {
                    "passed": batch.passed,
                    "error_count": batch.error_count,
                    "warning_count": batch.warning_count,
                    "requires_human_review": (batch.requires_human_review),
                }
            )

        return {
            "workflow_status": state["status"],
            "passed": (batch.passed if batch is not None else None),
            "individual_evaluations": individual_results,
            "batch_evaluation": batch_data,
            "revision_history": state.get(
                "revision_history",
                [],
            ),
            "termination_reason": state.get("termination_reason"),
            "pending_revision_actions": state["revision_actions"],
            "pending_revision_feedback": {
                ticket_id: [issue.model_dump(mode="json") for issue in issues]
                for ticket_id, issues in (state["revision_feedback"].items())
            },
            "human_approval_required": True,
        }

    @staticmethod
    def _build_metadata(
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Build scoped workflow metadata without local paths or source snippets."""

        snapshot = state["snapshot"]

        draft_batch = state.get("draft_batch")

        evaluation = state.get("batch_evaluation")

        return {
            "report_schema_version": "2.0",
            "workflow": "scoped",
            "repository_name": snapshot.repository_name,
            "exported_at": datetime.now(UTC).isoformat(),
            "commit_sha": (snapshot.git.commit_sha if snapshot.git is not None else None),
            "status": state["status"],
            "termination_reason": state["termination_reason"],
            # Preserve the original modernization request.
            "request": state["request"].model_dump(mode="json"),
            # Record the permissions used by the current execution.
            "source_access_enabled": state["allow_source_access"],
            "structural_summary_enabled": state.get(
                "allow_structural_summary",
                False,
            ),
            # Revision execution information.
            "revision_count": state["revision_count"],
            "revision_history": state.get(
                "revision_history",
                [],
            ),
            "max_revisions": state["max_revisions"],
            # Ticket processing metrics.
            "draft_ticket_count": (draft_batch.ticket_count if draft_batch is not None else 0),
            "ticket_count": len(state["refined_tickets"]),
            "investigated_ticket_count": len(state["investigations"]),
            "evaluated_ticket_count": len(state["individual_evaluations"]),
            "evaluation_passed": (evaluation.passed if evaluation is not None else None),
            "pending_ticket_ids": state["pending_ticket_ids"],
            "human_approval_required": True,
            "raw_evidence_content_included": False,
        }
