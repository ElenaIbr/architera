"""Tests for deterministic ticket decomposition validation."""

import pytest

from architera.models.planning.request import ModernizationRequest
from architera.ticket.decomposition_validator import DecompositionValidator
from test_draft_ticket_models import (
    PRIMARY_FILE,
    SUPPORTING_FILE,
    make_batch,
    make_draft,
)
from test_plan_validator import (
    make_change,
    make_coverage,
    make_plan,
    make_roadmap,
    make_scope,
)


class TestDecompositionValidator:
    @pytest.fixture
    def validator(self):
        return DecompositionValidator()

    @pytest.fixture
    def request_model(self):
        return ModernizationRequest(
            focus="Patient Cases",
            max_tickets=5,
        )

    @pytest.fixture
    def scope(self):
        return make_scope()

    @pytest.fixture
    def roadmap(self):
        return make_roadmap()

    @pytest.fixture
    def plan(self):
        return make_plan()

    def test_independent_work_preserves_technical_constraints(self, validator, scope):
        plan = make_plan(
            changes=[
                make_change(initiative_ids=[]),
                make_change("CHG-002", initiative_ids=[], dependencies=["CHG-001"]),
            ]
        )
        batch = make_batch(
            tickets=[
                make_draft("T01", initiative_ids=[]),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                    initiative_ids=[],
                    candidate_components=["Other.kt"],
                    evidence=[" "],
                ),
            ]
        )
        errors = validator.validate(
            request=ModernizationRequest(max_tickets=1), scope=scope, plan=plan, batch=batch
        )
        for message in (
            "exceeding the ticket budget",
            "outside the permitted scope",
            "does not depend on all tickets",
            "no meaningful supporting evidence",
        ):
            assert any(message in error for error in errors)

    def test_accepts_valid_batch(self, validator, request_model, scope, roadmap, plan):
        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=make_batch(), roadmap=roadmap
            )
            == []
        )

    def test_rejects_exceeded_ticket_budget(self, validator, scope, roadmap, plan):
        request_model = ModernizationRequest(max_tickets=1)

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02"),
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("exceeding the ticket budget" in error for error in errors)

    def test_accepts_batch_at_ticket_budget(self, validator, scope, roadmap, plan):
        request_model = ModernizationRequest(max_tickets=2)

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02"),
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_rejects_missing_planned_changes(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change("CHG-002"),
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=make_batch(), roadmap=roadmap
        )

        assert any(
            "does not cover planned changes" in error and "CHG-002" in error for error in errors
        )

    def test_rejects_unknown_planned_changes(self, validator, request_model, scope, roadmap, plan):
        batch = make_batch(tickets=[make_draft(planned_change_ids=["CHG-999"])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("unknown planned changes" in error for error in errors)

    def test_accepts_multiple_tickets_for_one_change(
        self, validator, request_model, scope, roadmap, plan
    ):
        batch = make_batch(
            tickets=[
                make_draft("T01", task_type="testing"),
                make_draft(
                    "T02",
                    dependencies=["T01"],
                ),
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_accepts_multiple_changes_in_one_ticket(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft(
                    planned_change_ids=["CHG-001", "CHG-002"],
                    initiative_ids=["INIT-001", "INIT-002"],
                )
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_rejects_missing_initiative_references(self, validator, request_model, scope, roadmap):
        plan = make_plan(changes=[make_change(initiative_ids=["INIT-001", "INIT-002"])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=make_batch(), roadmap=roadmap
        )

        assert any(
            "missing required initiative references" in error and "INIT-002" in error
            for error in errors
        )

    def test_rejects_unrelated_initiatives(self, validator, request_model, scope, roadmap, plan):
        batch = make_batch(tickets=[make_draft(initiative_ids=["INIT-001", "INIT-999"])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("references unrelated initiatives" in error for error in errors)

    def test_rejects_incorrect_initiative_union(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    initiative_ids=["INIT-002"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft(
                    planned_change_ids=["CHG-001", "CHG-002"],
                    initiative_ids=["INIT-001", "INIT-003"],
                )
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("missing required initiative references" in error for error in errors)

        assert any("references unrelated initiatives" in error for error in errors)

    def test_rejects_out_of_scope_components(self, validator, request_model, scope, roadmap, plan):
        batch = make_batch(
            tickets=[make_draft(candidate_components=["feature/auth/LoginScreen.kt"])]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("outside the permitted scope" in error for error in errors)

    def test_read_only_candidate_with_no_global_initiative(self, validator, roadmap):
        request = ModernizationRequest(allow_supporting_changes=False)
        path = "shared/Contract.kt"
        scope = make_scope(supporting_scope=[], investigation_files=[path])
        plan = make_plan(changes=[make_change(initiative_ids=[])])
        batch = make_batch(
            tickets=[
                make_draft(
                    initiative_ids=[],
                    candidate_components=[*plan.changes[0].target_components, path],
                    investigation_questions=[
                        "Where is the contract constructed?",
                        "Which compatibility requirements need external verification?",
                    ],
                )
            ]
        )
        assert (
            validator.validate(
                request=request, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_accepts_supporting_components(self, validator, request_model, scope, roadmap, plan):
        batch = make_batch(
            tickets=[
                make_draft(
                    candidate_components=[
                        PRIMARY_FILE,
                        SUPPORTING_FILE,
                    ]
                )
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_rejects_disallowed_supporting_components(self, validator, scope, roadmap, plan):
        request_model = ModernizationRequest(allow_supporting_changes=False)

        batch = make_batch(tickets=[make_draft(candidate_components=[SUPPORTING_FILE])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("outside the permitted scope" in error for error in errors)

    def test_rejects_duplicate_candidate_components(
        self, validator, request_model, scope, roadmap, plan
    ):
        batch = make_batch(tickets=[make_draft(candidate_components=[PRIMARY_FILE, PRIMARY_FILE])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("duplicate candidate components" in error for error in errors)

    @pytest.mark.parametrize(
        "path",
        [
            "../credentials.json",
            "/etc/passwd",
            "unknown/File.kt",
        ],
    )
    def test_rejects_unapproved_candidate_paths(
        self, validator, request_model, scope, roadmap, plan, path
    ):
        batch = make_batch(tickets=[make_draft(candidate_components=[path])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("outside the permitted scope" in error for error in errors)

    @pytest.mark.parametrize(
        "task_type",
        ["implementation", "testing"],
    )
    def test_advisory_investigation_allows_scoped_tasks(
        self, validator, request_model, scope, plan, task_type
    ):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(
                    ["INIT-001"],
                    decision="requires_investigation",
                )
            ]
        )

        batch = make_batch(tickets=[make_draft(task_type=task_type)])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert errors == []

    def test_accepts_investigation_task_for_uncertain_initiative(
        self, validator, request_model, scope, plan
    ):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(
                    ["INIT-001"],
                    decision="requires_investigation",
                )
            ]
        )

        batch = make_batch(tickets=[make_draft(task_type="investigation")])

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_accepts_implementation_for_mixed_coverage(self, validator, request_model, scope, plan):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(
                    ["INIT-001"],
                    decision="included",
                ),
                make_coverage(
                    ["INIT-001"],
                    decision="requires_investigation",
                ),
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=make_batch(), roadmap=roadmap
            )
            == []
        )

    def test_scoped_work_can_include_uncertain_initiative(self, validator, request_model, scope):
        roadmap = make_roadmap(
            coverage=[
                make_coverage(["INIT-001"]),
                make_coverage(
                    ["INIT-002"],
                    decision="requires_investigation",
                ),
            ]
        )

        plan = make_plan(changes=[make_change(initiative_ids=["INIT-001", "INIT-002"])])

        batch = make_batch(
            tickets=[
                make_draft(
                    initiative_ids=["INIT-001", "INIT-002"],
                    task_type="implementation",
                )
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert errors == []

    def test_rejects_missing_ticket_dependency(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                ),
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("does not depend on all tickets" in error and "T01" in error for error in errors)

    def test_accepts_required_ticket_dependency(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                    dependencies=["T01"],
                ),
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_requires_all_prerequisite_tickets(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02"),
                make_draft(
                    "T03",
                    planned_change_ids=["CHG-002"],
                    dependencies=["T01"],
                ),
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("does not depend on all tickets" in error and "T02" in error for error in errors)

    def test_accepts_all_prerequisite_tickets(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft("T02"),
                make_draft(
                    "T03",
                    planned_change_ids=["CHG-002"],
                    dependencies=["T01", "T02"],
                ),
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_accepts_transitive_ticket_dependencies(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
                make_change(
                    "CHG-003",
                    dependencies=["CHG-001", "CHG-002"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft("T01"),
                make_draft(
                    "T02",
                    planned_change_ids=["CHG-002"],
                    dependencies=["T01"],
                ),
                make_draft(
                    "T03",
                    planned_change_ids=["CHG-003"],
                    dependencies=["T02"],
                ),
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    def test_accepts_combined_prerequisite_changes(self, validator, request_model, scope, roadmap):
        plan = make_plan(
            changes=[
                make_change("CHG-001"),
                make_change(
                    "CHG-002",
                    dependencies=["CHG-001"],
                ),
            ]
        )

        batch = make_batch(
            tickets=[
                make_draft(
                    planned_change_ids=["CHG-001", "CHG-002"],
                    constraints=["Complete CHG-001 before CHG-002."],
                )
            ]
        )

        assert (
            validator.validate(
                request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
            )
            == []
        )

    @pytest.mark.parametrize(
        "field",
        ["title", "summary", "objective"],
    )
    def test_rejects_blank_batch_fields(
        self, validator, request_model, scope, roadmap, plan, field
    ):
        batch = make_batch(**{field: "   "})

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any(f"empty {field}" in error for error in errors)

    @pytest.mark.parametrize(
        "field",
        ["title", "objective", "rationale", "expected_outcome"],
    )
    def test_rejects_blank_ticket_fields(
        self, validator, request_model, scope, roadmap, plan, field
    ):
        batch = make_batch(tickets=[make_draft(**{field: "   "})])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any(f"empty {field}" in error for error in errors)

    def test_rejects_missing_meaningful_questions(
        self, validator, request_model, scope, roadmap, plan
    ):
        batch = make_batch(tickets=[make_draft(investigation_questions=["", "   "])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("no meaningful investigation questions" in error for error in errors)

    def test_rejects_blank_investigation_question(
        self, validator, request_model, scope, roadmap, plan
    ):
        batch = make_batch(
            tickets=[
                make_draft(
                    investigation_questions=[
                        "Which component owns presentation state?",
                        " ",
                    ]
                )
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("blank investigation questions" in error for error in errors)

    def test_rejects_duplicate_investigation_questions(
        self, validator, request_model, scope, roadmap, plan
    ):
        batch = make_batch(
            tickets=[
                make_draft(
                    investigation_questions=[
                        "Which component owns state?",
                        "  WHICH COMPONENT OWNS STATE?  ",
                    ]
                )
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("duplicate investigation questions" in error for error in errors)

    def test_rejects_blank_evidence(self, validator, request_model, scope, roadmap, plan):
        batch = make_batch(tickets=[make_draft(evidence=["", " "])])

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        assert any("no meaningful supporting evidence" in error for error in errors)

    def test_collects_multiple_validation_errors(
        self, validator, request_model, scope, roadmap, plan
    ):
        batch = make_batch(
            tickets=[
                make_draft(
                    planned_change_ids=["CHG-999"],
                    candidate_components=["Unknown.kt"],
                    investigation_questions=[" "],
                    evidence=[" "],
                )
            ]
        )

        errors = validator.validate(
            request=request_model, scope=scope, plan=plan, batch=batch, roadmap=roadmap
        )

        expected_errors = [
            "does not cover planned changes",
            "unknown planned changes",
            "outside the permitted scope",
            "no meaningful investigation questions",
            "no meaningful supporting evidence",
        ]

        for expected_error in expected_errors:
            assert any(expected_error in error for error in errors)


@pytest.mark.parametrize(
    "question",
    [
        "What are the breaking changes between Gradle 6.7.1 and the target version?",
        "Which version should we choose?",
        "What does the official documentation require?",
    ],
)
def test_external_questions_need_reformulation(question):
    batch = make_batch(tickets=[make_draft(investigation_questions=[question])])
    errors = DecompositionValidator().validate(
        request=ModernizationRequest(),
        scope=make_scope(),
        plan=make_plan(),
        batch=batch,
        roadmap=make_roadmap(),
    )
    assert any("repository-answerable" in error for error in errors)
