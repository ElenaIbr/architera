"""Export scoped modernization workflow artifacts."""

import json
from datetime import UTC, datetime
from graphlib import TopologicalSorter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import BaseModel

from architera.export.json_exporter import JsonExporter
from architera.export.markdown_exporter import MarkdownExporter
from architera.workflow.checkpoint import atomic_write, guard
from architera.workflow.state import ScopedWorkflowState


class ScopedReportExporter:
    """Export available artifacts from a scoped modernization run."""

    def __init__(
        self,
        json_exporter: JsonExporter | None = None,
        markdown_exporter: MarkdownExporter | None = None,
    ) -> None:
        self.json_exporter = json_exporter if json_exporter is not None else JsonExporter()

        self.markdown_exporter = (
            markdown_exporter if markdown_exporter is not None else MarkdownExporter()
        )

    def export(
        self,
        state: ScopedWorkflowState,
        output_dir: Path,
        *,
        recovery: dict | None = None,
        keys: tuple[bytes, ...] = (),
    ) -> list[Path]:
        """Publish the completion marker only after all reports are durable."""
        if recovery is not None:
            with TemporaryDirectory(dir=output_dir.parent) as temp:
                staged = self.export(state, Path(temp))
                metadata = json.loads((Path(temp) / "run.json").read_bytes())
                for path in staged:
                    if path.name not in {"snapshot.json", "run.json"}:
                        atomic_write(output_dir / path.name, guard(path.read_bytes(), keys))
                data = json.dumps({**recovery, **metadata}, indent=2).encode()
                atomic_write(output_dir / "run.json", guard(data, keys))
                return [output_dir / path.name for path in staged]

        output_dir.mkdir(parents=True, exist_ok=True)

        exported: list[Path] = []

        exported.append(
            self.json_exporter.export_model(
                state["snapshot"],
                output_dir / "snapshot.json",
            )
        )

        analysis = state.get("analysis")

        if analysis is not None:
            exported.append(
                self.json_exporter.export_model(
                    analysis,
                    output_dir / "analysis.json",
                )
            )

            exported.append(
                self.markdown_exporter.export_analysis(
                    analysis,
                    output_dir / "analysis.md",
                )
            )

        roadmap = state.get("roadmap")

        if roadmap is not None:
            self._export_artifact(
                exported,
                output_dir,
                "roadmap",
                "Modernization Roadmap",
                roadmap,
            )

        scope = state.get("scope")

        if scope is not None:
            self._export_artifact(
                exported,
                output_dir,
                "scope",
                "Resolved Modernization Scope",
                scope,
            )

        plan = state.get("plan")

        if plan is not None:
            self._export_artifact(
                exported,
                output_dir,
                "plan",
                "Scoped Modernization Plan",
                plan,
            )

        draft_batch = state.get("draft_batch")

        if draft_batch is not None:
            self._export_artifact(
                exported,
                output_dir,
                "draft_tickets",
                "Draft Modernization Tickets",
                draft_batch,
            )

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
                    for investigation in (investigations.values())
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

        if state["refined_tickets"]:
            self._export_artifact(
                exported,
                output_dir,
                "tickets",
                "Refined Modernization Tickets",
                self._build_ticket_data(state),
            )

        if state["individual_evaluations"] or state.get("batch_evaluation") is not None:
            self._export_artifact(
                exported,
                output_dir,
                "evaluation",
                "Ticket Quality Evaluation",
                self._build_evaluation_data(state),
            )

        metadata = self._build_metadata(state)

        metadata["exported_files"] = [path.name for path in exported] + ["run.json"]

        exported.append(
            self.json_exporter.export_data(
                metadata,
                output_dir / "run.json",
            )
        )

        return exported

    @staticmethod
    def _build_ticket_data(
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Build a report without presenting partial results as final."""
        batch = state.get("refined_batch")
        evaluations = state["individual_evaluations"]
        pending_revisions = state["revision_actions"]

        tickets = []
        unresolved = {
            key
            for key, item in state["refined_tickets"].items()
            if not item.is_ready or key not in evaluations or not evaluations[key].passed
        }
        evaluation = state.get("batch_evaluation")
        if evaluation:
            unresolved.update(
                key
                for issue in evaluation.issues
                if issue.severity == "error"
                for key in issue.ticket_ids
            )
        dependencies = {key: item.dependencies for key, item in state["refined_tickets"].items()}
        unresolved.update(pending_revisions)
        for key in TopologicalSorter(dependencies).static_order():
            if key not in dependencies or unresolved.intersection(dependencies[key]):
                unresolved.add(key)
        for ticket_id, ticket in state["refined_tickets"].items():
            data = ticket.model_dump(mode="json")
            evaluation = evaluations.get(ticket_id)

            data["evaluation_passed"] = evaluation.passed if evaluation is not None else None

            data["revision_pending"] = ticket_id in pending_revisions
            data["blocked_by"] = sorted(set(ticket.dependencies) & unresolved)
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
            "human_approval_required": True,
        }

    @staticmethod
    def _build_evaluation_data(
        state: ScopedWorkflowState,
    ) -> dict[str, Any]:
        """Serialize individual and batch evaluation results."""
        individual_results = []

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
            "revision_history": state.get("revision_history", []),
            "termination_reason": state.get("termination_reason"),
            "pending_revision_actions": (state["revision_actions"]),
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
        """Build metadata without local paths or source snippets."""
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
            "termination_reason": (state["termination_reason"]),
            "request": state["request"].model_dump(mode="json"),
            "source_access_enabled": state["allow_source_access"],
            "structural_summary_enabled": state.get("allow_structural_summary", False),
            "revision_count": state["revision_count"],
            "revision_history": state.get("revision_history", []),
            "max_revisions": state["max_revisions"],
            "draft_ticket_count": (draft_batch.ticket_count if draft_batch is not None else 0),
            "ticket_count": len(state["refined_tickets"]),
            "investigated_ticket_count": len(state["investigations"]),
            "evaluated_ticket_count": len(state["individual_evaluations"]),
            "evaluation_passed": (evaluation.passed if evaluation is not None else None),
            "pending_ticket_ids": (state["pending_ticket_ids"]),
            "human_approval_required": True,
            "raw_evidence_content_included": False,
        }

    def _export_artifact(
        self,
        exported: list[Path],
        output_dir: Path,
        filename: str,
        title: str,
        artifact: BaseModel | dict[str, Any],
    ) -> None:
        """Export a structured artifact as JSON and Markdown."""
        data = artifact.model_dump(mode="json") if isinstance(artifact, BaseModel) else artifact

        exported.append(
            self.json_exporter.export_data(
                data,
                output_dir / f"{filename}.json",
            )
        )

        lines = [
            f"# {title}",
            "",
            *self._render_mapping(data),
        ]

        destination = output_dir / f"{filename}.md"

        destination.write_text(
            "\n".join(lines).rstrip() + "\n",
            encoding="utf-8",
        )

        exported.append(destination)

    @classmethod
    def _render_mapping(
        cls,
        data: dict[str, Any],
        level: int = 2,
    ) -> list[str]:
        """Render nested structured data as readable Markdown."""
        lines: list[str] = []
        heading = "#" * min(level, 6)

        for key, value in data.items():
            label = key.replace("_", " ").capitalize()

            lines.extend(
                [
                    f"{heading} {label}",
                    "",
                ]
            )

            lines.extend(
                cls._render_value(
                    value,
                    level + 1,
                )
            )

            lines.append("")

        return lines

    @classmethod
    def _render_value(
        cls,
        value: Any,
        level: int,
    ) -> list[str]:
        """Render a structured value recursively."""
        if value is None:
            return ["Not available."]

        if isinstance(value, dict):
            if not value:
                return ["None."]

            return cls._render_mapping(value, level)

        if isinstance(value, list):
            if not value:
                return ["None."]

            lines: list[str] = []

            for index, item in enumerate(value, start=1):
                if isinstance(item, dict):
                    label = (
                        item.get("id") or item.get("ticket_id") or item.get("path") or str(index)
                    )

                    heading = "#" * min(level, 6)

                    lines.extend(
                        [
                            f"{heading} {label}",
                            "",
                        ]
                    )

                    lines.extend(
                        cls._render_mapping(
                            item,
                            level + 1,
                        )
                    )
                else:
                    lines.append(f"- {item}")

            return lines

        if isinstance(value, bool):
            return ["Yes" if value else "No"]

        return [str(value)]
