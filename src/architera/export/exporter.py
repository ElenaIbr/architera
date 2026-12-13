"""Coordinate export of modernization workflow results."""

from datetime import UTC, datetime
from pathlib import Path

from architera.export.json_exporter import JsonExporter
from architera.export.markdown_exporter import MarkdownExporter
from architera.workflow.state import WorkflowState


class ReportExporter:
    """Export all available modernization workflow artifacts."""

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
        state: WorkflowState,
        output_dir: Path,
    ) -> list[Path]:
        """Export available workflow results and return generated paths."""
        output_dir.mkdir(parents=True, exist_ok=True)

        exported_files: list[Path] = []

        snapshot = state["snapshot"]
        analysis = state.get("analysis")
        roadmap = state.get("roadmap")
        batch = state.get("ticket_batch")
        evaluation = state.get("evaluation")
        initiative = state.get("selected_initiative")

        exported_files.append(
            self.json_exporter.export_model(
                snapshot,
                output_dir / "snapshot.json",
            )
        )

        if analysis is not None:
            exported_files.extend(
                [
                    self.json_exporter.export_model(
                        analysis,
                        output_dir / "analysis.json",
                    ),
                    self.markdown_exporter.export_analysis(
                        analysis,
                        output_dir / "analysis.md",
                    ),
                ]
            )

        if roadmap is not None:
            exported_files.extend(
                [
                    self.json_exporter.export_model(
                        roadmap,
                        output_dir / "roadmap.json",
                    ),
                    self.markdown_exporter.export_roadmap(
                        roadmap,
                        output_dir / "roadmap.md",
                    ),
                ]
            )

        if batch is not None:
            exported_files.extend(
                [
                    self.json_exporter.export_model(
                        batch,
                        output_dir / "tickets.json",
                    ),
                    self.markdown_exporter.export_tickets(
                        batch,
                        output_dir / "tickets.md",
                    ),
                ]
            )

        if evaluation is not None:
            evaluation_data = evaluation.model_dump(mode="json")

            evaluation_data.update(
                {
                    "passed": evaluation.passed,
                    "error_count": evaluation.error_count,
                    "warning_count": evaluation.warning_count,
                }
            )

            exported_files.extend(
                [
                    self.json_exporter.export_data(
                        evaluation_data,
                        output_dir / "evaluation.json",
                    ),
                    self.markdown_exporter.export_evaluation(
                        evaluation,
                        output_dir / "evaluation.md",
                    ),
                ]
            )

        metadata = {
            "repository_name": snapshot.repository_name,
            "exported_at": datetime.now(UTC).isoformat(),
            "commit_sha": (snapshot.git.commit_sha if snapshot.git is not None else None),
            "status": state["status"],
            "selected_initiative_id": (initiative.id if initiative is not None else None),
            "completed_initiatives": sorted(state["completed_ids"]),
            "revision_count": state["revision_count"],
            "max_revisions": state["max_revisions"],
            "evaluation_passed": (evaluation.passed if evaluation is not None else None),
            "ticket_count": (len(batch.tickets) if batch is not None else 0),
            "exported_files": [path.name for path in exported_files] + ["run.json"],
        }

        exported_files.append(
            self.json_exporter.export_data(
                metadata,
                output_dir / "run.json",
            )
        )

        return exported_files
