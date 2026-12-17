"""Scoped progress events. Never serialize state, exception messages or tool data."""

import logging
import re
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

from rich.console import Console
from rich.status import Status
from rich.text import Text

from architera.llm.usage import stage_context

logger = logging.getLogger(__name__)

stage_listener: ContextVar[Callable[[str], None] | None] = ContextVar(
    "stage_listener", default=None
)

STAGES = {
    "scan_repository": "Repository scan",
    "analyze": "Architecture analysis",
    "generate_roadmap": "Global roadmap",
    "resolve_scope": "Scope resolution",
    "generate_plan": "Scoped planning",
    "decompose_tickets": "Ticket decomposition",
    "select_ticket": "Ticket selection",
    "investigate_ticket": "Source investigation",
    "refine_ticket": "Ticket refinement",
    "evaluate_ticket": "Ticket evaluation",
    "schedule_revision": "Revision scheduling",
    "evaluate_batch": "Batch evaluation",
    "finalize": "Workflow outcome",
    "export_reports": "Report export",
}


class RichProgressHandler(logging.Handler):
    """Render the same restricted progress events as the plain CLI logger."""

    def __init__(self, console: Console):
        super().__init__()
        self.console = console
        self.spinner: Status | None = None

    def stop(self):
        if self.spinner is not None:
            self.spinner.stop()
            self.spinner = None

    def close(self):
        self.stop()
        super().close()

    def emit(self, record):
        name = getattr(record, "stage_name", "")
        label = STAGES.get(name, "Workflow")
        event = getattr(record, "event", None)
        if event is None:
            # Debug and scheduling messages use the same sanitized logging arguments.
            if record.levelno == logging.DEBUG:
                message = record.getMessage().removeprefix(f"stage={name} ")
                self.console.print(Text(f"  DEBUG  {message}", style="dim"))
            elif name == "schedule_revision":
                _, identifier, action, reason = record.args
                verb = "Reinvestigate" if action == "reinvestigate" else "Revise"
                self.console.print(Text(f"  {verb} {identifier} · {reason}", style="yellow"))
            return

        data = record.metrics
        if ticket := data.get("ticket_id"):
            label += f" · {ticket}"
        self.stop()
        if event == "start":
            self.spinner = self.console.status(Text(label, style="cyan"), spinner_style="cyan")
            self.spinner.start()
            return

        status = data.get("status")
        if event == "failed" or data.get("passed") is False:
            color, symbol = "red", "✗"
        elif (
            name == "schedule_revision"
            or data.get("action") in {"reinvestigate", "revise_ticket"}
            or data.get("warnings")
            or status
            in {
                "partial",
                "insufficient_evidence",
                "human_review_required",
                "revision_limit_reached",
                "source_access_required",
                "unresolved_scope",
            }
        ):
            color, symbol = "yellow", "!"
        else:
            color, symbol = "green", "✓"

        line = Text(f"{symbol} {label}", style=color)
        if "passed" in data:
            line.append(" · Passed" if data["passed"] else " · Failed")
        if status:
            line.append(" · " + status.replace("_", " ").capitalize())
        if "ticket" in data:
            line.append(f" · {data['ticket']}  {data['title']}")
        if "revisions" in data:
            line.append(
                f" · revisions {data['revisions']}",
                style="yellow" if name == "schedule_revision" else "dim",
            )
        for key in (
            "files",
            "changes",
            "tickets",
            "reports",
            "model_calls",
            "tool_calls",
            "errors",
            "warnings",
        ):
            if key in data:
                label = key.replace("_", " ")
                if data[key] == 1:
                    label = label.removesuffix("s")
                style = "dim"
                if data[key] and key in {"errors", "warnings"}:
                    style = "red" if key == "errors" else "yellow"
                line.append(f"  {data[key]} {label}", style=style)
        line.append(f"  {record.elapsed:.2f}s", style="dim")
        if reason := data.get("reason"):
            line.append(f"\n  {reason}", style="dim")
        self.console.print(line)


@contextmanager
def stage(name: str, *, ticket_id: str | None = None):
    if listener := stage_listener.get():
        listener(name)
    started = perf_counter()
    details = {"ticket_id": _safe_id(ticket_id)} if ticket_id else {}
    extra = {"stage_name": name, "metrics": details}
    logger.info(
        "stage=%s event=start", name, extra={**extra, "event": "start", "metrics": details.copy()}
    )
    token = stage_context.set((name, details.get("ticket_id")))
    try:
        yield details
    except Exception:
        elapsed = perf_counter() - started
        logger.error(
            "stage=%s event=failed duration=%.2fs",
            name,
            elapsed,
            extra={**extra, "event": "failed", "elapsed": elapsed},
        )
        raise
    finally:
        stage_context.reset(token)
    fields = " ".join(
        f'{key}="{value}"' if key == "title" else f"{key}={value}" for key, value in details.items()
    )
    elapsed = perf_counter() - started
    logger.info(
        "stage=%s event=complete duration=%.2fs %s",
        name,
        elapsed,
        fields,
        extra={**extra, "event": "complete", "elapsed": elapsed},
    )


def _safe_id(identifier: str) -> str:
    if re.fullmatch(r"[A-Za-z]{1,10}[-_]?\d{1,8}", identifier):
        return identifier
    return "[hidden]"


def _safe_title(title: str) -> str:
    # IDs and titles are model-generated. Reject unusual syntax and secret-like text.
    if not re.fullmatch(r"[\w .()-]{1,90}", title) or re.search(
        r"secret|token|key|password|credential|bearer|https?|sk-|gh[pousr]_|\w{20}|\w+_\w+|"
        r"\b(?:class|import|package|fun|def|const|val|var)\s",
        title,
        re.I,
    ):
        title = "[hidden]"
    return title


def progress(node):
    """Report selected metrics using only the state available to each node."""

    @wraps(node)
    def wrapped(state):
        name = node.__name__
        ticket_id = (
            state["current_ticket_id"]
            if name in {"investigate_ticket", "refine_ticket", "evaluate_ticket"}
            else None
        )
        with stage(name, ticket_id=ticket_id) as fields:
            result = node(state)
            if name == "select_ticket" and (current := result["current_ticket_id"]):
                ticket = next(t for t in state["draft_batch"].tickets if t.id == current)
                fields["ticket"] = _safe_id(ticket.id)
                fields["title"] = _safe_title(ticket.title)
                fields["action"] = state["revision_actions"].get(current, "investigate")
            if name == "generate_plan":
                fields["changes"] = len(result["plan"].changes)
            if name == "decompose_tickets":
                fields["tickets"] = result["draft_batch"].ticket_count
            if name == "investigate_ticket":
                investigation = result["investigations"][ticket_id]
                fields.update(
                    model_calls=investigation.model_calls,
                    tool_calls=investigation.tool_calls,
                    status=investigation.status,
                )
                logger.debug(
                    "stage=%s stop=%s evidence_count=%d",
                    name,
                    investigation.termination_reason,
                    len(investigation.evidence),
                    extra={"stage_name": name},
                )
            if name in {"evaluate_ticket", "evaluate_batch"}:
                evaluation = (
                    result["batch_evaluation"]
                    if name == "evaluate_batch"
                    else result["individual_evaluations"][ticket_id]
                )
                fields.update(
                    passed=evaluation.passed,
                    errors=evaluation.error_count,
                    warnings=evaluation.warning_count,
                )
            if name in {"select_ticket", "schedule_revision", "finalize"}:
                count = result.get("revision_count", state["revision_count"])
                fields["revisions"] = f"{count}/{state['max_revisions']}"
            if name == "schedule_revision":
                for identifier, action in result.get("revision_actions", {}).items():
                    issues = result["revision_feedback"].get(identifier, [])
                    categories = sorted({i.category for i in issues if i.severity == "error"})
                    logger.info(
                        "stage=%s ticket=%s action=%s reason=%s",
                        name,
                        _safe_id(identifier),
                        action,
                        ",".join(categories),
                        extra={"stage_name": name},
                    )
            if name == "finalize":
                fields["status"] = result.get("status", state["status"])
                fields["reason"] = result.get("termination_reason", state["termination_reason"])
            return result

    return wrapped
