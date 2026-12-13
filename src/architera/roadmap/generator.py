"""AI-powered software modernization roadmap generation."""

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.context.builder import build_context_json
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.models.snapshot import RepositorySnapshot
from architera.prompts.loader import load_prompt


class RoadmapGenerator:
    """Generate an evidence-based software modernization roadmap."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
    ) -> None:
        """Initialize the generator with an optional language model."""
        self.llm = llm if llm is not None else create_llm()

        self.structured_llm = self.llm.with_structured_output(ModernizationRoadmap)

    def generate(
        self,
        snapshot: RepositorySnapshot,
        analysis: ArchitectureAnalysis,
    ) -> ModernizationRoadmap:
        """Generate a modernization roadmap from repository analysis."""
        system_prompt = load_prompt("roadmap")
        repository_context = build_context_json(snapshot)
        analysis_context = analysis.model_dump_json()

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=(
                    "Generate a modernization roadmap using the "
                    "repository context and architecture analysis.\n\n"
                    f"<repository_context>\n"
                    f"{repository_context}\n"
                    "</repository_context>\n\n"
                    f"<architecture_analysis>\n"
                    f"{analysis_context}\n"
                    "</architecture_analysis>"
                )
            ),
        ]

        result = self.structured_llm.invoke(messages)

        if not isinstance(result, ModernizationRoadmap):
            raise TypeError("Expected ModernizationRoadmap from the language model.")

        return result
