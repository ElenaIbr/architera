"""LangGraph orchestration for continuous software modernization."""

from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.evaluation.batch_evaluator import BatchEvaluator
from architera.evaluation.individual import IndividualTicketEvaluator
from architera.investigation.agent import InvestigationAgent
from architera.llm.factory import create_llm
from architera.models.planning.request import ModernizationRequest
from architera.models.snapshot import RepositorySnapshot
from architera.planning.planner import ScopedPlanner
from architera.planning.resolver import ScopeResolver
from architera.roadmap.generator import RoadmapGenerator
from architera.ticket.decomposer import TicketDecomposer
from architera.ticket.refiner import TicketRefiner
from architera.workflow.nodes import (
    ScopedWorkflowNodes,
    StrategicWorkflowNodes,
)
from architera.workflow.progress import progress
from architera.workflow.routing import (
    route_after_batch_evaluation,
    route_after_decomposition,
    route_after_individual_evaluation,
    route_after_plan,
    route_after_revision_scheduling,
    route_after_scope,
    route_after_ticket_selection,
)
from architera.workflow.state import (
    ScopedWorkflowState,
    StrategicWorkflowState,
)


def build_strategic_workflow(
    nodes: StrategicWorkflowNodes,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Build the strategic architecture modernization graph.

    Performs repository-wide architecture analysis followed
    by global modernization roadmap generation.
    """

    builder = StateGraph(StrategicWorkflowState)

    # Register strategic workflow nodes.
    builder.add_node("analyze", progress(nodes.analyze))
    builder.add_node("generate_roadmap", progress(nodes.generate_roadmap))

    # Architecture analysis provides the evidence required
    # for global strategic planning.
    builder.add_edge(START, "analyze")
    builder.add_edge("analyze", "generate_roadmap")
    builder.add_edge("generate_roadmap", END)

    return builder.compile(checkpointer=checkpointer)


def build_scoped_workflow(
    nodes: ScopedWorkflowNodes,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Build the independent scoped agentic modernization graph.

    Resolves the requested scope, generates a focused modernization
    plan, and produces evidence-grounded engineering tickets.

    Does not require repository-wide architecture analysis
    or global modernization roadmap generation.
    """

    builder = StateGraph(ScopedWorkflowState)

    # Scoped modernization planning.
    builder.add_node("resolve_scope", progress(nodes.resolve_scope))
    builder.add_node("generate_plan", progress(nodes.generate_plan))
    builder.add_node("decompose_tickets", progress(nodes.decompose_tickets))

    # Individual ticket processing.
    builder.add_node("select_ticket", progress(nodes.select_ticket))
    builder.add_node("investigate_ticket", progress(nodes.investigate_ticket))
    builder.add_node("refine_ticket", progress(nodes.refine_ticket))
    builder.add_node("evaluate_ticket", progress(nodes.evaluate_ticket))
    builder.add_node("schedule_revision", progress(nodes.schedule_revision))

    # Batch evaluation and workflow finalization.
    builder.add_node("evaluate_batch", progress(nodes.evaluate_batch))
    builder.add_node("finalize", progress(nodes.finalize))

    # Start directly with scope resolution.
    # A strategic modernization workflow is not a prerequisite.
    builder.add_edge(START, "resolve_scope")

    # Continue planning only when scope resolution is successful
    # or sufficiently complete to support further planning.
    builder.add_conditional_edges(
        "resolve_scope",
        route_after_scope,
        {
            "generate_plan": "generate_plan",
            "finalize": "finalize",
        },
    )

    # Continue to ticket decomposition only when the plan
    # contains actionable modernization changes.
    builder.add_conditional_edges(
        "generate_plan",
        route_after_plan,
        {
            "decompose_tickets": "decompose_tickets",
            "finalize": "finalize",
        },
    )

    # Begin ticket processing when valid draft tickets exist
    # and the required source-access authorization is available.
    builder.add_conditional_edges(
        "decompose_tickets",
        route_after_decomposition,
        {
            "select_ticket": "select_ticket",
            "finalize": "finalize",
        },
    )

    # Select the next ticket or determine whether the workflow
    # should continue with investigation, refinement or batch evaluation.
    builder.add_conditional_edges(
        "select_ticket",
        route_after_ticket_selection,
        {
            "investigate_ticket": "investigate_ticket",
            "refine_ticket": "refine_ticket",
            "evaluate_batch": "evaluate_batch",
            "finalize": "finalize",
        },
    )

    # Investigation supplies source evidence for ticket refinement.
    builder.add_edge(
        "investigate_ticket",
        "refine_ticket",
    )

    # Evaluate the refined ticket specification.
    builder.add_edge(
        "refine_ticket",
        "evaluate_ticket",
    )

    # Continue with the next ticket, schedule a targeted correction,
    # or finalize when further processing is not justified.
    builder.add_conditional_edges(
        "evaluate_ticket",
        route_after_individual_evaluation,
        {
            "select_ticket": "select_ticket",
            "schedule_revision": "schedule_revision",
            "finalize": "finalize",
        },
    )

    # Evaluate the consistency and readiness of the assembled batch.
    builder.add_conditional_edges(
        "evaluate_batch",
        route_after_batch_evaluation,
        {
            "schedule_revision": "schedule_revision",
            "finalize": "finalize",
        },
    )

    # Process scheduled revisions within the configured revision budget.
    builder.add_conditional_edges(
        "schedule_revision",
        route_after_revision_scheduling,
        {
            "select_ticket": "select_ticket",
            "finalize": "finalize",
        },
    )

    # Finalize the workflow for human engineering review.
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)


class StrategicModernizationWorkflow:
    """Execute repository-wide strategic modernization."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        *,
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> None:
        # Use the provided LLM or create one from runtime configuration.
        self.llm = llm if llm is not None else create_llm()

        # Initialize only the components required for strategic planning.
        self.nodes = StrategicWorkflowNodes(
            analyzer=ArchitectureAnalyzer(llm=self.llm),
            roadmap_generator=RoadmapGenerator(llm=self.llm),
        )

        self.graph = build_strategic_workflow(
            self.nodes,
            checkpointer,
        )

    def run(
        self,
        snapshot: RepositorySnapshot,
        *,
        allow_structural_summary: bool = False,
        knowledge_context: str | None = None,
        thread_id: str | None = None,
    ) -> StrategicWorkflowState:
        """Analyze architecture and generate a global modernization roadmap."""

        # Initialize the workflow with deterministic repository data
        # and explicit data transmission permissions.
        initial_state: StrategicWorkflowState = {
            "snapshot": snapshot,
            "allow_structural_summary": allow_structural_summary,
        }

        # Associate execution with a persistent checkpoint when requested.
        config = {"configurable": {"thread_id": thread_id}} if thread_id else None

        if knowledge_context is not None:
            initial_state["knowledge_context"] = knowledge_context

        return self.graph.invoke(
            initial_state,
            config=config,
            durability="sync" if thread_id else None,
        )


class ScopedModernizationWorkflow:
    """Execute independent, evidence-grounded scoped modernization.

    Generates engineering tickets for a focused modernization
    objective without requiring a global architecture assessment
    or modernization roadmap.
    """

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        *,
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> None:
        # Use the provided LLM or create one from runtime configuration.
        self.llm = llm if llm is not None else create_llm()

        # Initialize only the components required for scoped
        # planning, investigation, ticket generation and evaluation.
        self.nodes = ScopedWorkflowNodes(
            scope_resolver=ScopeResolver(llm=self.llm),
            planner=ScopedPlanner(llm=self.llm),
            decomposer=TicketDecomposer(llm=self.llm),
            investigator=InvestigationAgent(llm=self.llm),
            refiner=TicketRefiner(llm=self.llm),
            individual_evaluator=IndividualTicketEvaluator(llm=self.llm),
            batch_evaluator=BatchEvaluator(llm=self.llm),
        )

        self.graph = build_scoped_workflow(
            self.nodes,
            checkpointer,
        )

    def run(
        self,
        snapshot: RepositorySnapshot,
        repository_root: Path,
        request: ModernizationRequest | None = None,
        *,
        allow_source_access: bool = False,
        allow_structural_summary: bool = False,
        max_revisions: int = 2,
        knowledge_context: str | None = None,
        thread_id: str | None = None,
    ) -> ScopedWorkflowState:
        """Execute a scoped modernization iteration."""

        if max_revisions < 0:
            raise ValueError("Maximum revisions must be non-negative.")

        # Resolve and validate the repository root before
        # initializing repository investigation state.
        root = repository_root.resolve(strict=True)

        if not root.is_dir():
            raise ValueError("Repository root must be a directory.")

        modernization_request = request if request is not None else ModernizationRequest()

        # Initialize the scoped workflow independently of the
        # strategic workflow and its generated artifacts.
        initial_state: ScopedWorkflowState = {
            "snapshot": snapshot,
            "repository_root": root,
            "request": modernization_request,
            "allow_source_access": allow_source_access,
            "allow_structural_summary": allow_structural_summary,
            "investigations": {},
            "refined_tickets": {},
            "individual_evaluations": {},
            "refined_batch": None,
            "batch_evaluation": None,
            "pending_ticket_ids": [],
            "current_ticket_id": None,
            "revision_feedback": {},
            "revision_actions": {},
            "revision_history": [],
            "max_revisions": max_revisions,
            "revision_count": 0,
            "status": "running",
            "termination_reason": None,
        }

        if knowledge_context is not None:
            initial_state["knowledge_context"] = knowledge_context

        return self.graph.invoke(
            initial_state,
            config=workflow_config(
                modernization_request,
                max_revisions,
                thread_id,
            ),
            durability="sync" if thread_id else None,
        )


def workflow_config(
    request: ModernizationRequest,
    max_revisions: int,
    thread_id: str | None = None,
) -> dict:
    """Build execution configuration for a scoped modernization workflow.

    The recursion limit accounts for initial planning, ticket
    processing, evaluation and budgeted revision cycles.
    """

    config = {"recursion_limit": (20 + 5 * request.max_tickets + 8 * max_revisions)}

    if thread_id:
        config["configurable"] = {
            "thread_id": thread_id,
        }

    return config
