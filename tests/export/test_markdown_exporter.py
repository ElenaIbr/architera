"""Markdown report generation tests."""

from architera.export.markdown_exporter import MarkdownExporter


def test_analysis(tmp_path, analysis):
    path = MarkdownExporter().export_analysis(analysis, tmp_path / "analysis.md")
    content = path.read_text(encoding="utf-8")
    assert "Total assessed areas: 20" in content
    assert all(area.id in content for area in analysis.area_assessments)
