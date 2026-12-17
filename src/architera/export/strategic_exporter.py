"""Export architecture analysis and strategic modernization reports."""

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import BaseModel

from architera.export.json_exporter import JsonExporter
from architera.export.markdown_exporter import MarkdownExporter
from architera.export.usage import export_usage
from architera.llm.usage import UsageReport
from architera.workflow.checkpoint import atomic_write, guard
from architera.workflow.state import StrategicWorkflowState


class StrategicReportExporter:
    """Export repository-level architecture and modernization artifacts.

    Provides shared report generation and publication functionality
    that can also be reused by the scoped modernization exporter.
    """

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
        state: StrategicWorkflowState,
        output_dir: Path,
        *,
        recovery: dict | None = None,
        usage: UsageReport | None = None,
        keys: tuple[bytes, ...] = (),
    ) -> list[Path]:
        """Generate reports and publish completion metadata last."""

        # Persistent workflow execution uses a temporary staging
        # directory before publishing reports to the run directory.
        if recovery is not None:
            with TemporaryDirectory(dir=output_dir.parent) as temp:
                staging_dir = Path(temp)

                staged = self.export(
                    state,
                    staging_dir,
                    usage=usage,
                    keys=keys,
                )

                metadata = json.loads((staging_dir / "run.json").read_bytes())

                # Preserve the original repository snapshot and publish
                # only generated reports into the existing run directory.
                for path in staged:
                    if path.name not in {"snapshot.json", "run.json"}:
                        atomic_write(
                            output_dir / path.name,
                            guard(path.read_bytes(), keys),
                        )

                # Combine persistent execution metadata with report metadata.
                data = json.dumps(
                    {
                        **recovery,
                        **metadata,
                    },
                    indent=2,
                ).encode()

                # Publish run.json last, after all reports are saved.
                atomic_write(
                    output_dir / "run.json",
                    guard(data, keys),
                )

                return [output_dir / path.name for path in staged]

        output_dir.mkdir(parents=True, exist_ok=True)

        # Generate reports using the appropriate exporter implementation.
        exported = self._export_reports(
            state,
            output_dir,
        )

        if usage is not None:
            exported.extend(export_usage(usage, output_dir, keys))

        # Build workflow-specific report metadata.
        metadata = self._build_metadata(state)

        metadata["exported_files"] = [path.name for path in exported] + ["run.json"]

        # Metadata is always exported after the other artifacts.
        exported.append(
            self.json_exporter.export_data(
                metadata,
                output_dir / "run.json",
            )
        )

        return exported

    def _export_reports(
        self,
        state: StrategicWorkflowState,
        output_dir: Path,
    ) -> list[Path]:
        """Export repository snapshot, architecture analysis and roadmap."""

        exported: list[Path] = []

        # Preserve the complete deterministic repository snapshot.
        exported.append(
            self.json_exporter.export_model(
                state["snapshot"],
                output_dir / "snapshot.json",
            )
        )

        # Export the architecture analysis when available.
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

        # Export the global modernization roadmap when available.
        roadmap = state.get("roadmap")

        if roadmap is not None:
            self._export_artifact(
                exported,
                output_dir,
                "roadmap",
                "Modernization Roadmap",
                roadmap,
            )

        return exported

    @staticmethod
    def _build_metadata(
        state: StrategicWorkflowState,
    ) -> dict[str, Any]:
        """Build metadata specific to strategic modernization."""

        snapshot = state["snapshot"]

        analysis = state.get("analysis")
        roadmap = state.get("roadmap")

        # An incomplete strategic result must not be presented
        # as a successfully completed modernization strategy.
        ready = analysis is not None and roadmap is not None

        initiative_count = (
            sum(len(phase.initiatives) for phase in roadmap.phases) if roadmap is not None else 0
        )

        return {
            "report_schema_version": "2.0",
            "workflow": "strategic",
            "repository_name": snapshot.repository_name,
            "exported_at": datetime.now(UTC).isoformat(),
            "commit_sha": (snapshot.git.commit_sha if snapshot.git is not None else None),
            "status": ("ready_for_review" if ready else "human_review_required"),
            "termination_reason": (
                None if ready else "Strategic modernization results are incomplete."
            ),
            # Strategic modernization does not use source investigation.
            "source_access_enabled": False,
            "structural_summary_enabled": state.get(
                "allow_structural_summary",
                False,
            ),
            "architecture_area_count": (
                len(analysis.area_assessments) if analysis is not None else 0
            ),
            "finding_count": (len(analysis.findings) if analysis is not None else 0),
            "roadmap_phase_count": (len(roadmap.phases) if roadmap is not None else 0),
            "roadmap_initiative_count": initiative_count,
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

        # Convert Pydantic models into JSON-compatible dictionaries.
        data = artifact.model_dump(mode="json") if isinstance(artifact, BaseModel) else artifact

        exported.append(
            self.json_exporter.export_data(
                data,
                output_dir / f"{filename}.json",
            )
        )

        # Generate a human-readable Markdown representation
        # from the same structured data.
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
        """Render dictionary fields as Markdown sections."""

        lines: list[str] = []

        # Markdown supports at most six heading levels.
        heading = "#" * min(level, 6)

        for key, value in data.items():
            # Convert field names into readable section headings.
            # Example: modernization_areas -> Modernization areas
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
        """Recursively convert structured values into Markdown."""

        if value is None:
            return ["Not available."]

        # Nested objects are rendered as additional sections.
        if isinstance(value, dict):
            if not value:
                return ["None."]

            return cls._render_mapping(value, level)

        # Lists of objects are rendered as sections.
        # Lists of simple values are rendered as bullet points.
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

        # Represent boolean values in a human-readable format.
        if isinstance(value, bool):
            return ["Yes" if value else "No"]

        return [str(value)]
