"""LLM-powered decomposition of scoped modernization plans."""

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
from architera.models.ticket.draft_batch import DraftTicketBatch
from architera.planning.plan_validator import PlanValidator
from architera.prompts.loader import load_prompt
from architera.ticket.decomposition_validator import DecompositionValidator


class TicketDecomposer:
    """Decompose scoped modernization plans into engineering ticket drafts."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        validator: DecompositionValidator | None = None,
        max_corrections: int = 2,
    ) -> None:
        if max_corrections < 0:
            raise ValueError("Maximum corrections must be non-negative.")

        self.llm = llm if llm is not None else create_llm()

        self.validator = validator if validator is not None else DecompositionValidator()

        self.max_corrections = max_corrections

        self.structured_llm = self.llm.with_structured_output(DraftTicketBatch)

    def decompose(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
        analysis: ArchitectureAnalysis | None = None,
        roadmap: ModernizationRoadmap | None = None,
    ) -> DraftTicketBatch:
        """Generate a validated batch of draft implementation tickets."""
        if scope.status == "unresolved":
            raise ValueError("Cannot decompose a plan with an unresolved scope.")

        if not plan.changes:
            raise ValueError("Cannot decompose an empty modernization plan.")

        # Ticket corrections cannot repair invalid references in the input plan.
        errors = PlanValidator.validate_initiatives(roadmap=roadmap, plan=plan)
        if errors:
            raise ValueError("Invalid scoped plan: " + "; ".join(errors))

        context = self._build_context(
            snapshot=snapshot,
            request=request,
            analysis=analysis,
            roadmap=roadmap,
            scope=scope,
            plan=plan,
        )

        system_prompt = load_prompt("decomposition")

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
                        "Ticket decomposition failed to produce valid structured output."
                    ) from error

                correction_context = self._build_correction_context(
                    previous_output=error.llm_output or "",
                    errors=[str(error.__cause__ or error)],
                )

                continue

            if not isinstance(result, DraftTicketBatch):
                raise TypeError("Expected DraftTicketBatch from the language model.")

            errors = self.validator.validate(
                request=request,
                scope=scope,
                roadmap=roadmap,
                plan=plan,
                batch=result,
            )

            if not errors:
                return result

            if attempt >= self.max_corrections:
                raise ValueError("Ticket decomposition validation failed: " + "; ".join(errors))

            correction_context = self._build_correction_context(
                previous_output=result.model_dump_json(),
                errors=errors,
            )

        raise RuntimeError("Ticket decomposition terminated unexpectedly.")

    def _build_context(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        scope: ResolvedScope,
        plan: ScopedModernizationPlan,
        analysis: ArchitectureAnalysis | None = None,
        roadmap: ModernizationRoadmap | None = None,
    ) -> str:
        """Build the evidence context for ticket decomposition."""
        repository_context = build_repository_context(snapshot)

        sections = [
            f"<modernization_request>\n{request.model_dump_json()}\n</modernization_request>",
            "<repository_context>\n"
            f"{json.dumps(repository_context, ensure_ascii=False)}\n"
            "</repository_context>",
            f"<resolved_scope>\n{scope.model_dump_json()}\n</resolved_scope>",
            f"<scoped_modernization_plan>\n{plan.model_dump_json()}\n</scoped_modernization_plan>",
        ]
        if analysis is not None:
            sections.append(
                f"<architecture_analysis>\n{analysis.model_dump_json()}\n</architecture_analysis>"
            )
        if roadmap is not None:
            sections.append(
                f"<modernization_roadmap>\n{roadmap.model_dump_json()}\n</modernization_roadmap>"
            )

        return "\n\n".join(sections)

    def _build_correction_context(
        self,
        previous_output: str,
        errors: list[str],
    ) -> str:
        """Build feedback for correcting an invalid ticket batch."""
        return (
            "\n\n"
            "<previous_draft_batch>\n"
            f"{previous_output}\n"
            "</previous_draft_batch>\n\n"
            "<validation_errors>\n"
            f"{json.dumps(errors, ensure_ascii=False)}\n"
            "</validation_errors>\n\n"
            "The previous ticket decomposition failed validation.\n"
            "Correct all reported validation errors.\n"
            "Preserve valid tickets and identifiers where possible.\n"
            "Cover every planned change.\n"
            "Keep only the initiative IDs of the referenced changes.\n"
            "Respect the resolved scope boundaries.\n"
            "Preserve required implementation dependencies.\n"
            "Respect the maximum ticket budget.\n"
            "Choose task types based on scoped evidence and actual uncertainty.\n"
            "Provide concrete and non-duplicated investigation "
            "questions for every ticket.\n"
            "Do not invent repository components or technical facts.\n"
            "Do not silently omit planned changes or prerequisites.\n"
            "Return a complete corrected DraftTicketBatch."
        )
