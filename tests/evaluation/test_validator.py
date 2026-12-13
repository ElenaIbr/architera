"""Tests for deterministic ticket validation."""

import pytest

from architera.evaluation.validator import DeterministicValidator


def test_valid_batch(snapshot, batch):
    result = DeterministicValidator().validate(snapshot, batch)

    assert result.passed
    assert result.error_count == 0
    assert result.issues == []


def test_nonexistent_file(snapshot, batch):
    batch.tickets[0].affected_files = ["missing/nonexistent.kt"]

    result = DeterministicValidator().validate(snapshot, batch)

    assert not result.passed

    assert any(issue.category == "invalid_file_reference" for issue in result.issues)


@pytest.mark.parametrize(
    "field",
    [
        "scope",
        "implementation_steps",
        "deliverables",
        "acceptance_criteria",
        "testing_requirements",
        "evidence",
    ],
)
def test_missing_required_content(snapshot, batch, field):
    setattr(batch.tickets[0], field, [])

    result = DeterministicValidator().validate(snapshot, batch)

    assert not result.passed

    assert any(issue.category == "missing_required_content" for issue in result.issues)
