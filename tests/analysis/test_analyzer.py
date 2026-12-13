"""Architecture analysis with a mocked language model."""

import pytest
from langchain_core.exceptions import OutputParserException

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.analysis.catalog import load_architecture_catalog
from architera.models.analysis.architecture import ArchitectureAnalysis


def test_complete_analysis(snapshot, analysis, llm, structured_llm):
    structured_llm.invoke.return_value = analysis
    result = ArchitectureAnalyzer(llm=llm).analyze(snapshot)
    assert result == analysis
    llm.with_structured_output.assert_called_once_with(ArchitectureAnalysis)
    structured_llm.invoke.assert_called_once()
    assert load_architecture_catalog().required_area_ids <= {a.id for a in result.area_assessments}


def test_correct_missing_area(snapshot, analysis, llm, structured_llm):
    incomplete = analysis.model_copy(update={"area_assessments": analysis.area_assessments[:-1]})
    structured_llm.invoke.side_effect = [incomplete, analysis]
    assert ArchitectureAnalyzer(llm=llm).analyze(snapshot) == analysis
    assert structured_llm.invoke.call_count == 2
    messages = structured_llm.invoke.call_args.args[0]
    assert "validation_feedback" in messages[-1].content
    assert analysis.area_assessments[-1].id in messages[-1].content


def test_correction_limit(snapshot, analysis, llm, structured_llm):
    structured_llm.invoke.return_value = analysis.model_copy(update={"area_assessments": []})
    with pytest.raises(ValueError, match="coverage"):
        ArchitectureAnalyzer(llm=llm, max_corrections=1).analyze(snapshot)
    assert structured_llm.invoke.call_count == 2


def test_duplicate_area(snapshot, analysis, llm, structured_llm):
    structured_llm.invoke.return_value = analysis.model_copy(
        update={"area_assessments": [*analysis.area_assessments, analysis.area_assessments[0]]}
    )
    with pytest.raises(ValueError, match="unique"):
        ArchitectureAnalyzer(llm=llm, max_corrections=0).analyze(snapshot)


def test_wrong_area_name(snapshot, analysis, llm, structured_llm):
    areas = list(analysis.area_assessments)
    areas[0] = areas[0].model_copy(update={"name": "Incorrect name"})
    structured_llm.invoke.return_value = analysis.model_copy(update={"area_assessments": areas})
    with pytest.raises(ValueError, match="catalog name"):
        ArchitectureAnalyzer(llm=llm, max_corrections=0).analyze(snapshot)


def test_invalid_result(snapshot, llm, structured_llm):
    structured_llm.invoke.return_value = {}
    with pytest.raises(TypeError):
        ArchitectureAnalyzer(llm=llm).analyze(snapshot)


def test_negative_correction_limit(llm):
    with pytest.raises(ValueError):
        ArchitectureAnalyzer(llm=llm, max_corrections=-1)


def test_parser_failure_recovered(snapshot, analysis, llm, structured_llm):
    structured_llm.invoke.side_effect = [OutputParserException("malformed"), analysis]
    assert ArchitectureAnalyzer(llm=llm).analyze(snapshot) == analysis
    assert "validation_feedback" in structured_llm.invoke.call_args.args[0][-1].content


def test_parser_and_coverage_share_limit(snapshot, analysis, llm, structured_llm):
    incomplete = analysis.model_copy(update={"area_assessments": []})
    structured_llm.invoke.side_effect = [incomplete, OutputParserException("bad output"), analysis]
    with pytest.raises(OutputParserException):
        ArchitectureAnalyzer(llm=llm, max_corrections=1).analyze(snapshot)
    assert structured_llm.invoke.call_count == 2


@pytest.mark.parametrize("failure", [ValueError(), PermissionError(), TimeoutError()])
def test_unrelated_failures_are_not_retried(snapshot, llm, structured_llm, failure):
    structured_llm.invoke.side_effect = failure
    with pytest.raises(type(failure)):
        ArchitectureAnalyzer(llm=llm).analyze(snapshot)
    structured_llm.invoke.assert_called_once()
