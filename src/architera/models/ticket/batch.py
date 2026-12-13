"""Data models and validation for modernization ticket batches."""

from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import BaseModel, Field, model_validator

from architera.models.ticket.ticket import ModernizationTicket


class TicketBatch(BaseModel):
    """Represents implementation tickets for a modernization initiative."""

    initiative_id: str = Field(description="Identifier of the parent modernization initiative.")

    summary: str = Field(description="Overview of the proposed implementation work.")

    tickets: list[ModernizationTicket] = Field(
        description="Implementation tickets for the initiative.",
        min_length=1,
    )

    assumptions: list[str] = Field(description="Shared assumptions affecting the implementation.")

    risks: list[str] = Field(description="Shared implementation risks.")

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        """Validate ticket ownership, identifiers and dependencies."""
        ticket_ids = [ticket.id for ticket in self.tickets]

        if len(ticket_ids) != len(set(ticket_ids)):
            raise ValueError("Duplicate ticket identifiers.")

        known_ids = set(ticket_ids)

        for ticket in self.tickets:
            if ticket.initiative_id != self.initiative_id:
                raise ValueError(f"Ticket {ticket.id} belongs to a different initiative.")

            unknown_dependencies = set(ticket.dependencies) - known_ids

            if unknown_dependencies:
                raise ValueError(
                    f"Ticket {ticket.id} has unknown dependencies: {sorted(unknown_dependencies)}"
                )

            if ticket.id in ticket.dependencies:
                raise ValueError(f"Ticket {ticket.id} depends on itself.")

        dependency_graph = {ticket.id: set(ticket.dependencies) for ticket in self.tickets}

        try:
            tuple(TopologicalSorter(dependency_graph).static_order())
        except CycleError as error:
            raise ValueError("Circular ticket dependencies detected.") from error

        return self
