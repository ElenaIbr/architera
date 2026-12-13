"""Markdown report generation tests."""

from architera.export.markdown_exporter import MarkdownExporter


def test_roadmap_with_ticket_status(tmp_path, roadmap, batch, evaluation):
    path = MarkdownExporter().export_roadmap(roadmap, tmp_path / "roadmap.md", batch, evaluation)
    content = path.read_text(encoding="utf-8")
    assert "## Ticket Generation Progress" in content
    assert "1/7" in content
    assert "14.3%" in content
    assert "Not generated" in content
    assert "[tickets.md](tickets.md)" in content
    assert all(ticket.id in content for ticket in batch.tickets)


def test_roadmap_without_batch(tmp_path, roadmap):
    path = MarkdownExporter().export_roadmap(roadmap, tmp_path / "roadmap.md")
    content = path.read_text(encoding="utf-8")
    assert "0/7" in content
    assert "[tickets.md](tickets.md)" not in content


def test_analysis(tmp_path, analysis):
    path = MarkdownExporter().export_analysis(analysis, tmp_path / "analysis.md")
    content = path.read_text(encoding="utf-8")
    assert "Total assessed areas: 20" in content
    assert all(area.id in content for area in analysis.area_assessments)


def test_evaluation(tmp_path, evaluation):
    path = MarkdownExporter().export_evaluation(evaluation, tmp_path / "evaluation.md")
    assert "PASSED" in path.read_text(encoding="utf-8")
    assert "does not replace human approval" in path.read_text(encoding="utf-8")
