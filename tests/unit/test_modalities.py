from src.retrieval.modalities import requirement_search, table_search, figure_search


def test_requirement_exact_field_priority(retrieval_corpus, corpus_requirement):
    db, _ = retrieval_corpus
    rows = requirement_search(db, corpus_requirement)
    assert len(rows) >= 1
    assert any(corpus_requirement in " ".join(r.get("requirement_ids", "[]")) for r in rows)


def test_table_figure_stores_queryable(retrieval_corpus):
    db, _ = retrieval_corpus
    assert isinstance(table_search(db, "SOMEIP"), list)
    assert isinstance(figure_search(db, "Figure"), list)
