"""AI-powered repository architecture analysis."""

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from architera.context.builder import build_context_json
from architera.llm.factory import create_llm
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.snapshot import RepositorySnapshot
from architera.prompts.loader import load_prompt


class ArchitectureAnalyzer:
    """Analyze repository architecture using a configurable language model."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
    ) -> None:
        """Initialize the analyzer with an optional language model."""
        self.llm = llm if llm is not None else create_llm()

        self.structured_llm = self.llm.with_structured_output(ArchitectureAnalysis)

    def analyze(
        self,
        snapshot: RepositorySnapshot,
    ) -> ArchitectureAnalysis:
        """Generate an evidence-based architecture analysis."""
        system_prompt = load_prompt("architecture")
        repository_context = build_context_json(snapshot)

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=(
                    "Analyze the following repository snapshot.\n\n"
                    f"<repository_context>\n"
                    f"{repository_context}\n"
                    "</repository_context>"
                )
            ),
        ]

        result = self.structured_llm.invoke(messages)

        if not isinstance(result, ArchitectureAnalysis):
            raise TypeError("Expected ArchitectureAnalysis from the language model.")

        return result
