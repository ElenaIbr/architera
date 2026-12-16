"""LLM-powered resolution of modernization scopes."""

import json
from dataclasses import asdict

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.context.builder import build_repository_context
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.planning.request import ModernizationRequest
from architera.models.planning.scope import ResolvedScope
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.planning.discovery import CandidateDiscovery, supporting_candidates
from architera.planning.validator import ScopeValidator
from architera.prompts.loader import load_prompt
from architera.roadmap.prioritizer import InitiativePrioritizer


class ScopeResolver:
    """Resolve modernization scope using repository evidence.

    Scope resolution can operate independently of strategic analysis.
    Existing architecture analysis and modernization roadmaps may
    optionally provide additional context.
    """

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        discovery: CandidateDiscovery | None = None,
        validator: ScopeValidator | None = None,
        max_candidates: int = 100,
        max_corrections: int = 2,
    ) -> None:
        if max_candidates < 1:
            raise ValueError("Maximum candidates must be positive.")

        if max_corrections < 0:
            raise ValueError("Maximum corrections must be non-negative.")

        # Initialize the LLM and deterministic scope resolution components.
        self.llm = llm if llm is not None else create_llm()

        self.discovery = discovery if discovery is not None else CandidateDiscovery()

        self.validator = validator if validator is not None else ScopeValidator()

        self.prioritizer = InitiativePrioritizer()

        self.max_candidates = max_candidates
        self.max_corrections = max_corrections

        # Require the LLM to return a structured ResolvedScope object.
        self.structured_llm = self.llm.with_structured_output(ResolvedScope)

    def resolve(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        analysis: ArchitectureAnalysis | None = None,
        roadmap: ModernizationRoadmap | None = None,
    ) -> ResolvedScope:
        """Resolve the scope of the requested modernization iteration.

        Repository evidence and the user's request are the primary inputs.
        Strategic analysis and roadmap information are optional.
        """

        context = self._build_context(
            snapshot=snapshot,
            request=request,
            analysis=analysis,
            roadmap=roadmap,
        )

        system_prompt = load_prompt("scope")

        correction_context = ""

        # Generate the initial scope and allow a bounded number
        # of correction attempts if validation fails.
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
                        "Scope resolution failed to produce valid structured output."
                    ) from error

                correction_context = self._build_correction_context(
                    previous_output=error.llm_output or "",
                    errors=[str(error.__cause__ or error)],
                )

                continue

            if not isinstance(result, ResolvedScope):
                raise TypeError("Expected ResolvedScope from the language model.")

            # Validate the resolved scope against the actual repository
            # inventory and explicit user constraints.
            errors = self.validator.validate(
                snapshot=snapshot,
                request=request,
                scope=result,
            )

            if not errors:
                return result

            if attempt >= self.max_corrections:
                raise ValueError("Scope validation failed: " + "; ".join(errors))

            # Provide validation feedback for the next LLM attempt.
            correction_context = self._build_correction_context(
                previous_output=result.model_dump_json(),
                errors=errors,
            )

        raise RuntimeError("Scope resolution terminated unexpectedly.")

    def _build_context(
        self,
        snapshot: RepositorySnapshot,
        request: ModernizationRequest,
        analysis: ArchitectureAnalysis | None = None,
        roadmap: ModernizationRoadmap | None = None,
    ) -> str:
        """Build the evidence context for scope resolution."""

        # Explicit user intent takes precedence over strategic recommendations.
        discovery_focus = self._get_discovery_focus(
            request=request,
            roadmap=roadmap,
        )

        candidates = []

        # Discover repository components relevant to the requested focus.
        if discovery_focus:
            candidates = self.discovery.discover(
                snapshot=snapshot,
                focus=discovery_focus,
                max_candidates=self.max_candidates,
            )

        repository_context = build_repository_context(snapshot)

        candidate_context = {
            "discovery_focus": discovery_focus,
            "supporting_candidates": supporting_candidates(
                snapshot,
                " ".join(filter(None, (discovery_focus, request.goal))),
                candidates,
                self.max_candidates,
            ),
            "candidate_count": len(candidates),
            "candidate_limit": self.max_candidates,
            "candidates": [asdict(candidate) for candidate in candidates],
        }

        # Required context is always available, regardless of whether
        # a strategic modernization workflow has been executed.
        sections = [
            f"<modernization_request>\n{request.model_dump_json()}\n</modernization_request>",
            "<repository_context>\n"
            f"{json.dumps(repository_context, ensure_ascii=False)}\n"
            "</repository_context>",
        ]

        # Include existing strategic artifacts only when provided.
        if analysis is not None:
            sections.append(
                f"<architecture_analysis>\n{analysis.model_dump_json()}\n</architecture_analysis>"
            )

        if roadmap is not None:
            sections.append(
                f"<modernization_roadmap>\n{roadmap.model_dump_json()}\n</modernization_roadmap>"
            )

        # Candidate components provide deterministic repository evidence
        # for the LLM to use during scope resolution.
        sections.append(
            "<candidate_components>\n"
            f"{json.dumps(candidate_context, ensure_ascii=False)}\n"
            "</candidate_components>"
        )

        return "\n\n".join(sections)

    def _get_discovery_focus(
        self,
        request: ModernizationRequest,
        roadmap: ModernizationRoadmap | None = None,
    ) -> str | None:
        """Determine the initial focus for candidate discovery."""

        # Prefer an explicitly requested component or feature.
        if request.focus:
            return request.focus

        # Otherwise, use the requested modernization objective.
        if request.goal:
            return request.goal

        # An existing roadmap may provide a fallback initiative
        # when the user has not specified a focus or goal.
        if roadmap is None:
            return None

        initiative = self.prioritizer.select_next(roadmap)

        if initiative is None:
            return None

        return initiative.title

    def _build_correction_context(
        self,
        previous_output: str,
        errors: list[str],
    ) -> str:
        """Build feedback for correcting an invalid resolved scope."""
        return (
            "\n\n"
            "<previous_scope>\n"
            f"{previous_output}\n"
            "</previous_scope>\n\n"
            "<validation_errors>\n"
            f"{json.dumps(errors, ensure_ascii=False)}\n"
            "</validation_errors>\n\n"
            "The previous scope resolution failed validation.\n"
            "Correct all reported validation errors.\n"
            "Preserve valid components and supporting evidence.\n"
            "Do not invent repository paths or relationships.\n"
            "If evidence is insufficient, use an appropriate "
            "incomplete resolution status.\n"
            "Return a complete corrected ResolvedScope."
        )
