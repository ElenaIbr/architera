"""Models for refined scoped modernization ticket batches."""

from graphlib import CycleError, TopologicalSorter
from typing import Self

from pydantic import BaseModel, Field, model_validator

from architera.models.ticket.refined import RefinedTicket


class RefinedTicketBatch(BaseModel):
    """A complete collection of refined engineering tickets."""

    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    objective: str = Field(min_length=1)

    tickets: list[RefinedTicket] = Field(min_length=1)

    assumptions: list[str]
    risks: list[str]

    @property
    def ticket_count(self) -> int:
        return len(self.tickets)

    @property
    def ready_count(self) -> int:
        return sum(ticket.is_ready for ticket in self.tickets)

    @property
    def all_ready(self) -> bool:
        return self.ready_count == self.ticket_count

    @property
    def initiative_ids(self) -> list[str]:
        return sorted(
            {initiative_id for ticket in self.tickets for initiative_id in ticket.initiative_ids}
        )

    @property
    def planned_change_ids(self) -> list[str]:
        return sorted(
            {change_id for ticket in self.tickets for change_id in ticket.planned_change_ids}
        )

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        """Validate identifiers and the dependency graph."""
        ids = [ticket.id for ticket in self.tickets]

        if any(not ticket_id.strip() for ticket_id in ids):
            raise ValueError("Refined ticket identifiers must not be blank.")

        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate refined ticket identifiers.")

        known_ids = set(ids)

        for ticket in self.tickets:
            if ticket.id in ticket.dependencies:
                raise ValueError(f"Ticket {ticket.id} depends on itself.")

            unknown_dependencies = set(ticket.dependencies) - known_ids

            if unknown_dependencies:
                raise ValueError(
                    f"Unknown dependencies for {ticket.id}: {sorted(unknown_dependencies)}."
                )

        graph = {ticket.id: set(ticket.dependencies) for ticket in self.tickets}

        try:
            tuple(TopologicalSorter(graph).static_order())
        except CycleError as error:
            raise ValueError("Circular refined ticket dependencies detected.") from error

        return self
