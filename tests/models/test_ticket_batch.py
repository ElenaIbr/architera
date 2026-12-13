"""Ticket batch integrity tests."""

import pytest
from pydantic import ValidationError

from architera.models.ticket.batch import TicketBatch


def test_batch_round_trip(batch):
    assert TicketBatch.model_validate_json(batch.model_dump_json()) == batch


@pytest.mark.parametrize(
    "defect",
    ["empty", "duplicate", "wrong_initiative", "unknown_dependency", "self_dependency", "cycle"],
)
def test_invalid_ticket_batch(batch, defect):
    data = batch.model_dump(mode="json")
    first, second = data["tickets"][:2]
    if defect == "empty":
        data["tickets"] = []
    elif defect == "duplicate":
        second["id"] = first["id"]
    elif defect == "wrong_initiative":
        first["initiative_id"] = "OTHER"
    elif defect == "unknown_dependency":
        first["dependencies"] = ["UNKNOWN"]
    elif defect == "self_dependency":
        first["dependencies"] = [first["id"]]
    else:
        first["dependencies"] = [second["id"]]
        second["dependencies"] = [first["id"]]
    with pytest.raises(ValidationError):
        TicketBatch.model_validate(data)
