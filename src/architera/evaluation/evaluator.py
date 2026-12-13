"""Combined deterministic and semantic ticket quality evaluation."""

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.context.builder import build_context_json
from architera.evaluation.validator import DeterministicValidator
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.result import EvaluationResult
from architera.models.roadmap.initiative import ModernizationInitiative
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.batch import TicketBatch
from architera.prompts.loader import load_prompt


class TicketEvaluator:
    """Evaluate generated tickets using deterministic and semantic checks."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        validator: DeterministicValidator | None = None,
    ) -> None:
        self.llm = llm if llm is not None else create_llm()

        self.validator = validator if validator is not None else DeterministicValidator()

        self.structured_llm = self.llm.with_structured_output(EvaluationResult)

    def evaluate(
        self,
        snapshot: RepositorySnapshot,
        analysis: ArchitectureAnalysis,
        roadmap: ModernizationRoadmap,
        initiative: ModernizationInitiative,
        batch: TicketBatch,
        completed_ids: set[str] | None = None,
    ) -> EvaluationResult:
        """Evaluate ticket quality and combine validation results."""
        if batch.initiative_id != initiative.id:
            raise ValueError("Ticket batch does not match the selected initiative.")

        deterministic_result = self.validator.validate(
            snapshot,
            batch,
        )

        system_prompt = load_prompt("evaluation")
        repository_context = build_context_json(snapshot)

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=(
                    "Evaluate the quality of the generated ticket batch.\n\n"
                    f"<repository_context>\n"
                    f"{repository_context}\n"
                    "</repository_context>\n\n"
                    f"<architecture_analysis>\n"
                    f"{analysis.model_dump_json()}\n"
                    "</architecture_analysis>\n\n"
                    f"<modernization_roadmap>\n"
                    f"{roadmap.model_dump_json()}\n"
                    "</modernization_roadmap>\n\n"
                    f"<selected_initiative>\n"
                    f"{initiative.model_dump_json()}\n"
                    "</selected_initiative>\n\n"
                    f"<completed_initiatives>\n"
                    f"{sorted(completed_ids or set())}\n"
                    "</completed_initiatives>\n\n"
                    f"<ticket_batch>\n"
                    f"{batch.model_dump_json()}\n"
                    "</ticket_batch>\n\n"
                    f"<deterministic_validation>\n"
                    f"{deterministic_result.model_dump_json()}\n"
                    "</deterministic_validation>"
                )
            ),
        ]

        semantic_result = self.structured_llm.invoke(messages)

        if not isinstance(semantic_result, EvaluationResult):
            raise TypeError("Expected EvaluationResult from the language model.")

        if semantic_result.initiative_id != initiative.id:
            raise ValueError("Evaluation result does not match the selected initiative.")

        known_ticket_ids = {ticket.id for ticket in batch.tickets}

        for issue in semantic_result.issues:
            if issue.ticket_id is not None and issue.ticket_id not in known_ticket_ids:
                raise ValueError(f"Evaluation references an unknown ticket: {issue.ticket_id}")

        semantic_issues = [
            issue.model_copy(update={"source": "semantic"}) for issue in semantic_result.issues
        ]

        return EvaluationResult(
            initiative_id=initiative.id,
            summary=semantic_result.summary,
            issues=[
                *deterministic_result.issues,
                *semantic_issues,
            ],
            strengths=semantic_result.strengths,
            limitations=list(
                dict.fromkeys(deterministic_result.limitations + semantic_result.limitations)
            ),
        )
