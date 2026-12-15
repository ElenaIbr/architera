"""Tests for modernization draft ticket models."""

import pytest
from pydantic import ValidationError

from architera.models.ticket.draft import DraftTicket
from architera.models.ticket.draft_batch import DraftTicketBatch

PRIMARY_FILE = "feature/patientcases/PatientCasesScreen.kt"
SUPPORTING_FILE = "core/navigation/ChatNavigator.kt"


def make_draft(ticket_id="T01", **overrides):
    data = {
        "id": ticket_id,
        "planned_change_ids": ["CHG-001"],
        "initiative_ids": ["INIT-001"],
        "title": "Modernize Patient Cases presentation",
        "objective": "Improve presentation architecture.",
        "rationale": "Improve separation of concerns.",
        "task_type": "implementation",
        "candidate_components": [PRIMARY_FILE],
        "investigation_questions": [
            "Which component owns presentation state?",
            "Which navigation contracts must be preserved?",
        ],
        "expected_outcome": "Independent presentation state.",
        "constraints": ["Preserve existing behavior."],
        "out_of_scope": ["Authentication"],
        "dependencies": [],
        "priority": "high",
        "estimated_effort": "medium",
        "evidence": ["Architecture assessment finding."],
        "assumptions": [],
        "risks": [],
    }

    data.update(overrides)

    return DraftTicket(**data)


def make_batch(**overrides):
    data = {
        "title": "Patient Cases modernization",
        "summary": "Focused engineering ticket batch.",
        "objective": "Improve architecture and testability.",
        "tickets": [make_draft()],
        "assumptions": [],
        "risks": [],
    }

    data.update(overrides)

    return DraftTicketBatch(**data)


class TestDraftTicket:
    def test_valid_draft(self):
        ticket = make_draft()

        assert ticket.id == "T01"
        assert ticket.task_type == "implementation"
        assert ticket.planned_change_ids == ["CHG-001"]
        assert ticket.initiative_ids == ["INIT-001"]
        assert ticket.investigation_questions

    @pytest.mark.parametrize(
        "task_type",
        ["investigation", "implementation", "testing"],
    )
    def test_supported_task_types(self, task_type):
        ticket = make_draft(task_type=task_type)

        assert ticket.task_type == task_type

    def test_rejects_unknown_task_type(self):
        with pytest.raises(ValidationError):
            make_draft(task_type="unknown")

    @pytest.mark.parametrize(
        "priority",
        ["critical", "high", "medium", "low"],
    )
    def test_supported_priorities(self, priority):
        assert make_draft(priority=priority).priority == priority

    def test_rejects_unknown_priority(self):
        with pytest.raises(ValidationError):
            make_draft(priority="urgent")

    @pytest.mark.parametrize(
        "effort",
        ["small", "medium", "large"],
    )
    def test_supported_effort_values(self, effort):
        assert make_draft(estimated_effort=effort).estimated_effort == effort

    def test_rejects_unknown_effort(self):
        with pytest.raises(ValidationError):
            make_draft(estimated_effort="huge")

    @pytest.mark.parametrize(
        "field",
        [
            "planned_change_ids",
            "candidate_components",
            "investigation_questions",
            "evidence",
        ],
    )
    def test_requires_non_empty_collections(self, field):
        with pytest.raises(ValidationError):
            make_draft(**{field: []})

    @pytest.mark.parametrize(
        "field",
        [
            "title",
            "objective",
            "rationale",
            "expected_outcome",
        ],
    )
    def test_rejects_empty_required_text(self, field):
        with pytest.raises(ValidationError):
            make_draft(**{field: ""})

    def test_rejects_empty_identifier(self):
        with pytest.raises(ValidationError):
            make_draft(ticket_id="")

    def test_supports_multiple_planned_changes(self):
        ticket = make_draft(
            planned_change_ids=["CHG-001", "CHG-002"],
        )

        assert len(ticket.planned_change_ids) == 2

    def test_supports_multiple_initiatives(self):
        ticket = make_draft(
            initiative_ids=["INIT-001", "INIT-002"],
        )

        assert len(ticket.initiative_ids) == 2

    def test_serialization_round_trip(self):
        ticket = make_draft()

        restored = DraftTicket.model_validate_json(ticket.model_dump_json())

        assert restored == ticket


class TestDraftTicketBatch:
    def test_valid_batch(self):
        batch = make_batch()

        assert batch.ticket_count == 1
        assert batch.initiative_ids == ["INIT-001"]
        assert batch.planned_change_ids == ["CHG-001"]

    def test_rejects_empty_batch(self):
        with pytest.raises(ValidationError):
            make_batch(tickets=[])

    def test_aggregates_initiative_ids(self):
        batch = make_batch(
            tickets=[
                make_draft(
                    "T01",
                    initiative_ids=["INIT-002", "INIT-001"],
                ),
                make_draft(
                    "T02",
                    initiative_ids=["INIT-002", "INIT-003"],
                ),
            ]
        )

        assert batch.initiative_ids == [
            "INIT-001",
            "INIT-002",
            "INIT-003",
        ]

    def test_aggregates_planned_change_ids(self):
        batch = make_batch(
            tickets=[
                make_draft(
                    "T01",
                    planned_change_ids=["CHG-002", "CHG-001"],
                ),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002", "CHG-003"],
                ),
            ]
        )

        assert batch.planned_change_ids == [
            "CHG-001",
            "CHG-002",
            "CHG-003",
        ]

    def test_counts_tickets(self):
        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02"),
                make_draft("T03"),
            ]
        )

        assert batch.ticket_count == 3

    def test_rejects_blank_ticket_identifier(self):
        with pytest.raises(
            ValidationError,
            match="identifiers must not be blank",
        ):
            make_batch(tickets=[make_draft("   ")])

    def test_rejects_duplicate_ticket_identifiers(self):
        with pytest.raises(
            ValidationError,
            match="Duplicate draft ticket identifiers",
        ):
            make_batch(
                tickets=[
                    make_draft("T01"),
                    make_draft("T01"),
                ]
            )

    def test_rejects_duplicate_change_references(self):
        with pytest.raises(
            ValidationError,
            match="duplicate planned change references",
        ):
            make_batch(
                tickets=[
                    make_draft(
                        planned_change_ids=["CHG-001", "CHG-001"],
                    )
                ]
            )

    def test_rejects_duplicate_initiative_references(self):
        with pytest.raises(
            ValidationError,
            match="duplicate initiative references",
        ):
            make_batch(
                tickets=[
                    make_draft(
                        initiative_ids=["INIT-001", "INIT-001"],
                    )
                ]
            )

    def test_rejects_duplicate_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="duplicate dependencies",
        ):
            make_batch(
                tickets=[
                    make_draft("T01"),
                    make_draft(
                        "T02",
                        dependencies=["T01", "T01"],
                    ),
                ]
            )

    def test_rejects_unknown_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="unknown dependencies",
        ):
            make_batch(
                tickets=[
                    make_draft(
                        "T01",
                        dependencies=["T99"],
                    )
                ]
            )

    def test_rejects_self_dependency(self):
        with pytest.raises(
            ValidationError,
            match="depends on itself",
        ):
            make_batch(
                tickets=[
                    make_draft(
                        "T01",
                        dependencies=["T01"],
                    )
                ]
            )

    def test_accepts_dependency_chain(self):
        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02", dependencies=["T01"]),
                make_draft("T03", dependencies=["T02"]),
            ]
        )

        assert batch.ticket_count == 3

    def test_accepts_parallel_dependencies(self):
        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02", dependencies=["T01"]),
                make_draft("T03", dependencies=["T01"]),
                make_draft(
                    "T04",
                    dependencies=["T02", "T03"],
                ),
            ]
        )

        assert batch.ticket_count == 4

    def test_rejects_circular_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="Circular draft ticket dependencies",
        ):
            make_batch(
                tickets=[
                    make_draft("T01", dependencies=["T02"]),
                    make_draft("T02", dependencies=["T01"]),
                ]
            )

    def test_rejects_indirect_circular_dependencies(self):
        with pytest.raises(
            ValidationError,
            match="Circular draft ticket dependencies",
        ):
            make_batch(
                tickets=[
                    make_draft("T01", dependencies=["T03"]),
                    make_draft("T02", dependencies=["T01"]),
                    make_draft("T03", dependencies=["T02"]),
                ]
            )

    def test_serialization_round_trip(self):
        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    dependencies=["T01"],
                    initiative_ids=["INIT-002"],
                ),
            ]
        )

        restored = DraftTicketBatch.model_validate_json(batch.model_dump_json())

        assert restored == batch

    def test_computed_properties_are_not_serialized(self):
        data = make_batch().model_dump()

        assert "ticket_count" not in data
        assert "initiative_ids" not in data
        assert "planned_change_ids" not in data


def test_scope_without_global_link():
    assert make_draft(initiative_ids=[]).initiative_ids == []
