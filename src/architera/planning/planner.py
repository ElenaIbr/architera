"""LLM-powered scoped modernization planning."""

import json

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.context.builder import build_repository_context
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.planning.plan import ScopedModernizationPlan
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.planning.plan_validator import PlanValidator
from architera.prompts.loader import load_prompt


class ScopedPlanner:
    """Generate evidence-based modernization plans for a resolved scope.

    Planning is driven by repository evidence, user objectives,
    and established scope boundaries.

    Existing architecture assessments and modernization roadmaps
    may provide additional strategic context but are not required.
    """

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        validator: PlanValidator | None = None,
        max_corrections: int = 2,
    ) -> None:
        if max_corrections < 0:
            raise ValueError("Maximum corrections must be non-negative.")

        # Initialize the LLM and deterministic plan validator.
        self.llm = llm if llm is not None else create_llm()

        self.validator = validator if validator is not None else PlanValidator()

        self.max_corrections = max_corrections

        # Require the LLM to produce a structured modernization plan.
        self.structured_llm = self.llm.with_structured_output(ScopedModernizationPlan)

    def generate(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        scope: ResolvedScope,
        analysis: ArchitectureAnalysis | None = None,
        roadmap: ModernizationRoadmap | None = None,
    ) -> ScopedModernizationPlan:
        """Generate a validated scoped modernization plan.

        Planning can operate independently of the strategic workflow.

        Any supplied architecture analysis or roadmap is treated
        as advisory context rather than a mandatory strategy.
        """

        # Planning cannot proceed without a sufficiently identified scope.
        # Return a non-actionable plan without consuming LLM resources.
        if scope.status == "unresolved":
            return self._build_unresolved_scope_plan(scope)

        context = self._build_context(
            snapshot=snapshot,
            request=request,
            scope=scope,
            analysis=analysis,
            roadmap=roadmap,
        )

        system_prompt = load_prompt("scoped_plan")

        correction_context = ""

        # Generate the initial plan and allow a bounded number
        # of correction attempts when validation fails.
        for attempt in range(self.max_corrections + 1):
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=context + correction_context),
            ]

            try:
                result = self.structured_llm.invoke(messages)

            except OutputParserException as error:
                if attempt >= self.max_corrections:
                    raise ValueError(
                        "Scoped planning failed to produce valid structured output."
                    ) from error

                correction_context = self._build_correction_context(
                    previous_output=error.llm_output or "",
                    errors=[str(error.__cause__ or error)],
                )

                continue

            if not isinstance(result, ScopedModernizationPlan):
                raise TypeError("Expected ScopedModernizationPlan from the language model.")

            # Validate the proposed changes against the user request,
            # resolved scope, and any supplied strategic context.
            errors = self.validator.validate(
                request=request,
                scope=scope,
                roadmap=roadmap,
                plan=result,
            )

            if not errors:
                return result

            if attempt >= self.max_corrections:
                raise ValueError("Scoped plan validation failed: " + "; ".join(errors))

            # Provide actionable validation feedback for the next attempt.
            correction_context = self._build_correction_context(
                previous_output=result.model_dump_json(),
                errors=errors,
            )

        raise RuntimeError("Scoped planning terminated unexpectedly.")

    def _build_context(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        scope: ResolvedScope,
        analysis: ArchitectureAnalysis | None = None,
        roadmap: ModernizationRoadmap | None = None,
    ) -> str:
        """Build the evidence context for scoped planning."""

        repository_context = build_repository_context(snapshot)

        # The request, repository evidence and resolved scope
        # are the mandatory inputs for scoped modernization.
        sections = [
            f"<modernization_request>\n{request.model_dump_json()}\n</modernization_request>",
            "<repository_context>\n"
            f"{json.dumps(repository_context, ensure_ascii=False)}\n"
            "</repository_context>",
        ]

        # Include strategic artifacts only when explicitly supplied.
        # Their absence must not prevent scoped planning.
        if analysis is not None:
            sections.append(
                f"<architecture_analysis>\n{analysis.model_dump_json()}\n</architecture_analysis>"
            )

        if roadmap is not None:
            sections.append(
                f"<modernization_roadmap>\n{roadmap.model_dump_json()}\n</modernization_roadmap>"
            )

        # The resolved scope establishes the boundaries of
        # the proposed modernization changes.
        sections.append(f"<resolved_scope>\n{scope.model_dump_json()}\n</resolved_scope>")

        return "\n\n".join(sections)

    def _build_unresolved_scope_plan(
        self,
        scope: ResolvedScope,
    ) -> ScopedModernizationPlan:
        """Return a non-actionable plan without invoking the LLM."""

        return ScopedModernizationPlan(
            title=f"{scope.name} modernization",
            summary=(
                "No modernization changes were planned because "
                "the requested scope could not be resolved."
            ),
            objective="Establish reliable modernization scope boundaries.",
            changes=[],
            deferred_changes=[
                "Modernization planning is deferred until the requested scope can be resolved."
            ],
            out_of_scope=list(scope.out_of_scope),
            success_criteria=[],
            assumptions=[],
            risks=[
                "Insufficient evidence to establish reliable modernization boundaries.",
                *scope.limitations,
            ],
        )

    def _build_correction_context(
        self,
        previous_output: str,
        errors: list[str],
    ) -> str:
        """Build feedback for correcting an invalid scoped plan."""

        return (
            "\n\n"
            "<previous_plan>\n"
            f"{previous_output}\n"
            "</previous_plan>\n\n"
            "<validation_errors>\n"
            f"{json.dumps(errors, ensure_ascii=False)}\n"
            "</validation_errors>\n\n"
            "The previous modernization plan failed validation.\n"
            "Correct all reported validation errors.\n"
            "Preserve valid planned changes where possible.\n"
            "Respect the resolved scope boundaries.\n"
            "Prioritize the user goal. Only enforce actual technical prerequisites.\n"
            "Respect the requested ticket budget.\n"
            "Do not invent components or initiative identifiers.\n"
            "Reference strategic initiatives only when a roadmap is provided.\n"
            "Defer changes that cannot satisfy the constraints.\n"
            "Return an empty plan if no coherent iteration "
            "can be produced.\n"
            "Return a complete corrected ScopedModernizationPlan."
        )
