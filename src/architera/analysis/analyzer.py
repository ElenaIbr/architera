"""LLM-based comprehensive repository architecture analysis."""

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.analysis.catalog import (
    ArchitectureAssessmentCatalog,
    load_architecture_catalog,
)
from architera.context.builder import build_context_json
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.snapshot import RepositorySnapshot
from architera.prompts.loader import load_prompt


class ArchitectureAnalyzer:
    """Analyze repository architecture with deterministic coverage validation."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        catalog: ArchitectureAssessmentCatalog | None = None,
        max_corrections: int = 2,
    ) -> None:
        if max_corrections < 0:
            raise ValueError("Maximum analysis corrections must be non-negative.")

        self.llm = llm if llm is not None else create_llm()

        self.catalog = catalog if catalog is not None else load_architecture_catalog()

        self.max_corrections = max_corrections

        self.structured_llm = self.llm.with_structured_output(ArchitectureAnalysis)

    def analyze(
        self,
        snapshot: RepositorySnapshot,
    ) -> ArchitectureAnalysis:
        """Generate, validate and correct a comprehensive architecture analysis."""

        repository_context = build_context_json(snapshot)
        catalog_context = self.catalog.model_dump_json()

        system_prompt = load_prompt("architecture")

        base_context = (
            "<assessment_catalog>\n"
            f"{catalog_context}\n"
            "</assessment_catalog>\n\n"
            "<repository_context>\n"
            f"{repository_context}\n"
            "</repository_context>"
        )

        correction_context = ""

        for attempt in range(self.max_corrections + 1):
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=base_context + correction_context),
            ]

            try:
                result = self.structured_llm.invoke(messages)
            except OutputParserException:
                if attempt == self.max_corrections:
                    raise
                correction_context = (
                    "\n\n<validation_feedback>The previous response could not be parsed. "
                    "Return a complete ArchitectureAnalysis matching the required schema "
                    "and all catalog areas.</validation_feedback>"
                )
                continue

            if not isinstance(result, ArchitectureAnalysis):
                raise TypeError("LLM returned an invalid architecture analysis.")

            errors = self._get_coverage_errors(result)

            if not errors:
                return result

            if attempt == self.max_corrections:
                raise ValueError(
                    "Architecture analysis coverage remains invalid "
                    f"after {attempt + 1} attempts: " + "; ".join(errors)
                )

            correction_context = self._build_correction_context(
                analysis=result,
                errors=errors,
            )

        raise RuntimeError("Architecture analysis correction loop terminated unexpectedly.")

    def _get_coverage_errors(
        self,
        analysis: ArchitectureAnalysis,
    ) -> list[str]:
        """Collect deterministic architecture coverage validation errors."""

        area_ids = [area.id for area in analysis.area_assessments]

        assessed_area_ids = set(area_ids)

        errors: list[str] = []

        if any(not area_id.strip() for area_id in area_ids):
            errors.append("Architecture area identifiers must not be empty.")

        if len(area_ids) != len(assessed_area_ids):
            errors.append("Architecture area identifiers must be unique.")

        missing_area_ids = self.catalog.required_area_ids - assessed_area_ids

        if missing_area_ids:
            errors.append(f"Missing required architecture areas: {sorted(missing_area_ids)}")

        expected_names = {area.id: area.name for area in self.catalog.areas}

        for area in analysis.area_assessments:
            expected_name = expected_names.get(area.id)

            if expected_name is not None and area.name != expected_name:
                errors.append(f"Area {area.id} must use the catalog name: {expected_name}")

        return errors

    @staticmethod
    def _build_correction_context(
        analysis: ArchitectureAnalysis,
        errors: list[str],
    ) -> str:
        """Build actionable feedback for correcting an incomplete analysis."""

        validation_feedback = "\n".join(f"- {error}" for error in errors)

        return (
            "\n\n"
            "<previous_analysis>\n"
            f"{analysis.model_dump_json()}\n"
            "</previous_analysis>\n\n"
            "<validation_feedback>\n"
            f"{validation_feedback}\n"
            "</validation_feedback>\n\n"
            "The previous architecture analysis failed deterministic "
            "coverage validation.\n\n"
            "Correct all reported validation errors.\n"
            "Include exactly one assessment for every required catalog area.\n"
            "Use the exact identifiers and names from the assessment catalog.\n"
            "Preserve valid assessments, findings, and recommendations.\n"
            "Use requires_investigation when repository evidence is insufficient.\n"
            "Do not invent evidence to complete missing assessments.\n"
            "Ensure consistency between all sections of the analysis.\n"
            "Return the complete corrected ArchitectureAnalysis object, "
            "not a partial response or a list of changes."
        )
