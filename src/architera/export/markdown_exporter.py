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
        """Export a comprehensive architecture analysis."""
        lines = [
            "# Architecture Analysis",
            "",
            "## Summary",
            "",
            analysis.summary,
            "",
        ]

        lines.extend(self._section("Strengths", analysis.strengths))

        lines.extend(
            [
                "## Architecture Area Assessments",
                "",
                f"Total assessed areas: {len(analysis.area_assessments)}",
                "",
            ]
        )

        for area in analysis.area_assessments:
            lines.extend(
                [
                    f"### {area.id}: {area.name}",
                    "",
                    f"**Status:** {area.status}",
                    "",
                    "**Current State:**",
                    "",
                    area.current_state,
                    "",
                    "**Desired State:**",
                    "",
                    area.desired_state,
                    "",
                ]
            )

            lines.extend(
                self._section(
                    "Modernization Opportunities",
                    area.modernization_opportunities,
                    level=4,
                )
            )

            lines.extend(
                self._section(
                    "Evidence",
                    area.evidence,
                    level=4,
                )
            )

            lines.extend(
                self._section(
                    "Limitations",
                    area.limitations,
                    level=4,
                )
            )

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
        ticket_batch: TicketBatch | None = None,
        evaluation: EvaluationResult | None = None,
    ) -> Path:
        """Export the modernization roadmap with ticket generation status."""

        initiatives = [initiative for phase in roadmap.phases for initiative in phase.initiatives]
        initiative_count = len(initiatives)
        generated_initiative_id = ticket_batch.initiative_id if ticket_batch is not None else None

        if ticket_batch is not None and not any(
            initiative.id == generated_initiative_id for initiative in initiatives
        ):
            raise ValueError("Ticket batch initiative is not present in the roadmap.")

        initiatives_with_tickets = int(ticket_batch is not None)
        ticket_count = len(ticket_batch.tickets) if ticket_batch is not None else 0
        generation_percentage = (
            initiatives_with_tickets / initiative_count * 100 if initiative_count else 0.0
        )

        evaluation_status = "Not evaluated"
        if evaluation is not None and evaluation.initiative_id == generated_initiative_id:
            evaluation_status = "Passed" if evaluation.passed else "Failed"

        lines = [
            "# Modernization Roadmap",
            "",
            "## Summary",
            "",
            roadmap.summary,
            "",
            "## Roadmap Overview",
            "",
            f"- Total phases: {len(roadmap.phases)}",
            f"- Total initiatives: {initiative_count}",
            f"- Assessed architecture areas: {len(roadmap.coverage)}",
            "",
        ]

        lines.extend(
            [
                "## Ticket Generation Progress",
                "",
                f"- Initiatives with tickets: {initiatives_with_tickets}/{initiative_count}",
                f"- Generated tickets: {ticket_count}",
                f"- Ticket generation progress: {generation_percentage:.1f}%",
                "",
                "This progress reflects ticket generation in the current run only, "
                "not implementation or completion.",
                "",
                "| Initiative | Priority | Ticket status | Tickets | Evaluation |",
                "| --- | --- | --- | ---: | --- |",
            ]
        )

        for initiative in initiatives:
            has_tickets = initiative.id == generated_initiative_id
            status = "Generated" if has_tickets else "Not generated"
            count = ticket_count if has_tickets else 0
            quality = evaluation_status if has_tickets else "N/A"
            title = " ".join(initiative.title.splitlines()).replace("|", r"\|")
            initiative_id = " ".join(initiative.id.splitlines()).replace("|", r"\|")

            lines.append(
                f"| {initiative_id}: {title} | {initiative.priority} "
                f"| {status} | {count} | {quality} |"
            )

        lines.append("")
        lines.extend(self._section("Objectives", roadmap.objectives))

        lines.extend(["## Architecture Coverage", ""])

        decisions = (
            "included",
            "deferred",
            "not_recommended",
            "requires_investigation",
        )

        for decision in decisions:
            count = sum(entry.decision == decision for entry in roadmap.coverage)

            lines.append(f"- **{decision}:** {count}")

        lines.append("")

        # Build a reverse index from initiatives to architecture areas.
        initiative_areas: dict[str, list[str]] = {}

        for entry in roadmap.coverage:
            initiative_ids = ", ".join(entry.initiative_ids) or "None"

            lines.extend(
                [
                    f"### {entry.area_id}",
                    "",
                    f"**Decision:** {entry.decision}",
                    "",
                    f"**Related initiatives:** {initiative_ids}",
                    "",
                    f"**Rationale:** {entry.rationale}",
                    "",
                ]
            )

            lines.extend(
                self._section(
                    "Prerequisites",
                    entry.prerequisites,
                    level=4,
                )
            )

            for initiative_id in dict.fromkeys(entry.initiative_ids):
                initiative_areas.setdefault(
                    initiative_id,
                    [],
                ).append(entry.area_id)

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

                related_areas = ", ".join(initiative_areas.get(initiative.id, [])) or "None"

                has_tickets = initiative.id == generated_initiative_id
                ticket_status = "Generated" if has_tickets else "Not generated"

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
                        f"**Architecture areas:** {related_areas}",
                        "",
                        f"**Ticket status:** {ticket_status}",
                        "",
                    ]
                )

                if has_tickets and ticket_batch is not None:
                    lines.extend(
                        [
                            f"**Generated tickets:** {ticket_count}",
                            "",
                            f"**Automated evaluation:** {evaluation_status}",
                            "",
                            "**Ticket report:** [tickets.md](tickets.md)",
                            "",
                            "**Implementation tickets:**",
                            "",
                        ]
                    )

                    for ticket in ticket_batch.tickets:
                        lines.append(f"- {ticket.id}: {ticket.title}")

                    lines.append("")

                lines.extend(
                    [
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
