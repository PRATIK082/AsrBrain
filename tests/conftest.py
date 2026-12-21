"""Shared pytest configuration for the AsrBrain test suite."""
from __future__ import annotations

import os
import re
import sqlite3

import pytest

from src.config.settings import settings

#: Local development artifacts (ingested corpus + hybrid index).
_LOCAL_CORPUS = (settings.canonical_db, "data/indexes/hybrid")
#: Artifacts the CI workflow builds before running pytest.
_FIXTURE_CORPUS = ("data/canonical/fixture.db", "data/indexes/fixture")


def pytest_configure(config) -> None:
    """Register the custom markers used by the test suite (spec 001)."""
    config.addinivalue_line("markers", "contract: contract tests for API/connector interfaces")
    config.addinivalue_line("markers", "integration: end-to-end integration tests")
    config.addinivalue_line("markers", "slow: tests that take noticeably longer to run")


def _corpus_ready(db: str, index: str) -> bool:
    """A corpus is usable when the DB and the hybrid index (.npz) exist."""
    return os.path.exists(db) and os.path.exists(index + ".npz")


def select_corpus() -> tuple[str, str] | None:
    """Pick ``(canonical_db, index_path)`` for corpus-dependent tests.

    ``ASRBRAIN_TEST_CORPUS=local|fixture`` forces one; otherwise the local
    corpus wins when present, then the CI fixture corpus.
    """
    forced = os.environ.get("ASRBRAIN_TEST_CORPUS", "").strip().lower()
    choices = {"local": _LOCAL_CORPUS, "fixture": _FIXTURE_CORPUS}
    if forced:
        candidate = choices.get(forced)
        return candidate if candidate and _corpus_ready(*candidate) else None
    for candidate in (_LOCAL_CORPUS, _FIXTURE_CORPUS):
        if _corpus_ready(*candidate):
            return candidate
    return None


def sample_requirement(db: str) -> str | None:
    """Requirement id with the most chunks in the corpus, if any."""
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT requirement_ids FROM chunks "
            "WHERE requirement_ids NOT IN ('', '[]') "
            "GROUP BY requirement_ids ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    match = re.search(r"[A-Z][A-Z0-9]*_[A-Za-z0-9_]+", row[0] or "") if row else None
    return match.group(0) if match else None


@pytest.fixture(scope="session")
def retrieval_corpus() -> tuple[str, str]:
    """Canonical DB + hybrid index for tests that need real retrieval."""
    chosen = select_corpus()
    if chosen is None:
        pytest.skip("no canonical corpus + hybrid index available "
                    "(run the fixture build or ingest documents)")
    return chosen


@pytest.fixture(scope="session")
def corpus_requirement(retrieval_corpus) -> str:
    """A requirement id that exists in the selected corpus."""
    req_id = sample_requirement(retrieval_corpus[0])
    if req_id is None:
        pytest.skip("corpus has no requirement ids")
    return req_id


@pytest.fixture()
def api_pipe(monkeypatch, retrieval_corpus):
    """Pre-seed the API pipeline cache on the selected corpus.

    Avoids ``get_pipe`` rebuilding ``data/indexes/hybrid`` from whichever
    corpus happens to be on disk.
    """
    from apps.api import main
    from src.indexing.hybrid import HybridIndex, load_chunks
    from src.retrieval.pipeline import RetrievalPipeline

    db, index = retrieval_corpus
    pipe = RetrievalPipeline(HybridIndex.load(index), load_chunks(db))
    monkeypatch.setattr(main, "_pipe", pipe)
    monkeypatch.setattr(settings, "canonical_db", db)
    return pipe
