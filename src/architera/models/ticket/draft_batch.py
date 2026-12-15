"""Data models and validation for modernization draft ticket batches."""

from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import BaseModel, Field, model_validator

from architera.models.ticket.draft import DraftTicket


class DraftTicketBatch(BaseModel):
    """Represents draft tickets for a scoped modernization iteration."""

    title: str = Field(
        min_length=1,
        description="Title of the modernization ticket batch.",
    )

    summary: str = Field(
        min_length=1,
        description="Overview of the proposed engineering work.",
    )

    objective: str = Field(
        min_length=1,
        description="Shared modernization objective of the ticket batch.",
    )

    tickets: list[DraftTicket] = Field(
        min_length=1,
        description="Related tickets awaiting codebase investigation.",
    )

    assumptions: list[str] = Field(
        description="Shared assumptions requiring verification.",
    )

    risks: list[str] = Field(
        description="Shared technical and implementation risks.",
    )

    @property
    def initiative_ids(self) -> list[str]:
        """Return all global initiatives represented in the batch."""
        return sorted(
            {initiative_id for ticket in self.tickets for initiative_id in ticket.initiative_ids}
        )

    @property
    def planned_change_ids(self) -> list[str]:
        """Return all scoped changes represented in the batch."""
        return sorted(
            {change_id for ticket in self.tickets for change_id in ticket.planned_change_ids}
        )

    @property
    def ticket_count(self) -> int:
        """Return the number of draft tickets."""
        return len(self.tickets)

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        """Validate ticket identifiers, references and dependencies."""
        ticket_ids = [ticket.id for ticket in self.tickets]

        if any(not ticket_id.strip() for ticket_id in ticket_ids):
            raise ValueError("Draft ticket identifiers must not be blank.")

        if len(ticket_ids) != len(set(ticket_ids)):
            raise ValueError("Duplicate draft ticket identifiers.")

        known_ids = set(ticket_ids)

        for ticket in self.tickets:
            if len(ticket.planned_change_ids) != len(set(ticket.planned_change_ids)):
                raise ValueError(
                    f"Ticket {ticket.id} contains duplicate planned change references."
                )

            if len(ticket.initiative_ids) != len(set(ticket.initiative_ids)):
                raise ValueError(f"Ticket {ticket.id} contains duplicate initiative references.")

            if len(ticket.dependencies) != len(set(ticket.dependencies)):
                raise ValueError(f"Ticket {ticket.id} contains duplicate dependencies.")

            if ticket.id in ticket.dependencies:
                raise ValueError(f"Ticket {ticket.id} depends on itself.")

            unknown_dependencies = set(ticket.dependencies) - known_ids

            if unknown_dependencies:
                raise ValueError(
                    f"Ticket {ticket.id} has unknown dependencies: {sorted(unknown_dependencies)}"
                )

        dependency_graph = {ticket.id: set(ticket.dependencies) for ticket in self.tickets}

        try:
            tuple(TopologicalSorter(dependency_graph).static_order())
        except CycleError as error:
            raise ValueError("Circular draft ticket dependencies detected.") from error

        return self
