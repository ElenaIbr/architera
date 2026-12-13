"""Deterministic prioritization tests."""

import pytest

from architera.roadmap.prioritizer import InitiativePrioritizer


def test_initial_candidates(roadmap):
    result = InitiativePrioritizer().prioritize(roadmap)
    assert [item.id for item in result] == ["INIT-001", "INIT-007"]


def test_next_after_completion(roadmap):
    result = InitiativePrioritizer().select_next(roadmap, completed_ids={"INIT-001"})
    assert result.id == "INIT-002"


def test_all_completed(roadmap):
    completed = {item.id for phase in roadmap.phases for item in phase.initiatives}
    assert InitiativePrioritizer().select_next(roadmap, completed_ids=completed) is None


def test_priority_then_effort(roadmap):
    candidates = [i for phase in roadmap.phases for i in phase.initiatives]
    completed = {"INIT-001", "INIT-002", "INIT-003"}
    result = InitiativePrioritizer().prioritize(roadmap, completed_ids=completed)
    assert [item.id for item in result] == ["INIT-004", "INIT-005", "INIT-007"]
    assert all(set(item.dependencies) <= completed for item in result)
    assert all(item in candidates for item in result)


@pytest.mark.parametrize(
    ("decisions", "eligible"),
    [
        (["included"], True),
        (["requires_investigation"], True),
        (["not_recommended"], False),
        (["deferred"], False),
        (["deferred", "not_recommended"], False),
        (["deferred", "included"], True),
        (["not_recommended", "requires_investigation"], True),
    ],
)
def test_coverage_policy(roadmap, initiative, decisions, eligible):
    for entry in roadmap.coverage:
        entry.decision = "deferred"
    for entry, decision in zip(roadmap.coverage, decisions, strict=False):
        entry.decision = decision
        entry.initiative_ids = list(set(entry.initiative_ids) | {initiative.id})
    checked = type(roadmap).model_validate(roadmap.model_dump())
    result = InitiativePrioritizer().select_next(checked)
    assert result == (initiative if eligible else None)
