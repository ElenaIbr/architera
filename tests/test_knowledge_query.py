from architera.knowledge.query import KnowledgeQueryBuilder


def test_selects_general_architecture_or_ranked_scoped_topics():
    builder = KnowledgeQueryBuilder()
    assert [topic.id for topic in builder.build()] == ["architecture"]
    assert [topic.id for topic in builder.build(focus="contest")] == ["architecture"]
    topics = builder.build(focus="Hilt", goal="Migrate to Jetpack Compose")
    assert [topic.id for topic in topics] == ["ui_modernization", "dependency_injection"]
    assert "*compose*" in topics[0].path_patterns
    assert "*hilt*" in topics[1].path_patterns
