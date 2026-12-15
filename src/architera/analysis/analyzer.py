"""Analyze repository architecture using an LLM.

The analyzer uses repository metadata, a predefined architecture assessment
catalog, and a system prompt to generate a structured architecture analysis.

The generated analysis is validated against the catalog and corrected
if required architecture areas are missing or incorrectly represented.
"""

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
    """Generate and validate a comprehensive repository architecture analysis.

    The LLM interprets repository information and produces architectural
    assessments, findings, risks, and modernization recommendations.

    Deterministic Python validation ensures that the generated analysis
    covers all required architecture areas.
    """

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        catalog: ArchitectureAssessmentCatalog | None = None,
        max_corrections: int = 2,
    ) -> None:
        """Initialize the analyzer with its dependencies and configuration.

        Args:
            llm: Optional chat model. Uses the configured default model
                when not provided.
            catalog: Optional architecture assessment catalog.
                Uses the packaged catalog when not provided.
            max_corrections: Maximum number of additional LLM attempts
                after the initial analysis fails validation.
        """

        if max_corrections < 0:
            raise ValueError("Maximum analysis corrections must be non-negative.")

        # Accept injected dependencies to support different LLM providers
        # and allow unit testing without calling a real LLM.
        self.llm = llm if llm is not None else create_llm()

        # The catalog defines which architecture areas must be assessed.
        self.catalog = catalog if catalog is not None else load_architecture_catalog()

        self.max_corrections = max_corrections

        # Configure the LLM to return a structured Pydantic object
        # instead of an unstructured text response.
        self.structured_llm = self.llm.with_structured_output(ArchitectureAnalysis)

    def analyze(
        self,
        snapshot: RepositorySnapshot,
        *,
        allow_structural_summary: bool = False,
    ) -> ArchitectureAnalysis:
        """Generate a structured architecture analysis from a repository snapshot.

        Execution steps:
            1. Convert repository metadata into an LLM-readable context.
            2. Load the architecture assessment instructions.
            3. Request a structured analysis from the LLM.
            4. Validate coverage against the architecture catalog.
            5. Request corrections when validation fails.
            6. Return the validated analysis or raise an exception
               when the correction budget is exhausted.

        Args:
            snapshot: Structured repository information collected
                during the repository scanning stage.
            allow_structural_summary: Permit a bounded repository-wide structural summary.

        Returns:
            An architecture analysis that passes deterministic
            coverage validation.
        """

        # Convert the scanner output into a JSON context for the LLM.
        repository_context = build_context_json(
            snapshot, allow_structural_summary=allow_structural_summary
        )

        # Serialize the required architecture areas into JSON.
        catalog_context = self.catalog.model_dump_json()

        # Load the system instructions that describe how the LLM
        # should perform the architecture analysis.
        system_prompt = load_prompt("architecture")

        # Combine the assessment requirements and repository information.
        # XML-like tags help the LLM distinguish the context sections.
        base_context = (
            "<assessment_catalog>\n"
            f"{catalog_context}\n"
            "</assessment_catalog>\n\n"
            "<repository_context>\n"
            f"{repository_context}\n"
            "</repository_context>"
        )

        # No correction feedback is needed for the initial analysis.
        correction_context = ""

        # The initial analysis does not count as a correction.
        # For example, max_corrections=2 allows up to three LLM invocations.
        for attempt in range(self.max_corrections + 1):
            # Rebuild the messages for each attempt.
            # Subsequent attempts include feedback from the previous failure.
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=base_context + correction_context),
            ]

            try:
                # Request the architecture analysis from the LLM.
                # LangChain attempts to parse the response into
                # an ArchitectureAnalysis Pydantic object.
                result = self.structured_llm.invoke(messages)

            except OutputParserException:
                # The LLM response could not be parsed into
                # the expected structured output.

                # Stop if no correction attempts remain.
                if attempt == self.max_corrections:
                    raise

                # Ask the LLM to regenerate the complete response
                # using the required output schema.
                correction_context = (
                    "\n\n<validation_feedback>The previous response could not be parsed. "
                    "Return a complete ArchitectureAnalysis matching the required schema "
                    "and all catalog areas.</validation_feedback>"
                )

                # Skip coverage validation because no valid
                # ArchitectureAnalysis object was produced.
                continue

            # Ensure the structured LLM returned the expected object type.
            if not isinstance(result, ArchitectureAnalysis):
                raise TypeError("LLM returned an invalid architecture analysis.")

            # Validate catalog coverage using deterministic Python logic.
            # This does not require an additional LLM call.
            errors = self._get_coverage_errors(result)

            # Return immediately when all coverage requirements are satisfied.
            if not errors:
                return result

            # Coverage validation still fails and no attempts remain.
            # Include the validation errors in the exception.
            if attempt == self.max_corrections:
                raise ValueError(
                    "Architecture analysis coverage remains invalid "
                    f"after {attempt + 1} attempts: " + "; ".join(errors)
                )

            # Prepare the previous analysis and its validation errors
            # so the LLM can correct them during the next attempt.
            correction_context = self._build_correction_context(
                analysis=result,
                errors=errors,
            )

        # Defensive fallback. Under normal execution, the loop either
        # returns a validated analysis or raises an exception.
        raise RuntimeError("Architecture analysis correction loop terminated unexpectedly.")

    def _get_coverage_errors(
        self,
        analysis: ArchitectureAnalysis,
    ) -> list[str]:
        """Validate architecture assessment coverage against the catalog.

        Checks that:
            - Architecture area identifiers are not blank.
            - Architecture area identifiers are unique.
            - Every required catalog area has been assessed.
            - Known architecture areas use their exact catalog names.

        This method validates structural coverage only.
        It does not evaluate the correctness of architectural findings
        or the reliability of the supporting evidence.

        Args:
            analysis: Structured architecture analysis generated by the LLM.

        Returns:
            A list of validation errors. An empty list indicates
            that all coverage checks have passed.
        """

        # Extract the identifiers of all areas assessed by the LLM.
        area_ids = [area.id for area in analysis.area_assessments]

        # Convert the identifiers into a set for uniqueness
        # and missing-area checks.
        assessed_area_ids = set(area_ids)

        # Collect all validation errors instead of failing
        # after the first violation.
        errors: list[str] = []

        # Reject empty identifiers and identifiers containing only whitespace.
        if any(not area_id.strip() for area_id in area_ids):
            errors.append("Architecture area identifiers must not be empty.")

        # A smaller set means that the original list contains duplicates.
        if len(area_ids) != len(assessed_area_ids):
            errors.append("Architecture area identifiers must be unique.")

        # Find required catalog areas that the LLM did not assess.
        missing_area_ids = self.catalog.required_area_ids - assessed_area_ids

        if missing_area_ids:
            errors.append(f"Missing required architecture areas: {sorted(missing_area_ids)}")

        # Build a lookup table mapping catalog identifiers
        # to their expected human-readable names.
        expected_names = {area.id: area.name for area in self.catalog.areas}

        # Check that each known area uses its exact catalog name.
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
        """Build feedback for the next LLM correction attempt.

        Includes the complete previous analysis, deterministic validation
        errors, and instructions for correcting the response while
        preserving valid findings.

        This method only constructs a string. It does not call the LLM
        or modify the previous analysis.

        Args:
            analysis: Previously generated architecture analysis.
            errors: Coverage validation errors that must be corrected.

        Returns:
            Additional prompt context for the next LLM invocation.
        """

        # Format the validation errors as a readable bullet list.
        validation_feedback = "\n".join(f"- {error}" for error in errors)

        # Include the previous structured response and specific errors
        # so the LLM can correct the analysis rather than start blindly.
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
