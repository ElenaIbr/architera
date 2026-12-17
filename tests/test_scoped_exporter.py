"""Tests for scoped modernization report export."""

import json

import pytest

from architera.export.scoped_exporter import ScopedReportExporter
from architera.models.snapshot import RepositorySnapshot
from test_scoped_evaluation import (
    make_evaluation,
    make_issue,
    make_refined,
)
from test_scoped_workflow_nodes import (
    make_batch_evaluation,
)
from test_scoped_workflow_nodes import state as state
from test_ticket_refiner import make_investigation


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def export_state(state):
    result = dict(state)

    result["snapshot"] = RepositorySnapshot(
        repository_name="test-repository",
        scanned_at="2026-01-01T00:00:00Z",
        git=None,
        files=[],
        languages=[],
        technologies=[],
        android=None,
        warnings=[],
    )

    return result


class TestScopedReportExporter:
    def test_exports_available_artifacts(self, export_state, tmp_path):
        destination = tmp_path / "reports"

        paths = ScopedReportExporter().export(
            export_state,
            destination,
        )

        names = {path.name for path in paths}

        assert names == {
            "snapshot.json",
            "scope.json",
            "scope.md",
            "plan.json",
            "plan.md",
            "draft_tickets.json",
            "draft_tickets.md",
            "run.json",
        }

        assert all(path.is_file() for path in paths)

    def test_includes_optional_strategic_reports(self, export_state, tmp_path, analysis, roadmap):
        export_state.update(analysis=analysis, roadmap=roadmap)
        paths = ScopedReportExporter().export(export_state, tmp_path)
        assert {"analysis.json", "analysis.md", "roadmap.json", "roadmap.md"} <= {
            path.name for path in paths
        }
        metadata = read_json(tmp_path / "run.json")
        assert metadata["workflow"] == "scoped"
        assert metadata["human_approval_required"] is True

    def test_exports_refined_tickets(self, export_state, tmp_path):
        export_state["refined_tickets"] = {"T01": make_refined()}

        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        data = read_json(tmp_path / "tickets.json")

        assert data["ticket_count"] == 1
        assert data["ready_for_review"] is False
        assert data["human_approval_required"] is True

    def test_excludes_raw_evidence(self, export_state, tmp_path):
        investigation = make_investigation()

        export_state["investigations"] = {"T01": investigation}

        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        data = read_json(tmp_path / "investigations.json")

        evidence = data["investigations"][0]["evidence"]

        assert evidence

        for item in evidence:
            assert "content" not in item
            assert "path" in item
            assert "start_line" in item
            assert "end_line" in item

        assert data["raw_evidence_content_included"] is False

        # Export must not mutate the investigation.
        assert investigation.evidence[0].content

    def test_exports_individual_evaluation(self, export_state, tmp_path):
        export_state["individual_evaluations"] = {"T01": make_evaluation()}

        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        data = read_json(tmp_path / "evaluation.json")

        assert data["batch_evaluation"] is None
        assert data["passed"] is None

        assert data["individual_evaluations"][0]["passed"] is True

    def test_exports_batch_evaluation(self, export_state, tmp_path):
        export_state["individual_evaluations"] = {"T01": make_evaluation()}

        export_state["batch_evaluation"] = make_batch_evaluation()

        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        data = read_json(tmp_path / "evaluation.json")

        assert data["passed"] is True
        assert data["batch_evaluation"]["passed"] is True
        assert data["batch_evaluation"]["error_count"] == 0

    def test_exports_pending_revision_feedback(self, export_state, tmp_path):
        issue = make_issue()

        export_state["individual_evaluations"] = {"T01": make_evaluation(issues=[issue])}

        export_state["revision_actions"] = {"T01": "reinvestigate"}

        export_state["revision_feedback"] = {"T01": [issue]}

        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        data = read_json(tmp_path / "evaluation.json")

        assert data["pending_revision_actions"] == {"T01": "reinvestigate"}

        assert data["pending_revision_feedback"]["T01"][0]["description"] == issue.description

    def test_preserves_terminal_status(self, export_state, tmp_path):
        export_state["status"] = "source_access_required"

        export_state["allow_source_access"] = False
        export_state["allow_structural_summary"] = True

        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        metadata = read_json(tmp_path / "run.json")

        assert metadata["status"] == "source_access_required"

        assert metadata["source_access_enabled"] is False
        assert metadata["structural_summary_enabled"] is True
        assert metadata["evaluation_passed"] is None

    def test_metadata_excludes_repository_root(self, export_state, tmp_path):
        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        metadata = read_json(tmp_path / "run.json")

        assert "repository_root" not in metadata
        assert metadata["report_schema_version"] == "2.0"
        assert metadata["workflow"] == "scoped"

    def test_metadata_lists_all_exported_files(self, export_state, tmp_path):
        exported = ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        metadata = read_json(tmp_path / "run.json")

        assert set(metadata["exported_files"]) == {path.name for path in exported}

    def test_exports_readable_markdown(self, export_state, tmp_path):
        ScopedReportExporter().export(
            export_state,
            tmp_path,
        )

        markdown = (tmp_path / "scope.md").read_text(encoding="utf-8")

        assert "# Resolved Modernization Scope" in markdown
        assert "## Primary scope" in markdown
        assert "## Constraints" in markdown


def test_revision_history_exports(export_state, tmp_path):
    history = [
        {
            "ticket_id": "T01",
            "revision_number": 1,
            "triggered_by": "individual",
            "batch_passed": None,
            "action": "revise_ticket",
            "reason": "semantic testability",
            "previous_evaluation_passed": False,
            "evaluation_passed": True,
            "new_evidence": None,
        }
    ]
    export_state.update(
        revision_count=1,
        revision_history=history,
        individual_evaluations={"T01": make_evaluation()},
    )
    ScopedReportExporter().export(export_state, tmp_path)
    for name in ("evaluation.json", "run.json"):
        assert read_json(tmp_path / name)["revision_history"] == history
    assert "Revision history" in (tmp_path / "evaluation.md").read_text()
