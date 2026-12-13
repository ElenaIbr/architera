"""Roadmap generation and correction without API calls."""

import pytest
from langchain_core.exceptions import OutputParserException

from architera.roadmap.generator import RoadmapGenerator


def test_generate_roadmap(snapshot, analysis, roadmap, llm, structured_llm):
    structured_llm.invoke.return_value = roadmap
    assert RoadmapGenerator(llm=llm).generate(snapshot, analysis) == roadmap
    structured_llm.invoke.assert_called_once()


def test_parser_error_corrected(snapshot, analysis, roadmap, llm, structured_llm):
    error = OutputParserException("Invalid coverage", llm_output='{"coverage": []}')
    structured_llm.invoke.side_effect = [error, roadmap]
    assert RoadmapGenerator(llm=llm).generate(snapshot, analysis) == roadmap
    assert structured_llm.invoke.call_count == 2
    assert "validation_feedback" in structured_llm.invoke.call_args.args[0][-1].content


def test_parser_error_limit(snapshot, analysis, llm, structured_llm):
    structured_llm.invoke.side_effect = OutputParserException("Invalid output")
    with pytest.raises(OutputParserException):
        RoadmapGenerator(llm=llm, max_corrections=1).generate(snapshot, analysis)
    assert structured_llm.invoke.call_count == 2


def test_coverage_correction(snapshot, analysis, roadmap, llm, structured_llm):
    missing = roadmap.model_copy(update={"coverage": roadmap.coverage[:-1]})
    structured_llm.invoke.side_effect = [missing, roadmap]
    assert RoadmapGenerator(llm=llm).generate(snapshot, analysis) == roadmap
    assert structured_llm.invoke.call_count == 2


def test_coverage_limit(snapshot, analysis, roadmap, llm, structured_llm):
    structured_llm.invoke.return_value = roadmap.model_copy(update={"coverage": []})
    with pytest.raises(ValueError, match="coverage"):
        RoadmapGenerator(llm=llm, max_corrections=0).generate(snapshot, analysis)


def test_empty_analysis_rejected(snapshot, analysis, llm, structured_llm):
    empty = analysis.model_copy(update={"area_assessments": []})
    with pytest.raises(ValueError):
        RoadmapGenerator(llm=llm).generate(snapshot, empty)
    structured_llm.invoke.assert_not_called()


def test_invalid_result(snapshot, analysis, llm, structured_llm):
    structured_llm.invoke.return_value = None
    with pytest.raises(TypeError):
        RoadmapGenerator(llm=llm).generate(snapshot, analysis)


@pytest.mark.parametrize("after_bad_coverage", [False, True])
def test_invocation_error_propagates_without_using_result(
    snapshot, analysis, roadmap, llm, structured_llm, after_bad_coverage
):
    responses = [roadmap.model_copy(update={"coverage": []})] if after_bad_coverage else []
    failure = ValueError("provider configuration failed")
    structured_llm.invoke.side_effect = [*responses, failure, roadmap]
    with pytest.raises(ValueError) as caught:
        RoadmapGenerator(llm=llm).generate(snapshot, analysis)
    assert caught.value is failure
    assert structured_llm.invoke.call_count == len(responses) + 1
