"""Markdown export utilities for modernization reports."""

from pathlib import Path

from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.result import EvaluationResult
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.ticket.batch import TicketBatch


class MarkdownExporter:
    """Render modernization results as human-readable Markdown."""

    def export_analysis(
        self,
        analysis: ArchitectureAnalysis,
        destination: Path,
    ) -> Path:
        """Export architecture analysis."""
        lines = [
            "# Architecture Analysis",
            "",
            "## Summary",
            "",
            analysis.summary,
            "",
        ]

        lines.extend(self._section("Strengths", analysis.strengths))

        lines.extend(["## Architectural Findings", ""])

        if not analysis.findings:
            lines.extend(["No findings identified.", ""])

        for index, finding in enumerate(analysis.findings, start=1):
            lines.extend(
                [
                    f"### {index}. {finding.title}",
                    "",
                    f"**Category:** {finding.category}",
                    "",
                    f"**Confidence:** {finding.confidence:.0%}",
                    "",
                    finding.description,
                    "",
                    f"**Impact:** {finding.impact}",
                    "",
                    f"**Recommendation:** {finding.recommendation}",
                    "",
                ]
            )

            lines.extend(
                self._section(
                    "Evidence",
                    finding.evidence,
                    level=4,
                )
            )

        lines.extend(self._section("Risks", analysis.risks))
        lines.extend(
            self._section(
                "Modernization Areas",
                analysis.modernization_areas,
            )
        )
        lines.extend(self._section("Limitations", analysis.limitations))

        return self._write(lines, destination)

    def export_roadmap(
        self,
        roadmap: ModernizationRoadmap,
        destination: Path,
    ) -> Path:
        """Export the modernization roadmap."""
        lines = [
            "# Modernization Roadmap",
            "",
            "## Summary",
            "",
            roadmap.summary,
            "",
        ]

        lines.extend(self._section("Objectives", roadmap.objectives))

        lines.extend(["## Modernization Phases", ""])

        if not roadmap.phases:
            lines.extend(["No modernization phases proposed.", ""])

        for phase in roadmap.phases:
            lines.extend(
                [
                    f"### {phase.id}: {phase.title}",
                    "",
                    phase.description,
                    "",
                    f"**Objective:** {phase.objective}",
                    "",
                ]
            )

            lines.extend(
                self._section(
                    "Completion Criteria",
                    phase.completion_criteria,
                    level=4,
                    checklist=True,
                )
            )

            for initiative in phase.initiatives:
                dependencies = ", ".join(initiative.dependencies) or "None"

                lines.extend(
                    [
                        f"#### {initiative.id}: {initiative.title}",
                        "",
                        f"**Priority:** {initiative.priority}",
                        "",
                        f"**Estimated effort:** {initiative.estimated_effort}",
                        "",
                        f"**Dependencies:** {dependencies}",
                        "",
                        initiative.description,
                        "",
                        f"**Rationale:** {initiative.rationale}",
                        "",
                        f"**Expected outcome:** {initiative.expected_outcome}",
                        "",
                    ]
                )

                lines.extend(
                    self._section(
                        "Evidence",
                        initiative.evidence,
                        level=5,
                    )
                )

        lines.extend(self._section("Assumptions", roadmap.assumptions))
        lines.extend(self._section("Risks", roadmap.risks))
        lines.extend(
            self._section(
                "Success Criteria",
                roadmap.success_criteria,
                checklist=True,
            )
        )

        return self._write(lines, destination)

    def export_tickets(
        self,
        batch: TicketBatch,
        destination: Path,
    ) -> Path:
        """Export implementation tickets."""
        lines = [
            "# Modernization Tickets",
            "",
            f"**Initiative:** {batch.initiative_id}",
            "",
            "## Summary",
            "",
            batch.summary,
            "",
        ]

        for ticket in batch.tickets:
            dependencies = ", ".join(ticket.dependencies) or "None"

            lines.extend(
                [
                    "---",
                    "",
                    f"## {ticket.id}: {ticket.title}",
                    "",
                    f"**Priority:** {ticket.priority}",
                    "",
                    f"**Estimated effort:** {ticket.estimated_effort}",
                    "",
                    f"**Dependencies:** {dependencies}",
                    "",
                    ticket.description,
                    "",
                ]
            )

            sections = [
                ("Scope", ticket.scope, False),
                ("Out of Scope", ticket.out_of_scope, False),
                (
                    "Implementation Steps",
                    ticket.implementation_steps,
                    False,
                ),
                ("Deliverables", ticket.deliverables, True),
                (
                    "Acceptance Criteria",
                    ticket.acceptance_criteria,
                    True,
                ),
                (
                    "Testing Requirements",
                    ticket.testing_requirements,
                    True,
                ),
                ("Affected Files", ticket.affected_files, False),
                ("Evidence", ticket.evidence, False),
                ("Risks", ticket.risks, False),
                ("Assumptions", ticket.assumptions, False),
            ]

            for title, items, checklist in sections:
                lines.extend(
                    self._section(
                        title,
                        items,
                        level=3,
                        checklist=checklist,
                    )
                )

        lines.extend(self._section("Shared Assumptions", batch.assumptions))
        lines.extend(self._section("Shared Risks", batch.risks))

        return self._write(lines, destination)

    def export_evaluation(
        self,
        evaluation: EvaluationResult,
        destination: Path,
    ) -> Path:
        """Export ticket quality evaluation results."""
        status = "PASSED" if evaluation.passed else "FAILED"

        lines = [
            "# Ticket Quality Evaluation",
            "",
            f"**Initiative:** {evaluation.initiative_id}",
            "",
            f"**Automated evaluation:** {status}",
            "",
            f"**Blocking errors:** {evaluation.error_count}",
            "",
            f"**Warnings:** {evaluation.warning_count}",
            "",
            "## Summary",
            "",
            evaluation.summary,
            "",
            "## Issues",
            "",
        ]

        if not evaluation.issues:
            lines.extend(["No issues identified.", ""])

        for index, issue in enumerate(evaluation.issues, start=1):
            ticket_id = issue.ticket_id or "Batch-level"

            lines.extend(
                [
                    f"### {index}. [{issue.severity.upper()}] {issue.category}",
                    "",
                    f"**Ticket:** {ticket_id}",
                    "",
                    f"**Source:** {issue.source}",
                    "",
                    issue.description,
                    "",
                    f"**Recommendation:** {issue.recommendation}",
                    "",
                ]
            )

            lines.extend(
                self._section(
                    "Evidence",
                    issue.evidence,
                    level=4,
                )
            )

        lines.extend(self._section("Strengths", evaluation.strengths))
        lines.extend(self._section("Limitations", evaluation.limitations))

        lines.extend(
            [
                "## Human Review",
                "",
                "Automated evaluation does not replace human approval.",
                "",
            ]
        )

        return self._write(lines, destination)

    @staticmethod
    def _section(
        title: str,
        items: list[str],
        level: int = 2,
        checklist: bool = False,
    ) -> list[str]:
        """Render a Markdown section containing a list."""
        heading = "#" * level
        prefix = "- [ ]" if checklist else "-"

        lines = [f"{heading} {title}", ""]

        if items:
            lines.extend(f"{prefix} {item}" for item in items)
        else:
            lines.append("None.")

        lines.append("")

        return lines

    @staticmethod
    def _write(
        lines: list[str],
        destination: Path,
    ) -> Path:
        """Write rendered Markdown to the destination file."""
        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        destination.write_text(
            "\n".join(lines).rstrip() + "\n",
            encoding="utf-8",
        )

        return destination
