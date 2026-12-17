from unittest.mock import Mock

from test_knowledge_index import chunks as chunks


def test_filters_before_ranking_and_deduplicates_sections(chunks):
    import numpy as np

    from architera.knowledge.index import KnowledgeIndex
    from architera.knowledge.retriever import KnowledgeRetriever

    first, other = chunks
    duplicate = first.model_copy(update={"id": "duplicate"})
    other.section = "Testing"
    excluded = first.model_copy(update={"id": "excluded", "path": "other.md"})
    vectors = np.array([[0.7, 0], [0.8, 0], [0.6, 0], [1, 0]])
    index = KnowledgeIndex([first, duplicate, other, excluded], vectors, "mock")
    provider = Mock(model_name="mock")
    provider.embed_query.return_value = np.array([1, 0])
    retriever = KnowledgeRetriever(index, provider)
    matches = retriever.retrieve("testing", top_k=2, path_patterns=["*skill.md"])
    assert [match.chunk.id for match in matches] == ["duplicate", other.id]
    assert retriever.retrieve("testing", path_patterns=["missing/*"]) == []
    provider.embed_query.assert_called_once_with("testing")
