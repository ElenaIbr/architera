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
    """Generate focused modernization plans from global strategies."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        validator: PlanValidator | None = None,
        max_corrections: int = 2,
    ) -> None:
        if max_corrections < 0:
            raise ValueError("Maximum corrections must be non-negative.")

        self.llm = llm if llm is not None else create_llm()

        self.validator = validator if validator is not None else PlanValidator()

        self.max_corrections = max_corrections

        self.structured_llm = self.llm.with_structured_output(ScopedModernizationPlan)

    def generate(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        analysis: ArchitectureAnalysis,
        roadmap: ModernizationRoadmap,
        scope: ResolvedScope,
    ) -> ScopedModernizationPlan:
        """Generate a validated scoped modernization plan."""
        if scope.status == "unresolved":
            return self._build_unresolved_scope_plan(scope)

        context = self._build_context(
            snapshot=snapshot,
            request=request,
            analysis=analysis,
            roadmap=roadmap,
            scope=scope,
        )

        system_prompt = load_prompt("scoped_plan")

        correction_context = ""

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

            if not isinstance(
                result,
                ScopedModernizationPlan,
            ):
                raise TypeError("Expected ScopedModernizationPlan from the language model.")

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

            correction_context = self._build_correction_context(
                previous_output=result.model_dump_json(),
                errors=errors,
            )

        raise RuntimeError("Scoped planning terminated unexpectedly.")

    def _build_context(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        analysis: ArchitectureAnalysis,
        roadmap: ModernizationRoadmap,
        scope: ResolvedScope,
    ) -> str:
        """Build the evidence context for scoped planning."""
        repository_context = build_repository_context(snapshot)

        return (
            "<modernization_request>\n"
            f"{request.model_dump_json()}\n"
            "</modernization_request>\n\n"
            "<repository_context>\n"
            f"{json.dumps(repository_context, ensure_ascii=False)}\n"
            "</repository_context>\n\n"
            "<architecture_analysis>\n"
            f"{analysis.model_dump_json()}\n"
            "</architecture_analysis>\n\n"
            "<modernization_roadmap>\n"
            f"{roadmap.model_dump_json()}\n"
            "</modernization_roadmap>\n\n"
            "<resolved_scope>\n"
            f"{scope.model_dump_json()}\n"
            "</resolved_scope>"
        )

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
            objective=("Establish reliable modernization scope boundaries."),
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
            "Defer changes that cannot satisfy the constraints.\n"
            "Return an empty plan if no coherent iteration "
            "can be produced.\n"
            "Return a complete corrected ScopedModernizationPlan."
        )
