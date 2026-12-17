"""Private operational reports shared by both workflows."""

import json
from pathlib import Path

from architera.llm.usage import TOKEN_FIELDS, Totals, UsageReport
from architera.workflow.checkpoint import atomic_write, guard

NOTES = (
    "Token counts are provider-reported subtotals. Unknown means unavailable. "
    "See reported_attempts in JSON for coverage of each field.",
    "Attempts include retries. A model response counts as successful even if parsing fails.",
    "Workflow time excludes downtime and export. LLM time sums attempts and excludes retry delays.",
    "Costs are estimates using configured flat USD rates, never provider bills. "
    "Incomplete input or output counts or missing rates leave cost unknown.",
)


def _cost(totals: Totals):
    cost = totals.estimated_cost_usd
    return "unknown" if cost is None else f"${cost:.8f}"


def summary(report: UsageReport) -> str:
    row = report.overall
    tokens = row.total_tokens if row.total_tokens is not None else "unknown"
    partial = " (partial)" if report.prior_usage_unknown or row.availability == "partial" else ""
    return (
        f"LLM usage: {row.logical_calls} calls, {row.provider_attempts} attempts "
        f"({row.retries} retries), tokens {tokens}{partial}, estimated cost {_cost(row)}, "
        f"LLM {row.llm_seconds:.2f}s, workflow {report.workflow_seconds:.2f}s"
    )


def _table(rows: dict[str, Totals]) -> list[str]:
    headers = [
        "Group",
        "Calls",
        "Attempts",
        "Succeeded",
        "Failed",
        "Retries",
        "LLM seconds",
        "Input",
        "Output",
        "Total",
        "Cached input",
        "Cache creation",
        "Reasoning",
        "Total coverage",
        "Estimated USD",
    ]
    lines = [" | ".join(headers), " | ".join(["---"] * len(headers))]
    for label, totals in rows.items():
        fields = [
            label,
            totals.logical_calls,
            totals.provider_attempts,
            totals.successful_attempts,
            totals.failed_attempts,
            totals.retries,
            f"{totals.llm_seconds:.3f}",
            *(getattr(totals, k) for k in TOKEN_FIELDS),
            totals.availability,
            _cost(totals),
        ]
        lines.append(" | ".join("unknown" if value is None else str(value) for value in fields))
    return lines


def export_usage(report: UsageReport, directory: Path, keys: tuple[bytes, ...]) -> list[Path]:
    notes = list(NOTES)
    if report.prior_usage_unknown:
        notes.append("Earlier checkpoints lacked usage data. Only subsequent activity is included.")
    lines = [
        "# LLM usage",
        "",
        f"Provider `{report.provider}` · Model `{report.model}`",
        "",
        summary(report),
        "",
        *_table({"Run": report.overall}),
        "",
        "## By stage",
        "",
        *_table(report.by_stage),
    ]
    if report.by_ticket:
        lines.extend(["", "## By ticket", "", *_table(report.by_ticket)])
    lines.extend(["", "## Limitations", "", *(f"- {note}" for note in notes), ""])
    paths = [directory / "usage.json", directory / "usage.md"]
    data = {**report.model_dump(mode="json"), "limitations": notes}
    atomic_write(paths[0], guard(json.dumps(data, indent=2, allow_nan=False).encode(), keys))
    atomic_write(paths[1], guard("\n".join(lines).encode(), keys))
    return paths
