"""AI-powered modernization ticket generation and revision."""

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.context.builder import build_context_json
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.evaluation.result import EvaluationResult
from architera.models.roadmap.initiative import ModernizationInitiative
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.models.ticket.batch import TicketBatch
from architera.prompts.loader import load_prompt


class TicketGenerator:
    """Generate and revise modernization implementation tickets."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
    ) -> None:
        self.llm = llm if llm is not None else create_llm()

        self.structured_llm = self.llm.with_structured_output(TicketBatch)

    def generate(
        self,
        snapshot: RepositorySnapshot,
        analysis: ArchitectureAnalysis,
        roadmap: ModernizationRoadmap,
        initiative: ModernizationInitiative,
        completed_ids: set[str] | None = None,
        previous_batch: TicketBatch | None = None,
        evaluation: EvaluationResult | None = None,
    ) -> TicketBatch:
        """Generate or revise tickets for a modernization initiative."""
        completed = completed_ids or set()

        known_initiatives = {
            item.id: item for phase in roadmap.phases for item in phase.initiatives
        }

        if known_initiatives.get(initiative.id) != initiative:
            raise ValueError(f"Initiative {initiative.id} does not match the roadmap.")

        if initiative.id in completed:
            raise ValueError(f"Initiative {initiative.id} is already completed.")

        missing_dependencies = set(initiative.dependencies) - completed

        if missing_dependencies:
            raise ValueError(
                f"Initiative {initiative.id} has incomplete "
                f"dependencies: {sorted(missing_dependencies)}"
            )

        if (previous_batch is None) != (evaluation is None):
            raise ValueError("Previous ticket batch and evaluation must be provided together.")

        system_prompt = load_prompt("ticket")
        repository_context = build_context_json(snapshot)

        user_content = (
            "Generate implementation tickets for the "
            "selected modernization initiative.\n\n"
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
            f"{sorted(completed)}\n"
            "</completed_initiatives>"
        )

        if previous_batch is not None and evaluation is not None:
            if previous_batch.initiative_id != initiative.id:
                raise ValueError("Previous ticket batch does not match the selected initiative.")

            if evaluation.initiative_id != initiative.id:
                raise ValueError("Evaluation does not match the selected initiative.")

            known_ticket_ids = {ticket.id for ticket in previous_batch.tickets}

            for issue in evaluation.issues:
                if issue.ticket_id is not None and issue.ticket_id not in known_ticket_ids:
                    raise ValueError(f"Evaluation references an unknown ticket: {issue.ticket_id}")

            system_prompt += "\n\n" + load_prompt("revision")

            user_content += (
                "\n\n"
                f"<previous_ticket_batch>\n"
                f"{previous_batch.model_dump_json()}\n"
                "</previous_ticket_batch>\n\n"
                f"<evaluation_feedback>\n"
                f"{evaluation.model_dump_json()}\n"
                "</evaluation_feedback>"
            )

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_content),
        ]

        result = self.structured_llm.invoke(messages)

        if not isinstance(result, TicketBatch):
            raise TypeError("Expected TicketBatch from the language model.")

        if result.initiative_id != initiative.id:
            raise ValueError("Generated ticket batch does not match the selected initiative.")

        return result
