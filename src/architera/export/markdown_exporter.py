"""Markdown export utilities for modernization reports."""

from pathlib import Path

from architera.models.analysis.architecture import ArchitectureAnalysis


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

    @staticmethod
    def _section(
        title: str,
        items: list[str],
        level: int = 2,
    ) -> list[str]:
        """Render a Markdown section containing a list."""
        heading = "#" * level
        lines = [f"{heading} {title}", ""]

        if items:
            lines.extend(f"- {item}" for item in items)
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
