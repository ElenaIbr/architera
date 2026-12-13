"""End-to-end report serialization without network calls."""

import json

from architera.export.exporter import ReportExporter


def test_full_export(tmp_path, workflow_state):
    files = ReportExporter().export(workflow_state, tmp_path)
    expected = {
        "snapshot.json",
        "analysis.json",
        "analysis.md",
        "roadmap.json",
        "roadmap.md",
        "tickets.json",
        "tickets.md",
        "evaluation.json",
        "evaluation.md",
        "run.json",
    }
    assert {path.name for path in files} == expected
    assert all(path.is_file() for path in files)
    metadata = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert metadata["status"] == "ready_for_review"
    assert metadata["ticket_count"] == 2
    assert metadata["completed_initiatives"] == []
    assert metadata["evaluation_passed"] is True
    assert set(metadata["exported_files"]) == expected
    assert "14.3%" in (tmp_path / "roadmap.md").read_text(encoding="utf-8")
    data = json.loads((tmp_path / "evaluation.json").read_text(encoding="utf-8"))
    assert data["passed"] is True
    assert data["error_count"] == 0


def test_export_without_tickets(tmp_path, workflow_state):
    for key in ("ticket_batch", "evaluation", "selected_initiative"):
        workflow_state.pop(key)
    workflow_state["status"] = "no_actionable_initiatives"
    files = ReportExporter().export(workflow_state, tmp_path)
    assert len(files) == 6
    assert not (tmp_path / "tickets.md").exists()
    metadata = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert metadata["ticket_count"] == 0
    assert metadata["evaluation_passed"] is None
