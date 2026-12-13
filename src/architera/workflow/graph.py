"""LangGraph orchestration for continuous software modernization."""

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.evaluation.evaluator import TicketEvaluator
from architera.llm.factory import create_llm
from architera.models.snapshot import RepositorySnapshot
from architera.roadmap.generator import RoadmapGenerator
from architera.roadmap.prioritizer import InitiativePrioritizer
from architera.ticket.generator import TicketGenerator
from architera.workflow.nodes import WorkflowNodes
from architera.workflow.routing import (
    route_after_evaluation,
    route_after_selection,
)
from architera.workflow.state import WorkflowState


def build_workflow(
    nodes: WorkflowNodes,
) -> CompiledStateGraph:
    """Build and compile the modernization workflow."""
    builder = StateGraph(WorkflowState)

    builder.add_node("analyze", nodes.analyze)
    builder.add_node("generate_roadmap", nodes.generate_roadmap)
    builder.add_node("select_initiative", nodes.select_initiative)
    builder.add_node("generate_tickets", nodes.generate_tickets)
    builder.add_node("evaluate_tickets", nodes.evaluate_tickets)
    builder.add_node("revise_tickets", nodes.revise_tickets)
    builder.add_node("finalize", nodes.finalize)

    builder.add_edge(START, "analyze")
    builder.add_edge("analyze", "generate_roadmap")
    builder.add_edge("generate_roadmap", "select_initiative")

    builder.add_conditional_edges(
        "select_initiative",
        route_after_selection,
        {
            "generate_tickets": "generate_tickets",
            "finalize": "finalize",
        },
    )

    builder.add_edge(
        "generate_tickets",
        "evaluate_tickets",
    )

    builder.add_conditional_edges(
        "evaluate_tickets",
        route_after_evaluation,
        {
            "revise_tickets": "revise_tickets",
            "finalize": "finalize",
        },
    )

    builder.add_edge(
        "revise_tickets",
        "evaluate_tickets",
    )

    builder.add_edge("finalize", END)

    return builder.compile()


class ModernizationWorkflow:
    """Execute the complete software modernization workflow."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
    ) -> None:
        self.llm = llm if llm is not None else create_llm()

        self.nodes = WorkflowNodes(
            analyzer=ArchitectureAnalyzer(llm=self.llm),
            roadmap_generator=RoadmapGenerator(llm=self.llm),
            prioritizer=InitiativePrioritizer(),
            ticket_generator=TicketGenerator(llm=self.llm),
            evaluator=TicketEvaluator(llm=self.llm),
        )

        self.graph = build_workflow(self.nodes)

    def run(
        self,
        snapshot: RepositorySnapshot,
        completed_ids: set[str] | None = None,
        max_revisions: int = 2,
    ) -> WorkflowState:
        """Execute the workflow and return its final state."""
        if max_revisions < 0:
            raise ValueError("Maximum revisions must be non-negative.")

        initial_state: WorkflowState = {
            "snapshot": snapshot,
            "completed_ids": set(completed_ids or set()),
            "max_revisions": max_revisions,
            "revision_count": 0,
            "status": "running",
        }

        recursion_limit = 10 + 2 * max_revisions

        return self.graph.invoke(
            initial_state,
            config={
                "recursion_limit": recursion_limit,
            },
        )
